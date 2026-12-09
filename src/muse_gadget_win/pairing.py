"""Community pairing v5 — reimplementation from upstream pairing.py (read
as text, SPEC.md §2). P-256 ECDH, HKDF-SHA256, AES-256-GCM, policy
confirm_app, pairing_auth "none", epoch 0. No manufacturer proof; cannot
stop an active MITM — same warning as upstream.
"""
from __future__ import annotations
import base64, enum, hashlib, json, os, re, threading, time
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF, HKDFExpand

PAIRING_VERSION = 5
PAIRING_MODEL = "hatch_link"
PAIRING_SUITE = "p256-hkdf-sha256-aes-gcm-v1"
POLICY_BUTTON = "confirm_press"
POLICY_APP = "confirm_app"
AUTH_OFFICIAL = "fleet_ecdsa_p256_v1"
AUTH_COMMUNITY = "none"
BUTTON_CONFIRM_TIMEOUT_S = 60
RECORD_LABEL = "hatch-link ble setup v1"
SESSION_ID_LABEL = b"hatch-link session id v1"
CLIENT_FINISHED_TIMEOUT_S = 60
CONFIRMED_TIMEOUT_S = 120
PROVISIONING_TIMEOUT_S = 120
ERROR_INVALID_HELLO = "error_pairing_invalid_hello"
ERROR_DECRYPT = "error_pairing_decrypt"
_P256_POINT_BYTES, _NONCE_BYTES, _SESSION_ID_BYTES, _TAG_BYTES = 65, 16, 16, 16
_MAX_B64_CHARS, _MAX_CIPHERTEXT_B64_CHARS = 4096, 16384
_B64URL_RE = re.compile(r"[A-Za-z0-9_-]+")
_DECIMAL_RE = re.compile(r"[0-9]+")
_TO_DEVICE, _FROM_DEVICE = 0, 1

class PairingError(Exception):
    def __init__(self, status): super().__init__(status); self.status = status

class PairingState(enum.Enum):
    IDLE = "idle"; WAIT_CLIENT_FINISHED = "wait_client_finished"
    READY = "ready"; PROVISIONING = "provisioning"

def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")

def b64url_decode(text, max_chars=_MAX_B64_CHARS) -> bytes:
    if not isinstance(text, str) or not 0 < len(text) <= max_chars:
        raise ValueError("invalid base64url length")
    if len(text) % 4 == 1 or not _B64URL_RE.fullmatch(text):
        raise ValueError("invalid base64url")
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))

def parse_counter(text) -> int:
    if not isinstance(text, str) or not _DECIMAL_RE.fullmatch(text):
        raise ValueError("invalid counter")
    v = int(text)
    if v >= 1 << 64: raise ValueError("counter overflow")
    return v

def build_transcript(*, community, auth_epoch, policy, device_id, node_id, mac,
                     firmware_version, mobile_pub, device_pub, mobile_nonce, device_nonce) -> str:
    button = policy == POLICY_BUTTON
    if not (button or (community and policy == POLICY_APP)):
        raise ValueError(f"unsupported pairing policy: {policy!r}")
    if (auth_epoch != 0) if community else (auth_epoch <= 0):
        raise ValueError(f"invalid auth epoch: {auth_epoch}")
    fields = (device_id, node_id, mac, firmware_version, mobile_pub, device_pub, mobile_nonce, device_nonce)
    if not all(fields): raise ValueError("transcript fields must be non-empty")
    return "\n".join([
        f"hatch-link-pairing-v{PAIRING_VERSION}", f"version={PAIRING_VERSION}",
        "initiator_role=mobile", "responder_role=link",
        f"device_id={device_id}", f"node_id={node_id}", f"mac={mac}",
        f"model={PAIRING_MODEL}", f"firmware_version={firmware_version}",
        f"selected_cipher_suite={PAIRING_SUITE}",
        f"pairing_auth={AUTH_COMMUNITY if community else AUTH_OFFICIAL}",
        f"pairing_auth_epoch={auth_epoch}", f"pairing_policy={policy}",
        f"confirm_timeout_seconds={BUTTON_CONFIRM_TIMEOUT_S if button else 0}",
        f"mobile_pub={mobile_pub}", f"device_pub={device_pub}",
        f"mobile_nonce={mobile_nonce}", f"device_nonce={device_nonce}"])

