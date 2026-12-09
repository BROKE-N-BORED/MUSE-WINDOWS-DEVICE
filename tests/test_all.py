"""Headless tests for muse_gadget_win. Run:
  PYTHONPATH=/tmp/mgw-deps:src python3 -m pytest tests/ -q
(or unittest). No Bluetooth, no network, no real tokens."""
import base64, hashlib, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))
from vectors import VECTOR as V
from cryptography.hazmat.primitives.asymmetric import ec
from muse_gadget_win import ble_framing, config, executor, fileops, identity, link_framing, pairing

def b64d(s): return pairing.b64url_decode(s)

class PairingVectorTests(unittest.TestCase):
    def test_transcript_and_keys(self):
        t = pairing.build_transcript(community=True, auth_epoch=0, policy=pairing.POLICY_APP,
            device_id=V["device_id"], node_id=V["node_id"], mac=V["mac"],
            firmware_version=V["firmware_version"], mobile_pub=V["mobile_pub"],
            device_pub=V["device_pub"], mobile_nonce=V["mobile_nonce"], device_nonce=V["device_nonce"])
        th = hashlib.sha256(t.encode()).digest()
        self.assertEqual(pairing.b64url_encode(th), V["transcript_hash"])
        tx, rx, sid = pairing.derive_session_keys(bytes.fromhex(V["ecdh_secret_hex"]),
            b64d(V["mobile_nonce"]), b64d(V["device_nonce"]), th)
        self.assertEqual(tx.hex(), V["mobile_tx_key_hex"])
        self.assertEqual(rx.hex(), V["mobile_rx_key_hex"])
        self.assertEqual(pairing.b64url_encode(sid), V["session_id"])

    def _session(self):
        device_key = ec.derive_private_key(2, ec.SECP256R1())
        nonces = iter([b64d(V["device_nonce"])])
        return pairing.PairingSession(node_id=V["node_id"], device_id=V["device_id"], mac=V["mac"],
            firmware_version=V["firmware_version"], generate_key=lambda: device_key,
            random_bytes=lambda n: next(nonces))
    def test_hello_and_client_finished_vector(self):
        s = self._session()
        ready = s.handle_hello({"version": 5, "pairing_auth": "none", "pairing_policy": "confirm_app",
                                "mobile_pub": V["mobile_pub"], "mobile_nonce": V["mobile_nonce"]})
        self.assertEqual(ready["device_pub"], V["device_pub"])
        self.assertEqual(ready["session_id"], V["session_id"])
        self.assertEqual(ready["transcript_hash"], V["transcript_hash"])
        plain = s.decrypt({"type": "pairing_encrypted", "session_id": V["session_id"], "counter": "0",
                           "ciphertext": V["client_finished_ciphertext"], "tag": V["client_finished_tag"]})
        self.assertEqual(plain, V["client_finished_plaintext"])
        gen = s.handle_client_finished(json.loads(plain))
        self.assertNotEqual(gen, 0); self.assertTrue(s.confirmed)
        enc = s.encrypt_status("pairing_confirmed", gen)
        self.assertEqual(enc["type"], "pairing_encrypted"); self.assertEqual(enc["counter"], "0")
    def test_bad_hello_rejected(self):
        s = self._session()
        with self.assertRaises(pairing.PairingError):
            s.handle_hello({"version": 4, "pairing_auth": "none", "pairing_policy": "confirm_app",
                            "mobile_pub": V["mobile_pub"], "mobile_nonce": V["mobile_nonce"]})
    def test_replay_counter_rejected(self):
        s = self._session()
        s.handle_hello({"version": 5, "pairing_auth": "none", "pairing_policy": "confirm_app",
                        "mobile_pub": V["mobile_pub"], "mobile_nonce": V["mobile_nonce"]})
        env = {"session_id": V["session_id"], "counter": "1",
               "ciphertext": V["client_finished_ciphertext"], "tag": V["client_finished_tag"]}
        with self.assertRaises(pairing.PairingError): s.decrypt(env)

