"""BLE setup commands behind the GATT characteristics — port of upstream
ble_setup.py (transport-independent). One client at a time; messages in
arrival order; sensitive actions only inside encrypted records, and only
after pairing_client_finished confirms the session.
"""
from __future__ import annotations
import json, logging, queue, threading
from dataclasses import dataclass
from . import server_hosts
from .ble_framing import ChunkAssembler, encode_chunks
from .pairing import PairingError

log = logging.getLogger(__name__)
SENSITIVE_ACTIONS = frozenset({"provision", "provision_v2", "wifi_scan", "ota",
                               "device.ota", "unpair", "set_wifi", "set_auth"})
VM_ID_MAX = 64

@dataclass(frozen=True)
class Credentials:
    access_token: str; refresh_token: str; username: str
    api_url: str; api_url_v2: str; noise_host: str; preferred_vm_id: str = ""

def preferred_vm(value):
    if value is None or value == "": return ""
    if isinstance(value, str) and 0 < len(value) <= VM_ID_MAX and all("!" <= c <= "~" for c in value):
        return value
    return ""

class ProvisionFailed(Exception):
    def __init__(self, status): super().__init__(status); self.status = status

def _compact(obj): return json.dumps(obj, separators=(",", ":"))

class SetupController:
    def __init__(self, *, pairing, identity, version, transport, network, provision, on_complete=lambda: None):
        self._pairing, self._identity, self._version = pairing, identity, version
        self._transport, self._network, self._provision = transport, network, provision
        self._on_complete = on_complete
        self._assembler = ChunkAssembler()
        self._inbox = queue.Queue(); self._tx_lock = threading.Lock()
        self._state_lock = threading.Lock(); self._plaintext_blocked = False; self._provisioning = False

    # transport callbacks
    def on_write(self, packet):
        message = self._assembler.feed(packet)
        if message is not None: self._inbox.put(message)
    def on_disconnect(self):
        self._assembler.reset()
        with self._state_lock: self._plaintext_blocked = False
        self._pairing.reset()
    def start(self): threading.Thread(target=self._run, name="ble-setup", daemon=True).start()
    def stop(self): self._inbox.put(None)
    def _run(self):
        while (message := self._inbox.get()) is not None:
            try: self.handle_message(message)
            except Exception: log.exception("setup command failed")

    # sending
    def send_json(self, obj):
        with self._tx_lock:
            self._transport.send_packets(encode_chunks(_compact(obj).encode(), self._transport.mtu()))
    def send_encrypted_json(self, obj, generation=0):
        envelope = self._pairing.encrypt_json(_compact(obj), generation)
        if envelope is not None: self.send_json(envelope)
    def send_status(self, status, generation=0):
        envelope = self._pairing.encrypt_status(status, generation)
        if envelope is not None: self.send_json(envelope)
        else: self.send_json({"type": "status", "status": status})

    def device_info(self):
        return {"type": "device_info", "node_id": self._identity.setup_node_id,
                "version": self._version, **self._pairing.device_info(),
                "build_sha": "", "network_ready": self._network.is_online()}

    def handle_message(self, raw, decrypted=False):
        try: command = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
            self.send_status("error_invalid_command"); return
        if not isinstance(command, dict): self.send_status("error_invalid_command"); return
        action = command.get("action"); action = action if isinstance(action, str) else ""
        with self._state_lock: plaintext_blocked = self._plaintext_blocked
        if not decrypted and action == "pairing_client_hello": self._handle_hello(command)
        elif not decrypted and action == "pairing_encrypted": self._handle_record(command)
        elif action == "get_device_info": self.send_json(self.device_info())
        elif not decrypted and plaintext_blocked: log.warning("plaintext ignored after pairing started: %s", action)
        elif not decrypted and action in SENSITIVE_ACTIONS: self.send_status("error_encryption_required")
        elif decrypted and action == "pairing_client_finished": self._handle_client_finished(command)
        elif decrypted and action in SENSITIVE_ACTIONS and not self._pairing.confirmed:
            self.send_status("error_pairing_confirm_required")
        elif decrypted and action == "wifi_scan":
            networks = [self._network.current_connection_entry()] if self._network.is_online() else []
            self.send_encrypted_json({"type": "wifi_scan_result", "networks": networks})
        elif decrypted and action == "provision_v2": self._handle_provision(command)
        else: self.send_status("error_unknown_action")

    def _handle_hello(self, command):
        try: ready = self._pairing.handle_hello(command)
        except PairingError as err: self.send_status(err.status); return
        with self._state_lock: self._plaintext_blocked = True
        self.send_json(ready)
    def _handle_record(self, envelope):
        try: plaintext = self._pairing.decrypt(envelope)
        except PairingError as err:
            self.send_status(err.status); self._transport.disconnect(0.3); return
        self.handle_message(plaintext.encode("utf-8"), decrypted=True)
    def _handle_client_finished(self, command):
        generation = self._pairing.handle_client_finished(command)
        if not generation:
            self.send_status("error_pairing_decrypt"); self._transport.disconnect(0.3); return
        self.send_status("pairing_confirmed", generation)
    def _handle_provision(self, command):
        def text(key):
            v = command.get(key); return v if isinstance(v, str) else ""
        if (not isinstance(command.get("ssid"), str) or not isinstance(command.get("password"), str)
                or not text("access_token") or not text("refresh_token") or text("token_type") != "device"):
            self.send_status("error_missing_credentials"); return
        if not (server_hosts.api_allowed(text("api_url")) and server_hosts.api_allowed(text("api_url_v2"))
                and server_hosts.noise_allowed(text("noise_host"))):
            self.send_status("error_invalid_host"); return
        with self._state_lock:
            if self._provisioning: refusal, generation = "error_operation_in_progress", 0
            else:
                generation = self._pairing.mark_provisioning()
                refusal = None if generation else "error_pairing_confirm_required"
                self._provisioning = bool(generation)
        if refusal: self.send_status(refusal); return
        credentials = Credentials(text("access_token"), text("refresh_token"), text("username"),
                                  text("api_url"), text("api_url_v2"), text("noise_host"),
                                  preferred_vm(command.get("preferred_vm_id")))
        threading.Thread(target=self._run_provision, args=(credentials, generation),
                         name="provision", daemon=True).start()
    def _run_provision(self, credentials, generation):
        try:
            self.send_status("wifi_connecting", generation)
            if not self._network.is_online():
                self._pairing.extend_provisioning(generation); self.send_status("wifi_failed", generation); return
            self.send_status("wifi_connected", generation)
            try: self._provision(credentials, lambda save: self._pairing.commit_provisioning(generation, save))
            except ProvisionFailed as err: self.send_status(err.status, generation); return
            self.send_status("auth_ok", generation); self._on_complete()
        finally:
            with self._state_lock: self._provisioning = False