def derive_session_keys(ecdh_secret, mobile_nonce, device_nonce, transcript_hash):
    """(mobile_tx_key, mobile_rx_key, session_id). Device decrypts with
    mobile_tx, encrypts with mobile_rx (upstream naming)."""
    salt = hashlib.sha256(mobile_nonce + device_nonce + transcript_hash).digest()
    session_secret = HKDF(algorithm=hashes.SHA256(), length=32, salt=salt,
                          info=RECORD_LABEL.encode()).derive(ecdh_secret)
    mobile_tx = HKDFExpand(algorithm=hashes.SHA256(), length=32, info=b"mobile->device").derive(session_secret)
    mobile_rx = HKDFExpand(algorithm=hashes.SHA256(), length=32, info=b"device->mobile").derive(session_secret)
    session_id = hashlib.sha256(SESSION_ID_LABEL + transcript_hash + ecdh_secret).digest()[:_SESSION_ID_BYTES]
    return mobile_tx, mobile_rx, session_id

def record_nonce(direction, counter): return bytes([direction, 0, 0, 0]) + counter.to_bytes(8, "big")
def record_aad(session_id_b64, direction, counter):
    arrow = "m2d" if direction == _TO_DEVICE else "d2m"
    return f"{RECORD_LABEL}|{session_id_b64}|{arrow}|{counter}".encode()

def _generate_device_key(): return ec.generate_private_key(ec.SECP256R1())

