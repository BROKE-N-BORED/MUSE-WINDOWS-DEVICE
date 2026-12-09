"""Muse device API client — port of upstream muse_api.py (stdlib only).

GET  {api_root}/fetch_vms          Authorization: Bearer <device access_token>
POST {api_root}/device_token/refresh  Authorization: Bearer hatch_refresh:<raw>
Redirects: at most 5, same origin only; POST only on 307/308.
"""
from __future__ import annotations
import json, platform, urllib.error, urllib.request
from . import __version__, server_hosts

API_BASE = "https://api.muse.ai"
FETCH_PATH = "/fetch_vms"
REFRESH_PATH = "/device_token/refresh"
FETCH_TIMEOUT_S = 15

def api_root(api_url_v2: str = "") -> str:
    if not server_hosts.api_allowed(api_url_v2):
        api_url_v2 = ""
    return (api_url_v2 or API_BASE).rstrip("/")

def user_agent():
    return f"musegadget-win/{__version__} ({platform.system()} {platform.machine()}) Python/{platform.python_version()}"

def fetch_vms_with_status(access_token, root=None):
    root = root or api_root()
    req = urllib.request.Request(root + FETCH_PATH, method="GET")
    req.add_header("Authorization", f"Bearer {access_token}")
    req.add_header("X-API-Version", "1.0.0")
    req.add_header("User-Agent", user_agent())
    try:
        with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT_S) as resp:
            status, data = resp.getcode(), json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return [], exc.code
    except Exception:
        return [], None
    if not isinstance(data, dict) or data.get("error_title") or data.get("backend_error_code"):
        return [], status
    vms = []
    for entry in data.get("vm_list") or []:
        if not isinstance(entry, dict): continue
        vm_url, vm_token = entry.get("vm_ws_url") or entry.get("vm_url"), entry.get("vm_token")
        if vm_url and vm_token:
            vms.append({"vm_url": vm_url, "vm_auth_token": vm_token,
                        "vm_name": entry.get("vm_name", ""), "vm_id": entry.get("vm_id", ""),
                        "is_default": bool(entry.get("default", False))})
    return vms, status

def refresh_device_token(refresh_token, device_id, root=None, sdk_token=None):
    root = root or api_root()
    raw = refresh_token.rsplit(":", 1)[-1]
    body = {"device_id": device_id}
    if sdk_token: body["sdk_token"] = sdk_token
    req = urllib.request.Request(root + REFRESH_PATH, data=json.dumps(body).encode(), method="POST")
    req.add_header("Authorization", f"Bearer hatch_refresh:{raw}")
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", user_agent())
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return None, exc.code
    except Exception:
        return None, None
    if isinstance(data, dict) and isinstance(data.get("payload"), dict):
        data = data["payload"]
    if isinstance(data, dict) and data.get("access_token") and data.get("refresh_token"):
        return data, 200
    return None, 200

def select_vm(vms, preferred_vm_id=""):
    """Upstream service.select_vm rules 3-4 (no device key / device.set_vm)."""
    if preferred_vm_id:
        for vm in vms:
            if vm.get("vm_id") == preferred_vm_id: return vm
    for vm in vms:
        if vm.get("is_default"): return vm
    return vms[0] if vms else None
