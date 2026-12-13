"""Carbon-copy checks against the XP installed tree: BLE framing, identity,
a real Noise XX handshake. Not a replacement for upstream's own suite,
which was not in the XP archive (see ../UPSTREAM-DIFF.md).
"""

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine" / "src"))

from musegadget import identity  # noqa: E402
from musegadget.ble_framing import ChunkAssembler, encode_chunks  # noqa: E402


class Framing(unittest.TestCase):
    def test_round_trip_at_several_mtus(self):
        message = bytes(range(256)) * 8
        for mtu in (23, 163, 247, 512):
            packets = encode_chunks(message, mtu)
            self.assertTrue(all(len(p) <= min(mtu - 3, 160) for p in packets))
            assembler, done = ChunkAssembler(), None
            for packet in packets:
                done = assembler.feed(packet)
            self.assertEqual(done, message, mtu)

    def test_unchunked_and_out_of_order(self):
        self.assertEqual(ChunkAssembler().feed(b"plain"), b"plain")
        packets = encode_chunks(b"x" * 500, 163)
        assembler = ChunkAssembler()
        self.assertIsNone(assembler.feed(packets[0]))
        self.assertIsNone(assembler.feed(packets[2]))  # gap: discarded


class IdentityAndHosts(unittest.TestCase):
    def test_identity_is_stable_and_names_agree(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = identity.load_or_create(Path(tmp),
                                            random_bytes=lambda n: b"\x00\x11\x22\x33\x44\x55")
            again = identity.load_or_create(Path(tmp))
            self.assertEqual(first.mac, again.mac)
            self.assertEqual(first.node_id, "homelink-334455")  # XP: gadget ids off by default
            self.assertEqual(first.ble_name, "MuseGadget334455")  # no separator


@unittest.skipUnless(importlib.util.find_spec("cryptography"),
                     "cryptography is not installed in this interpreter")
class Noise(unittest.TestCase):
    def test_real_xx_handshake_both_ways(self):
        from musegadget.noise import NoiseXXInitiator, NoiseXXResponder

        initiator, responder = NoiseXXInitiator(), NoiseXXResponder(payload=b"hello")
        initiator.initialize()
        responder.initialize()
        payload = initiator.read_message2(
            responder.read_message1_and_write_message2(initiator.write_message1()))
        self.assertEqual(payload, b"hello")
        responder.read_message3(initiator.write_message3())
        send, receive = initiator.split()
        their_send, their_receive = responder.split()
        self.assertEqual(
            their_receive.decrypt_with_ad(b"", send.encrypt_with_ad(b"", b"ping")), b"ping")
        self.assertEqual(
            receive.decrypt_with_ad(b"", their_send.encrypt_with_ad(b"", b"pong")), b"pong")


if __name__ == "__main__":
    unittest.main()
