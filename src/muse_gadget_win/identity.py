"""Stable device identity — port of upstream identity.py.

A random, locally administered MAC-shaped value, generated once and kept
across unpairing. It is NOT a hardware address. node id and BLE name end
in the same six hex digits, as the Muse apps expect.
"""
from __future__ import annotations
import os, re
from dataclasses import dataclass, replace
from . import config

NODE_ID_PREFIX = "gadget-"
LEGACY_NODE_ID_PREFIX = "homelink-"
BLE_NAME_PREFIX = "MuseGadget"
_MAC_RE = re.compile(r"[0-9a-f]{2}(:[0-9a-f]{2}){5}")
_NODE_ID_RE = re.compile(r"[a-z]+-[0-9a-f]{6}")

def gadget_node_ids() -> bool:
    # Windows port default: offer gadget- ids (this is a gadget, not a Home Link).
    # Set MUSEGADGET_GADGET_NODE_ID=0 to offer legacy homelink- ids instead.
    return os.environ.get("MUSEGADGET_GADGET_NODE_ID", "1") == "1"

@dataclass(frozen=True)
class Identity:
    mac: str
    paired: str | None = None
    @property
    def suffix(self): return self.mac.replace(":", "")[-6:]
    @property
    def setup_node_id(self):
        return (NODE_ID_PREFIX if gadget_node_ids() else LEGACY_NODE_ID_PREFIX) + self.suffix
    @property
    def legacy_node_id(self): return LEGACY_NODE_ID_PREFIX + self.suffix
    @property
    def node_id(self): return self.paired or self.setup_node_id
    @property
    def device_id(self): return "hatch-link:" + self.mac
    @property
    def ble_name(self): return BLE_NAME_PREFIX + self.suffix.upper()
    def paired_node_id(self, pairing):
        stored = pairing.get("node_id") if isinstance(pairing, dict) else None
        return stored if isinstance(stored, str) and _NODE_ID_RE.fullmatch(stored) else self.legacy_node_id
    def for_pairing(self, pairing):
        return replace(self, paired=self.paired_node_id(pairing) if pairing else None)

def generate_mac(random_bytes=os.urandom):
    octets = bytearray(random_bytes(6))
    octets[0] = (octets[0] & 0xFC) | 0x02  # unicast, locally administered
    return ":".join(f"{b:02x}" for b in octets)

def load_or_create(directory=None, random_bytes=os.urandom):
    stored = config.load_json(config.IDENTITY_FILE, directory) or {}
    mac = stored.get("mac")
    if isinstance(mac, str) and _MAC_RE.fullmatch(mac):
        identity = Identity(mac)
    else:
        identity = Identity(generate_mac(random_bytes))
        config.save_json(config.IDENTITY_FILE, {"mac": identity.mac}, directory)
    return identity.for_pairing(config.load_json(config.PAIRING_FILE, directory))