class PairingSession:
    def __init__(self, *, node_id, device_id, mac, firmware_version, sdk_token=None,
                 clock=time.monotonic, generate_key=_generate_device_key, random_bytes=os.urandom):
        self._node_id, self._device_id, self._mac = node_id, device_id, mac
        self._sdk_token = sdk_token
        self._firmware_version = firmware_version or "unknown"
        self._clock, self._generate_key, self._random_bytes = clock, generate_key, random_bytes
        self._lock = threading.Lock(); self._generation = 0; self._reset_locked()

    def device_info(self):
        return {"device_id": self._device_id, "mac": self._mac, "model": PAIRING_MODEL,
                "pairing_protocol": PAIRING_VERSION, "pairing_auth": AUTH_COMMUNITY,
                "pairing_auth_epoch": 0, "pairing_policy": POLICY_APP}
    @property
    def state(self):
        with self._lock: self._expire_locked(); return self._state
    @property
    def confirmed(self): return self.state in (PairingState.READY, PairingState.PROVISIONING)
    def is_current(self, generation):
        with self._lock: return generation != 0 and generation == self._generation
    def reset(self):
        with self._lock: self._reset_locked()

    def handle_hello(self, message):
        version = message.get("version")
        if (isinstance(version, bool) or not isinstance(version, (int, float))
                or version != PAIRING_VERSION or message.get("pairing_auth") != AUTH_COMMUNITY
                or message.get("pairing_policy") != POLICY_APP):
            raise PairingError(ERROR_INVALID_HELLO)
        with self._lock:
            self._reset_locked()
            try:
                mobile_pub = b64url_decode(message.get("mobile_pub"))
                mobile_nonce = b64url_decode(message.get("mobile_nonce"))
                if len(mobile_pub) != _P256_POINT_BYTES or mobile_pub[0] != 0x04 or len(mobile_nonce) != _NONCE_BYTES:
                    raise ValueError("invalid hello key material")
                peer = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), mobile_pub)
            except ValueError:
                self._reset_locked(); raise PairingError(ERROR_INVALID_HELLO) from None
            device_key = self._generate_key()
            device_pub = device_key.public_key().public_bytes(
                serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
            device_nonce = self._random_bytes(_NONCE_BYTES)
            transcript = build_transcript(community=True, auth_epoch=0, policy=POLICY_APP,
                device_id=self._device_id, node_id=self._node_id, mac=self._mac,
                firmware_version=self._firmware_version, mobile_pub=b64url_encode(mobile_pub),
                device_pub=b64url_encode(device_pub), mobile_nonce=b64url_encode(mobile_nonce),
                device_nonce=b64url_encode(device_nonce))
            transcript_hash = hashlib.sha256(transcript.encode()).digest()
            ecdh_secret = device_key.exchange(ec.ECDH(), peer)
            rx_key, tx_key, session_id = derive_session_keys(ecdh_secret, mobile_nonce, device_nonce, transcript_hash)
            self._rx, self._tx = AESGCM(rx_key), AESGCM(tx_key)
            self._session_id_b64 = b64url_encode(session_id)
            self._rx_counter = self._tx_counter = 0
            self._state = PairingState.WAIT_CLIENT_FINISHED
            self._deadline = self._clock() + CLIENT_FINISHED_TIMEOUT_S
            return {"type": "pairing_ready", "version": PAIRING_VERSION, "device_id": self._device_id,
                    "node_id": self._node_id, "mac": self._mac, "model": PAIRING_MODEL,
                    "firmware_version": self._firmware_version, "pairing_auth": AUTH_COMMUNITY,
                    "pairing_auth_epoch": 0, "pairing_policy": POLICY_APP,
                    "device_pub": b64url_encode(device_pub), "device_nonce": b64url_encode(device_nonce),
                    "transcript_hash": b64url_encode(transcript_hash), "session_id": self._session_id_b64}

    def decrypt(self, envelope):
        with self._lock:
            if self._expire_locked() or self._state is PairingState.IDLE:
                self._reset_locked(); raise PairingError(ERROR_DECRYPT)
            try:
                if envelope.get("session_id") != self._session_id_b64: raise ValueError("wrong session")
                counter = parse_counter(envelope.get("counter"))
                if counter != self._rx_counter: raise ValueError("unexpected counter")
                ciphertext = b64url_decode(envelope.get("ciphertext"), _MAX_CIPHERTEXT_B64_CHARS)
                tag = b64url_decode(envelope.get("tag"))
                if len(tag) != _TAG_BYTES: raise ValueError("invalid tag length")
                plaintext = self._rx.decrypt(record_nonce(_TO_DEVICE, counter), ciphertext + tag,
                    record_aad(self._session_id_b64, _TO_DEVICE, counter)).decode("utf-8")
            except (ValueError, InvalidTag):
                self._reset_locked(); raise PairingError(ERROR_DECRYPT) from None
            self._rx_counter += 1
            return plaintext

    def handle_client_finished(self, command):
        with self._lock:
            ok = (command == {"action": "pairing_client_finished"} and not self._expire_locked()
                  and self._state is PairingState.WAIT_CLIENT_FINISHED and self._rx_counter == 1)
            if not ok: self._reset_locked(); return 0
            self._advance_generation_locked(); self._state = PairingState.READY
            self._deadline = self._clock() + CONFIRMED_TIMEOUT_S
            return self._generation

    def mark_provisioning(self):
        with self._lock:
            if not self._expire_locked() and self._state is PairingState.READY:
                self._advance_generation_locked(); self._state = PairingState.PROVISIONING
                self._deadline = self._clock() + PROVISIONING_TIMEOUT_S
            return self._generation if self._state is PairingState.PROVISIONING else 0
    def extend_provisioning(self, generation):
        with self._lock:
            valid = self._provisioning_locked(generation)
            if valid: self._deadline = self._clock() + PROVISIONING_TIMEOUT_S
            return valid
    def commit_provisioning(self, generation, commit):
        with self._lock: return self._provisioning_locked(generation) and bool(commit())

    def encrypt_json(self, plaintext, generation=0):
        with self._lock:
            if (generation and generation != self._generation) or self._expire_locked() or self._state is PairingState.IDLE:
                return None
            counter = self._tx_counter
            sealed = self._tx.encrypt(record_nonce(_FROM_DEVICE, counter), plaintext.encode("utf-8"),
                                      record_aad(self._session_id_b64, _FROM_DEVICE, counter))
            self._tx_counter += 1
            return {"type": "pairing_encrypted", "session_id": self._session_id_b64, "counter": str(counter),
                    "ciphertext": b64url_encode(sealed[:-_TAG_BYTES]), "tag": b64url_encode(sealed[-_TAG_BYTES:])}

    def encrypt_status(self, status, generation=0):
        message = {"type": "status", "status": status}
        if self._sdk_token and status == "pairing_confirmed": message["sdk_token"] = self._sdk_token
        return self.encrypt_json(json.dumps(message, separators=(",", ":")), generation)

    def _provisioning_locked(self, generation):
        return (generation != 0 and generation == self._generation and not self._expire_locked()
                and self._state is PairingState.PROVISIONING)
    def _advance_generation_locked(self): self._generation += 1
    def _reset_locked(self): self._advance_generation_locked(); self._clear_locked()
    def _clear_locked(self):
        self._state = PairingState.IDLE; self._deadline = 0.0
        self._rx = self._tx = None; self._session_id_b64 = ""; self._rx_counter = self._tx_counter = 0
    def _expire_locked(self):
        if self._state is PairingState.IDLE or self._clock() <= self._deadline: return False
        self._clear_locked(); return True
