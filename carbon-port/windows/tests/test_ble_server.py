"""The Windows BLE adapter against a fake helper process.

The fake speaks the agreed JSON-lines protocol and records every command it
is sent, so pacing, MTU, disconnect, stop and the honest-error paths are
checked against a real child process, not a mock of our own code.
"""

import base64
import json
import os
import stat
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine" / "src"))

from musegadget import ble_server  # noqa: E402
from musegadget.ble_framing import CHUNK_STAGGER_S  # noqa: E402

FAKE = r'''
import base64, json, os, sys
mode = os.environ.get("FAKE_BLE_MODE", "happy")
record = os.environ["FAKE_BLE_RECORD"]
def emit(obj):
    sys.stdout.write(json.dumps(obj) + "\n"); sys.stdout.flush()
with open(record, "a") as f:
    f.write(json.dumps({"argv": sys.argv[1:]}) + "\n")
if mode == "error-first":
    emit({"event": "error", "message": "peripheral role is not supported on this adapter"})
elif mode == "dies":
    emit({"event": "started"}); sys.exit(3)
else:
    print("not json at all", flush=True)
    emit({"event": "log", "message": "adapter ready"})
    emit({"event": "mystery", "message": "?"})
    emit({"event": "started"})
    emit({"event": "write", "data_b64": base64.b64encode(b"hello").decode(), "mtu": 247})
for line in sys.stdin:
    with open(record, "a") as f:
        f.write(line if line.endswith("\n") else line + "\n")
    cmd = json.loads(line).get("cmd")
    if cmd == "disconnect":
        emit({"event": "disconnect"})
    elif cmd == "stop":
        break
'''


class BleServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.record = root / "record.jsonl"
        self.helper = root / "fake-helper"
        self.helper.write_text(f"#!{sys.executable}\n" + FAKE)
        self.helper.chmod(self.helper.stat().st_mode | stat.S_IXUSR)
        env = mock.patch.dict(os.environ, {
            ble_server.HELPER_ENV: str(self.helper),
            "FAKE_BLE_RECORD": str(self.record),
        })
        env.start()
        self.addCleanup(env.stop)

    def commands(self):
        return [json.loads(x) for x in self.record.read_text().splitlines() if x.strip()]

    def test_constants_are_upstreams(self):
        self.assertEqual(ble_server.SERVICE_UUID, "7fdd3d1c-38ea-46cf-8b46-314ecf5f240c")
        self.assertEqual(ble_server.RX_UUID, "4d593029-28a2-4a6e-a1f0-3c2d5e8f9b01")
        self.assertEqual(ble_server.TX_UUID, "d75dc4ca-7b2b-4e9c-8f0a-1d2e3f4a5b6c")
        self.assertEqual(ble_server.PAIRED_FLAG_COMPANY_ID, 0xFFFF)

    def test_no_helper_configured_is_a_clear_error(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(ble_server.HELPER_ENV, None)
            server = ble_server.BleServer("MuseGadgetABCDEF", lambda b: None, lambda: None)
            with self.assertRaisesRegex(RuntimeError, ble_server.HELPER_ENV):
                server.run()

    def test_setup_round_trip(self):
        writes, disconnected = [], threading.Event()
        got_write = threading.Event()

        def on_write(data):
            writes.append(data)
            got_write.set()

        server = ble_server.BleServer("MuseGadgetABCDEF", on_write, disconnected.set)
        self.assertEqual(server.mtu(), 163)  # upstream's assumed MTU
        errors = []
        thread = threading.Thread(target=lambda: self._run(server, errors), daemon=True)
        thread.start()
        self.assertTrue(got_write.wait(10), "write never arrived")
        self.assertEqual(writes, [b"hello"])
        self.assertEqual(server.mtu(), 247)

        started = time.monotonic()
        server.send_packets([b"one", b"two", b"three"])
        self.assertGreaterEqual(time.monotonic() - started, 2 * CHUNK_STAGGER_S - 0.01)
        server.disconnect(0.01)
        self.assertTrue(disconnected.wait(10), "disconnect never arrived")
        self.assertEqual(server.mtu(), 163)  # reset, as upstream resets it
        server.stop()
        thread.join(10)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])

        sent = self.commands()
        self.assertEqual(sent[0], {"argv": ["--ble-helper", "MuseGadgetABCDEF"]})
        notifies = [c for c in sent if c.get("cmd") == "notify"]
        self.assertEqual([base64.b64decode(c["data_b64"]) for c in notifies],
                         [b"one", b"two", b"three"])
        self.assertIn({"cmd": "disconnect"}, sent)
        self.assertEqual(sent[-1], {"cmd": "stop"})

    @staticmethod
    def _run(server, errors):
        try:
            server.run()
        except BaseException as exc:  # surfaced by the test, not swallowed
            errors.append(exc)

    def test_error_before_started_raises_with_the_helpers_message(self):
        with mock.patch.dict(os.environ, {"FAKE_BLE_MODE": "error-first"}):
            server = ble_server.BleServer("MuseGadgetABCDEF", lambda b: None, lambda: None)
            with self.assertRaisesRegex(RuntimeError, "never started.*peripheral role"):
                server.run()

    def test_helper_dying_under_setup_raises(self):
        with mock.patch.dict(os.environ, {"FAKE_BLE_MODE": "dies"}):
            server = ble_server.BleServer("MuseGadgetABCDEF", lambda b: None, lambda: None)
            with self.assertRaisesRegex(RuntimeError, "stopped while setup was open"):
                server.run()

    def test_send_without_a_helper_raises(self):
        server = ble_server.BleServer("MuseGadgetABCDEF", lambda b: None, lambda: None)
        with self.assertRaisesRegex(RuntimeError, "not running"):
            server.send_packets([b"x"])


if __name__ == "__main__":
    unittest.main()
