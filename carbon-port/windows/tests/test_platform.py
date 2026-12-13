"""The Windows platform layer and the config/commands/fileops branches.

Runs on the Linux VM: Windows-only values are pure functions of an
environment, child draining and the loopback transport are exercised for
real, and the Windows branches of commands/fileops are taken by flipping
``_platform.IS_WINDOWS`` for one test. msvcrt locking, taskkill, PowerShell
itself and WinRT cannot run here and are not claimed.
"""

import asyncio
import base64
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine" / "src"))

from musegadget import _platform, commands, config, fileops  # noqa: E402


class PathsAndConfig(unittest.TestCase):
    def test_windows_defaults_under_localappdata(self):
        d = _platform.windows_defaults({"LOCALAPPDATA": r"C:\Users\fauve\AppData\Local"})
        root = Path(r"C:\Users\fauve\AppData\Local") / "MuseGadgetWin"
        self.assertEqual(d["state_dir"], root / "state")
        self.assertEqual(d["commands_dir"], root / "commands.d")
        self.assertEqual(d["socket"], root / "run" / "musegadget.sock")

    def test_windows_defaults_without_localappdata(self):
        d = _platform.windows_defaults({}, home=Path("/home/someone"))
        self.assertEqual(d["state_dir"],
                         Path("/home/someone/AppData/Local/MuseGadgetWin/state"))

    def test_env_overrides_still_win(self):
        with mock.patch.dict(os.environ, {config.STATE_DIR_ENV: "/tmp/s",
                                          config.SOCKET_ENV: "/tmp/s.sock",
                                          config.COMMANDS_DIR_ENV: "/tmp/c.d"}):
            self.assertEqual(config.state_dir(), Path("/tmp/s"))
            self.assertEqual(config.socket_path(), Path("/tmp/s.sock"))
            self.assertEqual(config.commands_dir(), Path("/tmp/c.d"))

    def test_save_load_json(self):  # XP config has no owner lock (newer upstream added one)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config.save_json("identity.json", {"mac": "02:00:00:00:00:01"}, root)
            self.assertEqual(config.load_json("identity.json", root),
                             {"mac": "02:00:00:00:00:01"})

    def test_invalid_sdk_token_error_never_carries_the_token(self):
        with mock.patch.dict(os.environ, {config.SDK_TOKEN_ENV: "mgst_not-a-real-token"}):
            with self.assertRaises(ValueError) as caught:
                config.sdk_token()
            self.assertNotIn("not-a-real", str(caught.exception))


