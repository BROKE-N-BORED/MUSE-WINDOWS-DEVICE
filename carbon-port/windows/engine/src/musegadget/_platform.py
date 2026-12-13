# Copyright (c) Meta Platforms, Inc. and affiliates.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""The Windows platform layer of this port; new here, not upstream.

Everything operating-system specific that the carbon-copy engine needs and
upstream Linux code did inline: per-user directories, the
local message transport (the bundled CPython 3.12 for Windows has no
``socket.AF_UNIX`` -- checked in its ``_socket.pyd``, which exports AF_INET
and AF_INET6 only -- and asyncio's Windows loops have no signal handlers),
PowerShell child processes, pipe draining (``select`` takes only sockets on
Windows), killing a process tree, and system information.

No Muse protocol lives here. The only wire format invented in this file is
local to the machine: the Windows stand-in for the Unix socket is a loopback
TCP port whose number and a random per-run token are written to the socket
path; a client sends that token as its first line, then upstream's JSON line
unchanged. The token is never logged.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import platform
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)

IS_WINDOWS = sys.platform == "win32"

# Flags that exist only on some platforms. O_NOFOLLOW has no Windows form in
# CPython; callers that need symlink refusal there check before opening.
O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


def windows_root(environ=None, home=None) -> Path:
    """``%LOCALAPPDATA%\\MuseGadgetWin`` (the current user's, never an admin's)."""
    environ = os.environ if environ is None else environ
    local = environ.get("LOCALAPPDATA")
    if not local:
        local = str(Path(home or Path.home()) / "AppData" / "Local")
    return Path(local) / "MuseGadgetWin"


def windows_defaults(environ=None, home=None) -> dict:
    """State, local-socket and commands.d defaults under :func:`windows_root`."""
    root = windows_root(environ, home)
    return {
        "state_dir": root / "state",
        # On Windows this path holds the loopback endpoint file (see below),
        # not a socket; the name stays upstream's.
        "socket": root / "run" / "musegadget.sock",
        "commands_dir": root / "commands.d",
    }


def is_root() -> bool:
    """Upstream's ``os.geteuid() == 0``; always False on Windows, where the
    service runs as the signed-in user and there is no account to drop to."""
    return not IS_WINDOWS and os.geteuid() == 0


# -- Signals -------------------------------------------------------------------

def add_signal_handlers(loop, callback, signals=(signal.SIGTERM, signal.SIGINT)) -> None:
    """``loop.add_signal_handler`` where asyncio has it. Its Windows loops
    raise NotImplementedError: there, Ctrl-C raises KeyboardInterrupt out of
    ``asyncio.run`` and the GUI stopping the process is the shutdown path, so
    nothing is installed and nothing is pretended."""
    for signum in signals:
        try:
            loop.add_signal_handler(signum, callback)
        except (NotImplementedError, RuntimeError, ValueError):
            pass


def remove_signal_handlers(loop, signals=(signal.SIGINT, signal.SIGTERM)) -> None:
    for signum in signals:
        try:
            loop.remove_signal_handler(signum)
        except (NotImplementedError, RuntimeError, ValueError):
            pass


# -- The local message transport (Windows stand-in for the Unix socket) -------

class _LocalServer:
    """What ``service.serve_local`` hands back on Windows: ``close()`` like an
    asyncio server, and the endpoint file goes with it."""

    def __init__(self, server, path: Path, token: str) -> None:
        self._server = server
        self._path = Path(path)
        self._token = token

    def close(self) -> None:
        self._server.close()
        try:
            saved = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(saved, dict) and hmac.compare_digest(str(saved.get("token", "")), self._token):
                self._path.unlink()  # only our own endpoint, never a successor's
        except (OSError, ValueError):
            pass

    async def wait_closed(self) -> None:
        await self._server.wait_closed()


