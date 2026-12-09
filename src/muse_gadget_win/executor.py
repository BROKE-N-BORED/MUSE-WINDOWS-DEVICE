"""Commands Muse can invoke — Windows port of upstream executor.py.

Same command names, parameter schemas and result envelope
({"ok": True, "payload": {...}} / {"ok": False, "error": "..."}).
Difference, stated in the system.run description Muse sees: the shell is
Windows PowerShell, not bash (see SPEC.md GAP-4).
Commands run as the Windows account the app runs as, with exactly that
account's permissions — if that account is an administrator, so is Muse.
"""
from __future__ import annotations
import os, platform, shutil, subprocess, sys, time
from . import __version__, fileops

DEFAULT_TIMEOUT_S = 120
MAX_TIMEOUT_S = 600
MAX_OUTPUT_BYTES = 96 * 1024

COMMAND_SPECS = {
    "system.run": {
        "description": ("Run a shell command on this Windows device with PowerShell and return its "
                        "stdout, stderr and exit code. Output over 96 KiB per stream is truncated."),
        "required": {"command": {"type": "string", "description": "PowerShell command line to run."}},
        "optional": {
            "cwd": {"type": "string", "description": "Working directory. Default: the account's home."},
            "timeout_ms": {"type": "integer", "description": "Kill the command after this long. Default 120000, max 600000."}},
        "timeout_ms": MAX_TIMEOUT_S * 1000 + 5000},
    "file.read": {
        "description": "Read up to 64 KiB of a file, base64-encoded. Call again with next_offset until eof.",
        "required": {"path": {"type": "string", "description": "Absolute path."}},
        "optional": {"offset": {"type": "integer", "description": "Byte offset. Default 0."},
                     "limit": {"type": "integer", "description": "Max bytes, up to 65536."}}},
    "file.write": {
        "description": ("Write a file in chunks of up to 64 KiB (base64). Start at offset 0, send chunks "
                        "in order, and set final=true on the last one; the file is replaced atomically, "
                        "and only if sha256 (when given) matches."),
        "required": {"path": {"type": "string", "description": "Absolute destination path."},
                     "data_b64": {"type": "string", "description": "This chunk's bytes, base64-encoded."}},
        "optional": {"offset": {"type": "integer", "description": "Byte offset of this chunk. Default 0."},
                     "final": {"type": "boolean", "description": "True on the last chunk. Default false."},
                     "sha256": {"type": "string", "description": "Hex SHA-256 of the whole file, checked on the final chunk."},
                     "create_parents": {"type": "boolean", "description": "Create missing parent directories. Default false."},
                     "overwrite": {"type": "boolean", "description": "Replace an existing file. Default true."}}},
    "device.health": {
        "description": "Device status: uptime, memory, disk, software version.",
        "required": {}, "optional": {}},
}

def ok(payload): return {"ok": True, "payload": payload}
def error(message): return {"ok": False, "error": message}
def _clip(data: bytes):
    text = data.decode("utf-8", errors="replace")
    raw = text.encode("utf-8", errors="replace")
    if len(raw) <= MAX_OUTPUT_BYTES: return text, False
    return raw[:MAX_OUTPUT_BYTES].decode("utf-8", errors="replace"), True

def _shell_argv(command: str):
    if os.name == "nt":
        return ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command]
    return ["/bin/sh", "-c", command]  # headless-test path only; not used on Windows

def device_health():
    health = {"version": __version__, "platform": platform.platform(),
              "uptime_s": None, "memory": None, "disk": None, "temperature_c": None}
    try: health["uptime_s"] = int(time.time() - _boot_time())
    except Exception: pass
    if os.name == "nt":
        try:
            import ctypes
            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            ms = MS(); ms.dwLength = ctypes.sizeof(MS)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
                health["memory"] = {"total_bytes": ms.ullTotalPhys, "available_bytes": ms.ullAvailPhys,
                                    "load_percent": ms.dwMemoryLoad}
        except Exception: pass
    else:
        try:
            info = {}
            for line in open("/proc/meminfo"):
                k, _, v = line.partition(":"); info[k] = int(v.split()[0]) * 1024
            health["memory"] = {"total_bytes": info.get("MemTotal"), "available_bytes": info.get("MemAvailable")}
        except Exception: pass
    try:
        total, used, free = shutil.disk_usage(os.path.abspath(os.sep))
        health["disk"] = {"total_bytes": total, "used_bytes": used, "free_bytes": free}
    except Exception: pass
    return health

def _boot_time():
    if os.name == "nt":
        import ctypes
        return time.time() - ctypes.windll.kernel32.GetTickCount64() / 1000.0
    for line in open("/proc/stat"):
        if line.startswith("btime"): return int(line.split()[1])
    raise RuntimeError("no btime")

class Executor:
    def run(self, command, params, timeout_ms=None):
        try:
            if command == "system.run": return self.system_run(params, timeout_ms)
            if command in ("file.read", "file.write"):
                try: return ok(fileops.OPERATIONS[command.split(".")[1]](params))
                except Exception as exc: return error(str(exc) or type(exc).__name__)
            if command == "device.health": return ok(device_health())
        except Exception as exc:
            return error(f"{type(exc).__name__}: {exc}")
        return error(f"unsupported command: {command}")

    def system_run(self, params, timeout_ms=None):
        command = params.get("command")
        if not isinstance(command, str) or not command.strip(): return error("command is required")
        requested = params.get("timeout_ms") or timeout_ms
        timeout_s = min(int(requested) / 1000 if requested else DEFAULT_TIMEOUT_S, MAX_TIMEOUT_S)
        cwd = params.get("cwd") or str(os.path.expanduser("~"))
        started = time.monotonic()
        try:
            proc = subprocess.run(_shell_argv(command), cwd=cwd, capture_output=True, timeout=timeout_s)
            stdout, stderr, exit_code, timed_out = proc.stdout, proc.stderr, proc.returncode, False
        except subprocess.TimeoutExpired as exc:
            stdout, stderr, exit_code, timed_out = exc.stdout or b"", exc.stderr or b"", -1, True
        except OSError as exc:
            return error(f"could not start command: {exc}")
        out, out_cut = _clip(stdout); err, err_cut = _clip(stderr)
        return ok({"stdout": out, "stderr": err, "exit_code": exit_code, "timed_out": timed_out,
                   "truncated": out_cut or err_cut,
                   "duration_ms": int((time.monotonic() - started) * 1000)})