class Children(unittest.TestCase):
    def test_powershell_argv(self):
        argv = _platform.powershell_argv("Get-Date", {"SystemRoot": r"C:\Windows"})
        self.assertEqual(argv[0],
                         r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
        self.assertEqual(argv[1:5], ["-NoLogo", "-NoProfile", "-NonInteractive", "-Command"])
        self.assertTrue(argv[5].endswith("Get-Date"))
        self.assertIn("UTF8", argv[5])
        self.assertNotIn("Bypass", " ".join(argv))

    def test_windows_child_env(self):
        env = _platform.windows_child_env(
            "fauve", r"C:\Users\fauve",
            {"SystemRoot": r"C:\Windows", "PATH": r"C:\Tools;C:\Windows\System32",
             "MUSEGADGET_SDK_TOKEN": "secret", "TEMP": r"C:\Temp"})
        self.assertNotIn("MUSEGADGET_SDK_TOKEN", env)
        self.assertTrue(env["PATH"].startswith(r"C:\Windows\System32;"))
        self.assertIn(r"C:\Tools", env["PATH"])
        self.assertEqual(env["PATH"].lower().count(r"c:\windows\system32;"), 1)
        self.assertEqual((env["USERNAME"], env["USERPROFILE"]),
                         ("fauve", r"C:\Users\fauve"))

    def _child(self, code):
        return subprocess.Popen(
            [sys.executable, "-c", code], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0,
            start_new_session=True)

    def test_wait_child_stdin_stdout_stderr_and_cap(self):
        proc = self._child("import sys; data = sys.stdin.buffer.read();"
                           "sys.stdout.buffer.write(b'out:' + data + b'x' * 5000);"
                           "sys.stderr.buffer.write(b'err')")
        timed_out, out, err = _platform.wait_child(proc, 10, b"in", 100, 0.5)
        proc.wait(timeout=10)
        self.assertFalse(timed_out)
        self.assertEqual(len(out), 101)  # cap plus upstream's truncation byte
        self.assertTrue(out.startswith(b"out:in"))
        self.assertEqual(err, b"err")

    def test_wait_child_timeout_kills_the_tree(self):
        proc = self._child("import time; print('started', flush=True); time.sleep(60)")
        timed_out, out, _ = _platform.wait_child(
            proc, 0.3, None, 1024, 0.5, kill=_platform.kill_tree, kill_grace_s=2)
        self.assertTrue(timed_out)
        self.assertIn(b"started", out)
        self.assertIsNotNone(proc.wait(timeout=10))


class LocalTransport(unittest.TestCase):
    def test_token_gated_loopback(self):
        async def main(root):
            async def handler(reader, writer):
                line = await reader.readline()
                writer.write(b"echo:" + line)
                await writer.drain()
                writer.close()

            path = root / "musegadget.sock"
            server = await _platform.start_local_server(handler, path, 1024 * 1024)
            try:
                def good():
                    with _platform.connect_local(path) as sock:
                        sock.sendall(b'{"message": "hi"}\n')
                        return sock.makefile("rb").readline()

                def bad():
                    import socket
                    endpoint = json.loads(path.read_text())
                    with socket.create_connection(("127.0.0.1", endpoint["port"])) as sock:
                        sock.sendall(b"wrong-token\n")
                        sock.settimeout(5)
                        return sock.recv(1024)

                loop = asyncio.get_running_loop()
                self.assertEqual(await loop.run_in_executor(None, good),
                                 b'echo:{"message": "hi"}\n')
                self.assertEqual(await loop.run_in_executor(None, bad), b"")
            finally:
                server.close()
            self.assertFalse(path.exists(), "endpoint file left behind")

        with tempfile.TemporaryDirectory() as tmp:
            asyncio.run(main(Path(tmp)))


class WindowsBranches(unittest.TestCase):
    def test_commands_loader(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pump.set.json").write_text(json.dumps({
                "description": "Pump.", "exec": ["/opt/pump"],
                "required": {"on": {"type": "boolean", "description": "true for on."}}}))
            (root / "broken.json").write_text("{no")
            (root / "linked.read.json").symlink_to(root / "pump.set.json")
            with mock.patch.object(_platform, "IS_WINDOWS", True):
                loaded = commands.load(root)
                self.assertEqual(commands.load(root / "absent"), [])
            self.assertEqual([c.name for c in loaded], ["pump.set"])
            self.assertEqual(loaded[0].check_params({"on": True}), {"on": True})

    def test_fileops_round_trip_and_windows_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = str(Path(tmp) / "note.txt")
            data = b"hello windows"
            request = {"path": target, "offset": 0, "final": True,
                       "data_b64": base64.b64encode(data).decode(),
                       "sha256": hashlib.sha256(data).hexdigest()}
            self.assertTrue(fileops.write(request)["complete"])
            read = fileops.read({"path": target})
            self.assertEqual(base64.b64decode(read["data_b64"]), data)
            with mock.patch.object(_platform, "IS_WINDOWS", True):
                with self.assertRaises(fileops.FileOpError):
                    fileops.write({**request, "overwrite": False})
                other = str(Path(tmp) / "other.txt")
                self.assertTrue(fileops.write(
                    {**request, "path": other, "overwrite": False})["complete"])
            self.assertEqual(Path(target).read_bytes(), data)

    def test_signal_handlers_tolerate_windows_asyncio(self):
        class Loop:
            def add_signal_handler(self, *a):
                raise NotImplementedError

            def remove_signal_handler(self, *a):
                raise NotImplementedError

        _platform.add_signal_handlers(Loop(), lambda: None)
        _platform.remove_signal_handlers(Loop())


if __name__ == "__main__":
    unittest.main()