async def start_local_server(handler, path, limit: int):
    """Upstream's Unix socket, as loopback TCP with a per-run token.

    Any local process can dial a loopback port, so unlike the Unix socket
    (mode 0660) the port alone proves nothing: the token in the endpoint file
    under the user's own profile does. A client that does not present it as
    its first line is dropped without a reply.
    """
    path = Path(path)
    token = secrets.token_hex(32)

    async def authenticated(reader, writer):
        try:
            line = await asyncio.wait_for(reader.readline(), 10)
        except Exception:
            writer.close()
            return
        presented = line.strip().decode("ascii", errors="replace")
        if not hmac.compare_digest(presented, token):
            log.warning("local connection without the endpoint token; dropped")
            writer.close()
            return
        await handler(reader, writer)

    server = await asyncio.start_server(authenticated, "127.0.0.1", 0, limit=limit)
    port = server.sockets[0].getsockname()[1]
    endpoint = json.dumps({"host": "127.0.0.1", "port": port, "token": token})
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(endpoint)
        os.replace(tmp, path)
    except BaseException:
        server.close()
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    return _LocalServer(server, path, token)


def connect_local(path) -> socket.socket:
    """A connected socket to the service at ``path``, token already sent.

    Raises OSError (or ValueError for an endpoint file that is not ours) the
    way connecting to a missing Unix socket does, so callers keep upstream's
    error handling.
    """
    endpoint = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(endpoint, dict) or endpoint.get("host") != "127.0.0.1":
        raise ValueError("the local endpoint file is not a loopback endpoint")
    sock = socket.create_connection(("127.0.0.1", int(endpoint["port"])))
    try:
        sock.sendall(str(endpoint["token"]).encode("ascii") + b"\n")
    except BaseException:
        sock.close()
        raise
    return sock


# -- Child processes -----------------------------------------------------------

# What PowerShell and ordinary Windows programs need to start at all. Upstream
# scrubs the environment because commands run as another account; on Windows
# they run as the same signed-in user, so this is tidiness, not a boundary.
_WINDOWS_ENV_KEYS = (
    "SystemRoot", "WINDIR", "SystemDrive", "COMSPEC", "PATHEXT", "OS",
    "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData",
    "CommonProgramFiles", "CommonProgramFiles(x86)", "CommonProgramW6432",
    "TEMP", "TMP", "APPDATA", "LOCALAPPDATA", "USERPROFILE", "USERDOMAIN",
    "COMPUTERNAME", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
    "PROCESSOR_IDENTIFIER", "PSModulePath",
)


def _system_dirs(environ) -> list:
    root = environ.get("SystemRoot") or environ.get("WINDIR") or r"C:\Windows"
    return [root + r"\System32", root, root + r"\System32\Wbem",
            root + r"\System32\WindowsPowerShell\v1.0"]


def windows_child_env(name: str, home: str, environ=None) -> dict:
    environ = os.environ if environ is None else environ
    env = {k: environ[k] for k in _WINDOWS_ENV_KEYS if environ.get(k)}
    # System directories first, then the user's own PATH, so programs they
    # installed are found the way their own PowerShell finds them.
    entries, seen = [], set()
    for entry in _system_dirs(environ) + (environ.get("PATH") or "").split(";"):
        if entry and entry.lower() not in seen:
            seen.add(entry.lower())
            entries.append(entry)
    env.update({
        "PATH": ";".join(entries),
        "HOME": home, "USER": name, "LOGNAME": name, "USERNAME": name,
        "USERPROFILE": env.get("USERPROFILE") or home,
    })
    return env


def windows_creation_flags() -> int:
    return (getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0))


def powershell_argv(command: str, environ=None) -> list:
    """Windows PowerShell (inbox on Windows 10), no profile, UTF-8 out.

    No -ExecutionPolicy: it governs script files, and this is -Command.
    The encoding prefix matters because PowerShell 5.1 writes redirected
    output in the console code page otherwise, and the executor decodes
    UTF-8. Unverified on a real Windows machine.
    """
    environ = os.environ if environ is None else environ
    root = environ.get("SystemRoot") or environ.get("WINDIR") or r"C:\Windows"
    exe = root + r"\System32\WindowsPowerShell\v1.0\powershell.exe"
    script = ("[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
              "$OutputEncoding=[System.Text.Encoding]::UTF8; " + command)
    return [exe, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script]


