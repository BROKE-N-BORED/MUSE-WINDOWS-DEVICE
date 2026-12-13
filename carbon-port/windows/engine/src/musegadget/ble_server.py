# Copyright (c) Meta Platforms, Inc. and affiliates.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Windows BLE peripheral for Muse Gadget setup: the one wholesale replacement.

Upstream's ``ble_server.py`` is BlueZ over D-Bus with a GLib loop, none of
which exists on Windows. This file keeps its public shape exactly -- the UUID
constants, ``BleServer(local_name, on_write, on_disconnect)``, ``mtu()``,
``send_packets()`` with upstream's pacing, ``disconnect(delay)``, ``run()``
and ``stop()`` -- and puts the radio in a small native helper process (WinRT
``GattServiceProvider``; see WINRT-BLE-NOTES.md). All framing, pairing and
setup logic stays in the carbon-copy Python.

The helper is the executable named by ``MUSEGADGET_BLE_HELPER``, started as
``<helper> --ble-helper <local_name>``. One JSON object per line, both ways:

    helper -> here, on its stdout
        {"event": "log", "message": str}
        {"event": "started"}
        {"event": "write", "data_b64": str, "mtu": int (optional)}
        {"event": "disconnect"}
        {"event": "error", "message": str}
        {"event": "status", "message": str}
    here -> helper, on its stdin
        {"cmd": "notify", "data_b64": str}
        {"cmd": "disconnect"}
        {"cmd": "stop"}

Honesty rules: ``started`` is the helper's to say, only once Windows reports
the advertisement actually started, and nothing here claims the laptop is
advertising as ``MuseGadgetXXXXXX`` -- Windows controls the Bluetooth name,
so it may appear under its Windows friendly name. A helper that fails before
``started``, or dies under a running setup, raises with its own message.
Packet bytes are never logged, in either direction: setup writes carry the
pairing.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import os
import subprocess
import threading
import time
from typing import Callable

from musegadget.ble_framing import CHUNK_STAGGER_S, MAX_PACKET_BYTES

log = logging.getLogger(__name__)

SERVICE_UUID = "7fdd3d1c-38ea-46cf-8b46-314ecf5f240c"
RX_UUID = "4d593029-28a2-4a6e-a1f0-3c2d5e8f9b01"
TX_UUID = "d75dc4ca-7b2b-4e9c-8f0a-1d2e3f4a5b6c"

# Manufacturer data the apps read as the device's paired flag. 0xFFFF is the
# unassigned company id; the value is informational, not authenticated.
# Kept from upstream for the record: WinRT's GattServiceProvider cannot put
# manufacturer data in its connectable advertisement, so on Windows the flag
# is simply not on the air (WINRT-BLE-NOTES.md).
PAIRED_FLAG_COMPANY_ID = 0xFFFF

HELPER_ENV = "MUSEGADGET_BLE_HELPER"

# Until the helper reports the negotiated MTU, assume one large enough for
# full 160-byte packets, as upstream does until BlueZ reports it.
_ASSUMED_MTU = MAX_PACKET_BYTES + 3
# How long stop() gives the helper to leave on its own before ending it.
_STOP_GRACE_S = 5.0


