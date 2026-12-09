"""Post-Noise control-stream framing + link.register — from upstream
AGENTS.md "Talking to the Muse" (link_client.py itself was summarised,
not read line-by-line; see SPEC.md GAP-2).

After the Noise handshake, the device opens POST /api/gadget/control on
the VM's Gadget API service (SERVICE_GADGET, 6) and leaves the body open;
other requests go to SERVICE_DAEMON. Both directions carry JSON messages,
each prefixed with a little-endian u32 length. The device sends
link.register, then a link.result for each link.invoke. link.unpaired
means the Muse removed the device. VM accepts at most 256 KiB per
control message.
"""
from __future__ import annotations
import json, struct, uuid
from . import MODEL_ID, MODEL_NAME, __version__

MAX_CONTROL_MESSAGE_BYTES = 256 * 1024
SERVICE_GADGET = 6
CONTROL_PATH = "/api/gadget/control"   # current AGENTS.md; older builds used /link-control (GAP-2)

def encode_message(obj: dict) -> bytes:
    body = json.dumps(obj, separators=(",", ":")).encode("utf-8")
    if len(body) + 4 > MAX_CONTROL_MESSAGE_BYTES:
        raise ValueError("control message too large")
    return struct.pack("<I", len(body)) + body

class MessageDecoder:
    def __init__(self): self._buf = bytearray()
    def feed(self, data: bytes):
        self._buf += data
        out = []
        while len(self._buf) >= 4:
            (n,) = struct.unpack_from("<I", self._buf)
            if n > MAX_CONTROL_MESSAGE_BYTES: raise ValueError("oversize control message")
            if len(self._buf) < 4 + n: break
            out.append(json.loads(bytes(self._buf[4:4 + n]).decode("utf-8")))
            del self._buf[:4 + n]
        return out

def register_message(node_id, display_name, commands, *, platform_name="linux",
                     model_id=MODEL_ID, model_name=MODEL_NAME, guide=None, request_id=None):
    """link.register envelope. platform_name defaults to "linux" because
    that is the only value the Linux client is documented to send
    (AGENTS.md: 'Register as platform: "linux"'); whether the server
    accepts "windows" is GAP-3 in SPEC.md."""
    params = {"node_id": node_id, "display_name": display_name, "platform": platform_name,
              "version": __version__, "device_family": "gadget",
              "model_id": model_id, "metadata": {"model_name": model_name},
              "is_wakeup_supported": False, "commands_v2": commands}
    if guide: params["guide"] = guide
    return {"type": "req", "id": request_id or uuid.uuid4().hex, "method": "link.register", "params": params}

def result_message(invoke_id, result: dict) -> dict:
    return {"type": "res", "id": invoke_id, "ok": result.get("ok", False),
            "payload": result.get("payload"), "error": result.get("error")}
