"""The XP coherent tree: every module imports, the CLI core runs, the v5
pairing handshake completes against a phone-side implementation built from
the same primitives, and the Windows branches (TLS store, doctor, guide,
chat stub, reaper) behave. Network is never touched: doctor's TCP check is
mocked, pairing is in-process.
"""

import hashlib
import importlib
import io
import json
import os
import pkgutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine" / "src"))

import musegadget  # noqa: E402
from musegadget import _platform, cli, config, device_guide, doctor, pairing, reaper, tls  # noqa: E402


class Imports(unittest.TestCase):
    def test_every_module_imports(self):
        names = [m.name for m in pkgutil.walk_packages(musegadget.__path__, "musegadget.")
                 if not m.name.endswith("__main__")]  # __main__ runs the CLI
        self.assertGreaterEqual(len(names), 44)
        for name in names:
            importlib.import_module(name)
        for core in ("pair", "pairing", "network", "tls", "reaper", "doctor",
                     "streaming", "muse_turn", "service", "link_client"):
            self.assertIn(f"musegadget.{core}", names)
        self.assertNotIn("musegadget.server_hosts", names)  # newer tree only
        self.assertNotIn("musegadget.error_report", names)


class PairingHandshake(unittest.TestCase):
    def test_phone_side_hello_finished_and_records(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        session = pairing.PairingSession(
            node_id="homelink-334455", device_id="hatch-link:02:11:22:33:44:55",
            mac="02:11:22:33:44:55", firmware_version="0.1.0", sdk_token=None)
        phone = ec.generate_private_key(ec.SECP256R1())
        phone_pub = phone.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        phone_nonce = b"p" * 16
        ready = session.handle_hello({
            "version": pairing.PAIRING_VERSION,
            "pairing_auth": pairing.AUTH_COMMUNITY,
            "pairing_policy": pairing.POLICY_APP,
            "mobile_pub": pairing.b64url_encode(phone_pub),
            "mobile_nonce": pairing.b64url_encode(phone_nonce)})
        self.assertEqual(ready["type"], "pairing_ready")
        device_pub = pairing.b64url_decode(ready["device_pub"])
        transcript = pairing.build_transcript(
            community=True, auth_epoch=0, policy=pairing.POLICY_APP,
            device_id=ready["device_id"], node_id=ready["node_id"], mac=ready["mac"],
            firmware_version=ready["firmware_version"],
            mobile_pub=pairing.b64url_encode(phone_pub), device_pub=ready["device_pub"],
            mobile_nonce=pairing.b64url_encode(phone_nonce),
            device_nonce=ready["device_nonce"])
        th = hashlib.sha256(transcript.encode()).digest()
        self.assertEqual(pairing.b64url_encode(th), ready["transcript_hash"])
        secret = phone.exchange(
            ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), device_pub))
        tx, rx, sid = pairing.derive_session_keys(
            secret, phone_nonce, pairing.b64url_decode(ready["device_nonce"]), th)
        self.assertEqual(pairing.b64url_encode(sid), ready["session_id"])

        def envelope(counter, text):
            sealed = AESGCM(tx).encrypt(
                pairing.record_nonce(0, counter), text.encode(),
                pairing.record_aad(ready["session_id"], 0, counter))
            return {"session_id": ready["session_id"], "counter": str(counter),
                    "ciphertext": pairing.b64url_encode(sealed[:-16]),
                    "tag": pairing.b64url_encode(sealed[-16:])}

        first = session.decrypt(envelope(0, json.dumps({"action": "pairing_client_finished"})))
        generation = session.handle_client_finished(json.loads(first))
        self.assertTrue(generation)
        self.assertTrue(session.confirmed)
        out = session.encrypt_json(json.dumps({"ok": True}), generation)
        plain = AESGCM(rx).decrypt(
            pairing.record_nonce(1, int(out["counter"])),
            pairing.b64url_decode(out["ciphertext"]) + pairing.b64url_decode(out["tag"]),
            pairing.record_aad(ready["session_id"], 1, int(out["counter"])))
        self.assertEqual(json.loads(plain), {"ok": True})
        with self.assertRaises(pairing.PairingError):  # replayed counter kills it
            session.decrypt(envelope(0, "{}"))


