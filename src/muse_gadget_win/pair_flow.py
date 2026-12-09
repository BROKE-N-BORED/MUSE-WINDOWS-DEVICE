"""Pairing orchestration — port of upstream pair.py, minus BlueZ:
verifies the provisioned device tokens with fetch_vms BEFORE saving them,
then saves pairing.json under the pairing lock (commit_provisioning).
Setup window: 600 s (10 minutes), as upstream.
"""
from __future__ import annotations
import enum, threading, time
from dataclasses import dataclass
from . import __version__, config, identity, muse_api
from .ble_setup import ProvisionFailed, SetupController
from .network_win import WindowsNetwork
from .pairing import PairingSession

SETUP_WINDOW_S = 600

class PairOutcome(enum.Enum):
    PAIRED = "paired"; ALREADY_PAIRED = "already_paired"
    INVALID_SDK_TOKEN = "invalid_sdk_token"; WINDOW_CLOSED = "window_closed"

@dataclass(frozen=True)
class PairResult:
    outcome: PairOutcome
    sdk_token_problem: str | None = None

@dataclass(frozen=True)
class SetupWindow:
    ble_name: str; timeout_s: int; has_sdk_token: bool

def verify_and_save(credentials, commit, sdk_token=None, node_id=None):
    api_url = credentials.api_url if credentials.api_url.startswith("https://") else ""
    api_url_v2 = credentials.api_url_v2 if credentials.api_url_v2.startswith("https://") else ""
    vms, status = muse_api.fetch_vms_with_status(credentials.access_token, muse_api.api_root(api_url_v2))
    if not vms: raise ProvisionFailed("auth_failed")
    record = {"access_token": credentials.access_token, "refresh_token": credentials.refresh_token,
              "token_type": "device", "username": credentials.username, "api_url": api_url,
              "api_url_v2": api_url_v2, "noise_host": credentials.noise_host,
              "access_token_saved_at": int(time.time()),
              "sdk_token_hint": (sdk_token[:12] if sdk_token else "none")}
    if credentials.preferred_vm_id: record["preferred_vm_id"] = credentials.preferred_vm_id
    if node_id: record["node_id"] = node_id
    def save():
        config.save_pairing(record); return True
    if not commit(save): raise ProvisionFailed("error_storage")

def pair(*, transport_factory, on_open, force=False, timeout_s=SETUP_WINDOW_S, log=lambda s: None):
    """transport_factory(local_name, on_write, on_disconnect) -> transport
    with .start()/.stop() and the ble_bridge Transport interface."""
    if config.load_json(config.PAIRING_FILE) and not force:
        return PairResult(PairOutcome.ALREADY_PAIRED)
    try: sdk_token = config.sdk_token()
    except ValueError as exc:
        return PairResult(PairOutcome.INVALID_SDK_TOKEN, sdk_token_problem=str(exc))
    ident = identity.load_or_create()
    pairing = PairingSession(node_id=ident.setup_node_id, device_id=ident.device_id, mac=ident.mac,
                             firmware_version=__version__, sdk_token=sdk_token)
    completed = threading.Event(); holder = {}
    transport = transport_factory(ident.ble_name,
                                  lambda p: holder["c"].on_write(p),
                                  lambda: holder["c"].on_disconnect())
    controller = SetupController(pairing=pairing, identity=ident, version=__version__,
                                 transport=transport, network=WindowsNetwork(),
                                 provision=lambda creds, commit: verify_and_save(
                                     creds, commit, sdk_token, ident.setup_node_id),
                                 on_complete=completed.set)
    holder["c"] = controller
    on_open(SetupWindow(ident.ble_name, timeout_s, sdk_token is not None))
    controller.start(); transport.start()
    completed.wait(timeout_s)
    try: transport.stop()
    except Exception: pass
    controller.stop()
    return PairResult(PairOutcome.PAIRED if completed.is_set() else PairOutcome.WINDOW_CLOSED)