class FramingTests(unittest.TestCase):
    def test_roundtrip_and_unchunked(self):
        data = json.dumps({"action": "provision_v2", "pad": "x" * 500}).encode()
        for mtu in (23, 185, 517):
            a = ble_framing.ChunkAssembler(); out = None
            for pkt in ble_framing.encode_chunks(data, mtu):
                r = a.feed(pkt)
                if r is not None: out = r
            self.assertEqual(out, data)
        a = ble_framing.ChunkAssembler()
        self.assertEqual(a.feed(b"plain"), b"plain")
    def test_out_of_order_discards(self):
        pkts = ble_framing.encode_chunks(b"y" * 100, 23)
        a = ble_framing.ChunkAssembler()
        self.assertIsNone(a.feed(pkts[1]))  # index 1 first: dropped

class IdentityConfigTests(unittest.TestCase):
    def test_identity_persists(self):
        with tempfile.TemporaryDirectory() as d:
            from pathlib import Path
            i1 = identity.load_or_create(Path(d), random_bytes=lambda n: bytes(range(1, n + 1)))
            i2 = identity.load_or_create(Path(d))
            self.assertEqual(i1.mac, i2.mac)
            self.assertTrue(i1.ble_name.startswith("MuseGadget"))
            self.assertTrue(i1.ble_name.endswith(i1.suffix.upper()))
            self.assertEqual(i1.device_id, "hatch-link:" + i1.mac)
            self.assertIn(i1.setup_node_id, ("gadget-" + i1.suffix, "homelink-" + i1.suffix))
            octets = i1.mac.split(":")
            self.assertEqual(int(octets[0], 16) & 0x03, 0x02)  # locally administered, unicast
    def test_token_validation(self):
        good = "mgst_" + "A" * 43
        with tempfile.TemporaryDirectory() as d:
            from pathlib import Path
            config.save_sdk_token(good, Path(d))
            self.assertEqual(config.sdk_token(Path(d)), good)
            with self.assertRaises(ValueError): config.save_sdk_token("mgst_short", Path(d))

class ExecutorTests(unittest.TestCase):
    def setUp(self): self.ex = executor.Executor()
    def test_system_run(self):
        r = self.ex.run("system.run", {"command": "echo hello-win"})
        self.assertTrue(r["ok"], r); self.assertIn("hello-win", r["payload"]["stdout"])
        self.assertEqual(r["payload"]["exit_code"], 0)
    def test_unknown_and_empty(self):
        self.assertFalse(self.ex.run("nope.x", {})["ok"])
        self.assertFalse(self.ex.run("system.run", {"command": "  "})["ok"])
    def test_health(self):
        r = self.ex.run("device.health", {})
        self.assertTrue(r["ok"]); self.assertIsNotNone(r["payload"]["disk"])
    def test_file_roundtrip_chunked(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "sub", "f.bin")
            data = os.urandom(70000)
            w1 = self.ex.run("file.write", {"path": path, "offset": 0, "create_parents": True,
                "data_b64": base64.b64encode(data[:65536]).decode()})
            self.assertTrue(w1["ok"], w1)
            w2 = self.ex.run("file.write", {"path": path, "offset": 65536, "final": True,
                "sha256": hashlib.sha256(data).hexdigest(),
                "data_b64": base64.b64encode(data[65536:]).decode()})
            self.assertTrue(w2["ok"], w2); self.assertTrue(w2["payload"]["complete"])
            r = self.ex.run("file.read", {"path": path, "offset": 69000, "limit": 2000})
            self.assertTrue(r["ok"]); self.assertTrue(r["payload"]["eof"])
            self.assertEqual(base64.b64decode(r["payload"]["data_b64"]), data[69000:])
    def test_file_write_sha_mismatch_discards(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "f.bin")
            r = self.ex.run("file.write", {"path": path, "offset": 0, "final": True,
                "sha256": "0" * 64, "data_b64": base64.b64encode(b"abc").decode()})
            self.assertFalse(r["ok"]); self.assertFalse(os.path.exists(path))
    def test_relative_path_rejected(self):
        self.assertFalse(self.ex.run("file.read", {"path": "relative.txt"})["ok"])

