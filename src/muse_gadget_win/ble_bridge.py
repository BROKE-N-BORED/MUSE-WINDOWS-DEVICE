"""Transport bridge to the C# BleHelper (src/BleHelper).

Why a helper: Python's bleak is a BLE *central* only — it cannot advertise
or serve GATT. The pythonnet/winrt projections can reach WinRT GATT
server APIs but their async + delegate ergonomics for
GattServiceProvider are fragile across Python versions; a tiny .NET
helper using the documented WinRT APIs directly is the stack that
reliably advertises on Windows 10 (see SPEC.md §6). The helper speaks
JSON lines on stdin/stdout; packets are base64.

Helper protocol:
  in : {"cmd":"start","local_name":"MuseGadgetXXXXXX"}
       {"cmd":"notify","data_b64":"..."}   (one BLE packet per call)
       {"cmd":"disconnect"}  {"cmd":"stop"}
  out: {"event":"ready","peripheral_role_supported":true,"max_pdu":...}
       {"event":"write","data_b64":"..."}  (a write to RX)
       {"event":"subscribed"} {"event":"disconnected"} {"event":"error","message":"..."}
This module also implements the SetupController Transport interface
(send_packets / mtu / disconnect) on top of it.
"""
from __future__ import annotations
import base64, json, subprocess, sys, threading
from pathlib import Path
from .ble_framing import CHUNK_STAGGER_S, MAX_PACKET_BYTES
import time

SERVICE_UUID = "7fdd3d1c-38ea-46cf-8b46-314ecf5f240c"
RX_UUID = "4d593029-28a2-4a6e-a1f0-3c2d5e8f9b01"
TX_UUID = "d75dc4ca-7b2b-4e9c-8f0a-1d2e3f4a5b6c"
PAIRED_FLAG_COMPANY_ID = 0xFFFF
_ASSUMED_MTU = MAX_PACKET_BYTES + 3

def helper_candidates() -> list:
    # Frozen (PyInstaller) layout: <app>/MuseGadgetWin.exe + <app>/BleHelper/BleHelper.exe
    # Installed source layout: <app>/BleHelper/BleHelper.exe ; dev: src/BleHelper/bin/...
    here = Path(__file__).resolve()
    candidates = []
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / "BleHelper" / "BleHelper.exe")
    candidates += [here.parents[1] / "BleHelper" / "BleHelper.exe",
                   here.parents[1] / "BleHelper" / "bin" / "Release" / "net8.0-windows10.0.19041.0" / "BleHelper.exe",
                   here.parents[1] / "BleHelper" / "bin" / "Release" / "net8.0-windows10.0.19041.0" / "win-x64" / "BleHelper.exe",
                   here.parents[2] / "BleHelper.exe"]
    return candidates

def helper_path() -> Path:
    for candidate in helper_candidates():
        if candidate.exists(): return candidate
    return helper_candidates()[0]

class BleHelperTransport:
    def __init__(self, local_name, on_write, on_disconnect, on_event=lambda e: None):
        self._local_name, self._on_write, self._on_disconnect = local_name, on_write, on_disconnect
        self._on_event = on_event
        self._proc = None; self._mtu = _ASSUMED_MTU; self._send_lock = threading.Lock()
    def mtu(self): return self._mtu
    def start(self):
        exe = helper_path()
        if not exe.exists():
            raise FileNotFoundError(f"BleHelper not found at {exe} — reinstall Muse Gadget for Windows from MuseGadgetSetup.exe")
        self._proc = subprocess.Popen([str(exe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL, text=True, bufsize=1)
        threading.Thread(target=self._reader, name="ble-helper", daemon=True).start()
        self._send({"cmd": "start", "local_name": self._local_name,
                    "service_uuid": SERVICE_UUID, "rx_uuid": RX_UUID, "tx_uuid": TX_UUID})
    def _send(self, obj):
        if self._proc and self._proc.stdin:
            self._proc.stdin.write(json.dumps(obj) + "\n"); self._proc.stdin.flush()
    def _reader(self):
        for line in self._proc.stdout:
            try: event = json.loads(line)
            except ValueError: continue
            self._on_event(event)
            kind = event.get("event")
            if kind == "write":
                if "mtu" in event: self._mtu = int(event["mtu"])
                self._on_write(base64.b64decode(event.get("data_b64", "")))
            elif kind == "disconnected": self._on_disconnect()
    def send_packets(self, packets):
        with self._send_lock:
            for i, packet in enumerate(packets):
                if i: time.sleep(CHUNK_STAGGER_S)
                self._send({"cmd": "notify", "data_b64": base64.b64encode(packet).decode()})
    def disconnect(self, delay=0.0):
        threading.Timer(max(delay, 0.0), lambda: self._send({"cmd": "disconnect"})).start()
    def stop(self):
        self._send({"cmd": "stop"})
        if self._proc: self._proc.terminate()
