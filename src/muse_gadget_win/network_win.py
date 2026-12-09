"""Windows network helpers for setup: online check + current Wi-Fi entry.
Upstream network.py: is_online = TCP 443 to api.muse.ai; the one scan
entry offered is {"ssid": <current SSID or "Use current connection">,
"rssi": -40, "secure": False} — the device is already online and ignores
the Wi-Fi fields provision_v2 sends back.
"""
from __future__ import annotations
import socket, subprocess
CURRENT_CONNECTION_LABEL = "Use current connection"

def is_online(timeout=5.0):
    try:
        with socket.create_connection(("api.muse.ai", 443), timeout=timeout): return True
    except OSError: return False

def active_wifi_ssid():
    if __import__("os").name != "nt": return None
    try:
        out = subprocess.run(["netsh", "wlan", "show", "interfaces"],
                             capture_output=True, text=True, timeout=5, check=False).stdout
    except (OSError, subprocess.TimeoutExpired): return None
    for line in out.splitlines():
        key, _, value = line.partition(":")
        if key.strip().lower() == "ssid" and value.strip(): return value.strip()
    return None

def current_connection_entry():
    return {"ssid": active_wifi_ssid() or CURRENT_CONNECTION_LABEL, "rssi": -40, "secure": False}

class WindowsNetwork:
    is_online = staticmethod(is_online)
    current_connection_entry = staticmethod(current_connection_entry)