def kill_tree(proc) -> None:
    """Upstream's process-group SIGKILL; on Windows, taskkill's whole tree."""
    if IS_WINDOWS:
        try:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                           capture_output=True, timeout=10,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return
        except (OSError, subprocess.SubprocessError):
            pass
        try:
            proc.kill()
        except OSError:
            pass
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def wait_child(proc, timeout_s: float, stdin: bytes | None, max_bytes: int,
               drain_s: float, kill=None, kill_grace_s: float = 2.0) -> tuple:
    """The Windows form of the executor's ``_wait_for_shell``.

    ``select`` cannot wait on pipes on Windows, so a thread per pipe reads it
    to the end, keeping at most ``max_bytes + 1`` bytes (the extra byte is
    upstream's truncation signal) and discarding the rest so a chatty command
    never blocks on a full pipe. Returns (timed_out, stdout, stderr); after
    the child exits, output still arriving from a grandchild that inherited
    the pipes is given ``drain_s``, as upstream gives it. A timeout kills
    through ``kill`` here, in the same call, because a second call would put
    a second reader on each pipe; upstream's kill grace then bounds the rest.
    """
    buffers = {proc.stdout: bytearray(), proc.stderr: bytearray()}
    lock = threading.Lock()

    def reader(pipe, buffer):
        try:
            while True:
                chunk = pipe.read(65536)
                if not chunk:
                    return
                with lock:
                    buffer.extend(chunk[:max(0, max_bytes + 1 - len(buffer))])
        except (OSError, ValueError):
            return

    threads = []
    for pipe, buffer in buffers.items():
        if pipe is not None:
            t = threading.Thread(target=reader, args=(pipe, buffer), daemon=True)
            t.start()
            threads.append(t)

    def writer():
        try:
            proc.stdin.write(stdin or b"")
        except (OSError, ValueError):
            pass
        finally:
            try:
                proc.stdin.close()
            except (OSError, ValueError):
                pass

    if proc.stdin is not None:
        threading.Thread(target=writer, daemon=True).start()

    def snapshot():
        with lock:
            return bytes(buffers[proc.stdout]), bytes(buffers[proc.stderr])

    deadline = time.monotonic() + timeout_s
    timed_out = False
    while proc.poll() is None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            timed_out = True
            if kill is not None:
                kill(proc)
            break
        time.sleep(min(remaining, 0.02))
    drain_deadline = time.monotonic() + (kill_grace_s if timed_out else drain_s)
    for t in threads:
        t.join(max(0.0, drain_deadline - time.monotonic()))
    return (timed_out, *snapshot())


# -- System information --------------------------------------------------------

def windows_health(version: str, home: str | None = None) -> dict:
    """``device.health``'s payload from Windows: same keys upstream fills
    where Windows has the fact, none invented (no load average, no thermal
    zone, no device-tree model)."""
    health: dict = {"version": version, "hostname": socket.gethostname(),
                    "os": platform.platform()}
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        kernel32.GetTickCount64.restype = ctypes.c_ulonglong
        health["uptime_s"] = int(kernel32.GetTickCount64() // 1000)

        class MemoryStatusEx(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

        status = MemoryStatusEx()
        status.dwLength = ctypes.sizeof(MemoryStatusEx)
        if kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            health["memory_mb"] = {"total": int(status.ullTotalPhys) // (1024 * 1024),
                                   "available": int(status.ullAvailPhys) // (1024 * 1024)}
    except (AttributeError, OSError, ValueError):
        pass
    try:
        disk = shutil.disk_usage(home or str(Path.home()))
        health["disk_gb"] = {"total": round(disk.total / 1e9, 1), "free": round(disk.free / 1e9, 1)}
    except OSError:
        pass
    return health