class LinkFramingTests(unittest.TestCase):
    def test_encode_decode(self):
        msg = link_framing.register_message("gadget-abcdef", "Acer", executor.COMMAND_SPECS)
        wire = link_framing.encode_message(msg)
        dec = link_framing.MessageDecoder()
        self.assertEqual(dec.feed(wire[:3]), [])
        out = dec.feed(wire[3:])
        self.assertEqual(out[0]["method"], "link.register")
        self.assertEqual(out[0]["params"]["device_family"], "gadget")
        self.assertIn("system.run", out[0]["params"]["commands_v2"])
    def test_noise_stub_is_honest(self):
        from muse_gadget_win import noise_client
        s = noise_client.NoiseSession(noise_host="", vm_id="vm1", vm_auth_token="x", device=None, run_command=None)
        self.assertTrue(s.url.startswith("wss://hatch.metaaivm.com/v1/noise?vm_id="))
        import asyncio
        with self.assertRaises(noise_client.NoiseNotPortedError):
            asyncio.run(s.run(None))

class BleSetupTests(unittest.TestCase):
    def test_get_device_info_plaintext(self):
        from muse_gadget_win.ble_setup import SetupController
        from muse_gadget_win.pairing import PairingSession
        sent = []
        class T:
            def mtu(self): return 185
            def send_packets(self, pkts): sent.extend(pkts)
            def disconnect(self, d): pass
        class N:
            @staticmethod
            def is_online(): return True
            @staticmethod
            def current_connection_entry(): return {"ssid": "x", "rssi": -40, "secure": False}
        with tempfile.TemporaryDirectory() as d:
            from pathlib import Path
            ident = identity.load_or_create(Path(d))
            c = SetupController(pairing=PairingSession(node_id=ident.setup_node_id, device_id=ident.device_id,
                                mac=ident.mac, firmware_version="0.1.0"),
                                identity=ident, version="0.1.0", transport=T(), network=N(),
                                provision=lambda creds, commit: None)
            c.handle_message(json.dumps({"action": "get_device_info"}).encode())
            a = ble_framing.ChunkAssembler(); msg = None
            for p in sent:
                r = a.feed(p)
                if r is not None: msg = json.loads(r)
            self.assertEqual(msg["type"], "device_info")
            self.assertEqual(msg["model"], "hatch_link")
            self.assertEqual(msg["node_id"], ident.setup_node_id)
    def test_sensitive_action_needs_encryption(self):
        from muse_gadget_win.ble_setup import SetupController
        from muse_gadget_win.pairing import PairingSession
        sent = []
        class T:
            def mtu(self): return 185
            def send_packets(self, pkts): sent.extend(pkts)
            def disconnect(self, d): pass
        class N:
            @staticmethod
            def is_online(): return True
            @staticmethod
            def current_connection_entry(): return {"ssid": "x", "rssi": -40, "secure": False}
        ident = identity.Identity("02:00:00:00:00:01")
        c = SetupController(pairing=PairingSession(node_id="homelink-000001", device_id=ident.device_id,
                            mac=ident.mac, firmware_version="0.1.0"),
                            identity=ident, version="0.1.0", transport=T(), network=N(),
                            provision=lambda creds, commit: None)
        c.handle_message(json.dumps({"action": "provision_v2"}).encode())
        a = ble_framing.ChunkAssembler(); msg = None
        for p in sent:
            r = a.feed(p)
            if r is not None: msg = json.loads(r)
        self.assertEqual(msg["status"], "error_encryption_required")

if __name__ == "__main__": unittest.main()