class CliCore(unittest.TestCase):
    def run_cli(self, argv, env):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env, clear=False), \
                redirect_stdout(out), redirect_stderr(err):
            code = cli.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_info_unpair_doctor_and_pair_without_helper(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {config.STATE_DIR_ENV: tmp, config.SOCKET_ENV: f"{tmp}/run.sock",
                   config.COMMANDS_DIR_ENV: f"{tmp}/commands.d"}
            env.pop(config.SDK_TOKEN_ENV, None)
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop(config.SDK_TOKEN_ENV, None)
                os.environ.pop("MUSEGADGET_BLE_HELPER", None)
                code, out, _ = self.run_cli(["info"], env)
                self.assertEqual(code, 0)
                self.assertIn("paired:    no", out)
                self.assertIn("MuseGadget", out)
                self.assertEqual(self.run_cli(["unpair"], env)[0], 0)
                with mock.patch.object(doctor.network, "is_online", return_value=True), \
                        mock.patch.object(doctor.network, "api_proxy", return_value=None):
                    code, out, _ = self.run_cli(["doctor"], env)
                self.assertEqual(code, 1)  # unpaired, honestly
                self.assertIn("Pairing", out)
                self.assertIn("Root CAs", out)
                # Pair with no helper configured: clean error, no traceback.
                with mock.patch.object(_platform, "IS_WINDOWS", True):
                    code, _, err = self.run_cli(["pair", "--timeout", "60"], env)
                self.assertEqual(code, 1)
                self.assertIn("Bluetooth setup failed", err)
                self.assertNotIn("Traceback", err)

    def test_send_user_msg_without_service_is_clean(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {config.STATE_DIR_ENV: tmp, config.SOCKET_ENV: f"{tmp}/absent.sock"}
            code, _, err = self.run_cli(["send-user-msg", "hi"], env)
            self.assertEqual(code, 1)
            self.assertIn("Could not reach", err)

    def test_chat_is_an_honest_windows_stub(self):
        from musegadget import terminal_chat
        err = io.StringIO()
        with mock.patch.object(terminal_chat, "curses", None), redirect_stderr(err):
            self.assertEqual(terminal_chat.command(mock.Mock(session_id=None)), 1)
        self.assertIn("not available on Windows", err.getvalue())


class WindowsBranches(unittest.TestCase):
    def test_tls_windows_store_checked_and_fails_closed(self):
        fake = [(b"not a real cert", "x509_asn", True)]
        with mock.patch.object(tls.ssl, "enum_certificates", return_value=fake, create=True):
            self.assertEqual(tls._check_windows_store(), [])
        with mock.patch.object(tls.ssl, "enum_certificates", return_value=[], create=True):
            self.assertIsNone(tls._check_windows_store())
        with mock.patch.object(tls.ssl, "enum_certificates", side_effect=OSError, create=True):
            self.assertIsNone(tls._check_windows_store())

    def test_doctor_windows_service_and_bluetooth(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(_platform, "IS_WINDOWS", True), \
                mock.patch.dict(os.environ, {config.SOCKET_ENV: f"{tmp}/s.sock"}):
            os.environ.pop("MUSEGADGET_BLE_HELPER", None)
            self.assertEqual(doctor.check_service()["status"], "FAIL")
            Path(tmp, "s.sock").write_text("{}")
            self.assertEqual(doctor.check_service()["status"], "OK")
            self.assertIn("MUSEGADGET_BLE_HELPER", doctor.check_bluetooth()["detail"])

    def test_windows_guide_says_powershell_not_linux(self):
        guide = device_guide.check(device_guide._WINDOWS_GUIDE)
        self.assertIn("PowerShell", guide)
        self.assertNotIn("uname", guide)

    def test_reaper_plain_popen_and_no_reaping_on_windows(self):
        proc = reaper.ReapingPopen([sys.executable, "-c", "raise SystemExit(3)"])
        self.assertEqual(proc.wait(), 3)
        self.assertFalse(reaper.start_child_reaper())  # not PID 1 here


if __name__ == "__main__":
    unittest.main()