class BleServer:
    """Owns the adapter while setup is open; implements the setup Transport."""

    def __init__(
        self,
        local_name: str,
        on_write: Callable[[bytes], None],
        on_disconnect: Callable[[], None],
    ) -> None:
        self._local_name = local_name
        self._on_write = on_write
        self._on_disconnect = on_disconnect
        self._mtu = _ASSUMED_MTU
        self._lock = threading.Lock()
        self._stdin_lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._started = False
        self._stop_requested = False
        self._last_error = ""

    # -- Transport --------------------------------------------------------------

    def mtu(self) -> int:
        with self._lock:
            return self._mtu

    def send_packets(self, packets: list[bytes]) -> None:
        for i, packet in enumerate(packets):
            if i:
                time.sleep(CHUNK_STAGGER_S)
            self._send({"cmd": "notify",
                        "data_b64": base64.b64encode(packet).decode("ascii")})

    def disconnect(self, delay: float) -> None:
        # WinRT has no API to force-disconnect a central; the helper logs that
        # and resets its own state. The request still goes, on upstream's delay.
        timer = threading.Timer(delay, self._send_quietly, args=({"cmd": "disconnect"},))
        timer.daemon = True
        timer.start()

    # -- Lifecycle --------------------------------------------------------------

    def run(self) -> None:
        """Start the helper and serve until :meth:`stop`. Blocks.

        Raises RuntimeError if no helper is configured, if it cannot start,
        if it reports an error before ``started``, or if it exits while setup
        is open. Returns normally only when stop() asked it to leave.
        """
        helper = os.environ.get(HELPER_ENV)
        if not helper:
            raise RuntimeError(
                f"{HELPER_ENV} is not set: the Windows Bluetooth helper "
                "executable is not configured, so setup cannot open")
        options: dict = {}
        if hasattr(subprocess, "CREATE_NO_WINDOW"):
            options["creationflags"] = subprocess.CREATE_NO_WINDOW
        try:
            proc = self._proc = subprocess.Popen(
                [helper, "--ble-helper", self._local_name],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace", bufsize=1, **options)
        except OSError as exc:
            raise RuntimeError(f"could not start the Bluetooth helper {helper}: {exc}") from exc
        threading.Thread(target=self._drain_stderr, args=(proc,),
                         name="ble-helper-stderr", daemon=True).start()
        try:
            for line in proc.stdout:
                if line.strip():
                    self._handle_line(line)
        finally:
            self._end_helper(proc)
            for pipe in (proc.stdin, proc.stdout, proc.stderr):
                try:
                    pipe.close()
                except (OSError, ValueError):
                    pass
        if self._stop_requested:
            return
        detail = self._last_error or f"exit code {proc.returncode}"
        if not self._started:
            raise RuntimeError(f"Bluetooth setup never started: {detail}")
        raise RuntimeError(f"the Bluetooth helper stopped while setup was open: {detail}")

    def stop(self) -> None:
        self._stop_requested = True
        proc = self._proc
        if proc is None or proc.poll() is not None:
            return
        self._send_quietly({"cmd": "stop"})
        threading.Thread(target=self._end_helper, args=(proc,),
                         name="ble-helper-stop", daemon=True).start()

    # -- Internals --------------------------------------------------------------

    def _handle_line(self, line: str) -> None:
        try:
            event = json.loads(line)
        except ValueError:
            log.warning("Bluetooth helper sent a line that is not JSON (%d chars); ignored",
                        len(line))
            return
        if not isinstance(event, dict):
            log.warning("Bluetooth helper sent a non-object event; ignored")
            return
        kind = event.get("event")
        message = str(event.get("message") or "")[:500]
        if kind == "started":
            self._started = True
            log.info("Bluetooth setup is on the air; Windows controls the name it "
                     "shows, which may be this PC's friendly name rather than %s",
                     self._local_name)
        elif kind == "write":
            self._handle_write(event)
        elif kind == "disconnect":
            with self._lock:
                self._mtu = _ASSUMED_MTU
            self._on_disconnect()
        elif kind == "error":
            self._last_error = message or "the Bluetooth helper reported an error"
            log.error("Bluetooth helper: %s", self._last_error)
            if not self._started:
                # Nothing is on the air; end it now so run() says so at once
                # instead of setup sitting open until its timeout.
                self._send_quietly({"cmd": "stop"})
                proc = self._proc
                if proc is not None:
                    threading.Thread(target=self._end_helper, args=(proc,), daemon=True).start()
        elif kind in ("log", "status"):
            if message:
                log.info("Bluetooth helper: %s", message)
        else:
            log.warning("Bluetooth helper sent an unknown event %r; ignored", kind)

    def _handle_write(self, event: dict) -> None:
        mtu = event.get("mtu")
        if isinstance(mtu, int) and not isinstance(mtu, bool) and mtu > 3:
            with self._lock:
                if mtu != self._mtu:
                    self._mtu = mtu
                    log.info("ATT MTU %d", self._mtu)
        try:
            value = base64.b64decode(event.get("data_b64") or "", validate=True)
        except (binascii.Error, ValueError):
            log.warning("Bluetooth helper sent a write that is not base64; ignored")
            return
        self._on_write(value)

    def _send(self, command: dict) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None or proc.poll() is not None:
            raise RuntimeError("the Bluetooth helper is not running")
        with self._stdin_lock:
            try:
                proc.stdin.write(json.dumps(command, separators=(",", ":")) + "\n")
                proc.stdin.flush()
            except (OSError, ValueError) as exc:
                raise RuntimeError(f"could not reach the Bluetooth helper: {exc}") from exc

    def _send_quietly(self, command: dict) -> None:
        try:
            self._send(command)
        except RuntimeError as exc:
            log.warning("%s", exc)

    def _drain_stderr(self, proc: subprocess.Popen) -> None:
        for line in proc.stderr:
            line = line.strip()
            if line:
                self._last_error = line[:500]
                log.warning("Bluetooth helper: %s", line[:500])

    def _end_helper(self, proc: subprocess.Popen) -> None:
        """The helper, gone: asked, then ended. Safe to call twice."""
        try:
            proc.wait(timeout=_STOP_GRACE_S)
            return
        except subprocess.TimeoutExpired:
            pass
        try:
            proc.terminate()
            proc.wait(timeout=_STOP_GRACE_S)
        except (OSError, subprocess.TimeoutExpired):
            try:
                proc.kill()
            except OSError:
                pass
