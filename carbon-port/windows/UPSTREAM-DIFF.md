# Upstream diff — Python engine vs the XP installed tree (2026-12-13)

Source of truth is now Joshua's XP installed `musegadget` archive
(`../xp-installed/musegadget/`, 49 files, coherent working version,
`__version__ = "0.1.0"`), **not** the newer partial GitHub tree. The engine
was rebuilt wholesale from XP; the earlier newer-tree modules are gone —
there is no `server_hosts.py` and no `error_report.py` in XP, XP `config.py`
has no owner lock, identity defaults to `homelink-xxxxxx` (gadget ids only
with `MUSEGADGET_GADGET_NODE_ID=1`), and `link_client`/`muse_api`/`service`
are XP's, unmixed. No GitHub or web request was made. `windows/shell` and
`windows/packaging` were read only.

`diff -r ../xp-installed/musegadget engine/src/musegadget` is the full story:
50 files vs 49 (one addition, `_platform.py`), 16 files differ, **33 files
byte-identical**, including all protocol logic: `pairing pair ble_setup
ble_framing identity link_client muse_api muse_turn streaming`, all six
`noise/*`, `voice_call voice_gate voice_audio voice_video video_call
wakeword_check wakeword_input`, `rtc/{__init__,join,media,rtp,srtp,stun}`,
`__init__ __main__`, and `data/{guide.md,requirements.lock,musegadget.service}`
(the systemd unit sits in the tree; packaging excludes it from the payload).
Apache headers kept everywhere; `engine/LICENSE` unchanged. `pyproject.toml`
/ `README.md` are still the Linux ones from the earlier fetch (XP archive had
neither) — neither is Windows user documentation.

Carried carbon-copy on purpose, decision needed with evidence:
`link_client.py` registers `platform: "linux"`, model `muse-gadget-linux` /
`Linux gadget`. Whether Muse's server accepts `"windows"` is unproven;
changing it blind could break registration. `system.run`'s description and
`device.guide` do say Windows/PowerShell (below), so Muse is not misled about
commands. XP `data/requirements.lock` pins websockets 17.1 for Python ≥3.11;
check the cached wheel against it at packaging time. Runtime deps of the core
are only `cryptography` + `websockets` (lazy in `link_client`).

## New file: `_platform.py`

Per-user paths, `is_root()`, asyncio signal-handler tolerance, the local
transport, PowerShell argv/env, process-tree kill, threaded pipe draining,
Windows health. No Muse protocol. Bundled Windows CPython has no
`socket.AF_UNIX`, so the local socket stand-in is loopback TCP on an ephemeral
port, gated by a random per-run token in the endpoint file at the socket path
(client sends token as line 1, then XP's JSON line unchanged; token never
logged). The earlier owner-lock helpers were removed — XP has no lock to port.

## Changed files (16; +/- line counts vs XP)

1. **`ble_server.py` — wholesale (416).** BlueZ/D-Bus do not exist on Windows.
   XP's file was byte-identical to the one this adapter was written against,
   so the interface is exact: UUIDs, `BleServer(local_name, on_write,
   on_disconnect)`, `mtu()`, `send_packets()` pacing, `disconnect(delay)`,
   `run()`, `stop()`. Spawns `$MUSEGADGET_BLE_HELPER --ble-helper <name>`;
   JSON lines as in `shell/BleHelper.cs` (`log/started/write{data_b64,mtu?}/
   disconnect/error/status` in, `notify/disconnect/stop` out). Packet bytes
   never logged; no claim of advertising as `MuseGadgetXXXXXX`; the 0xFFFF
   flag is not on the air (`../WINRT-BLE-NOTES.md`). Helper failure raises
   `RuntimeError` with the helper's message, which `cli.cmd_pair` now prints
   cleanly (XP `pair()` calls `on_open` before `server.run()`, so "setup open"
   prints before the helper confirms `started` — XP order, kept; the helper's
   own log lines say when it is really advertising).
2. **`config.py` (9).** Windows defaults under
   `%LOCALAPPDATA%\MuseGadgetWin\{state,run\musegadget.sock,commands.d}`;
   env overrides unchanged. That is all — XP config is otherwise portable.
   Token stays the signed-in user's (Fauve's), never logged.
3. **`tls.py` (30) — was a hard blocker.** XP checks OpenSSL's CA file/dir and
   fails closed; Windows has neither, so every HTTPS/WSS connection would have
   been refused. On Windows (no CA file/dir/env override) the ROOT and CA
   certificate stores that `ssl.create_default_context()` loads are enumerated
   (`ssl.enum_certificates`) and checked against the same compromised/retired
   root hashes, fail-closed on error or empty store. Fix wording says Windows
   Update. Unverified on a real Windows store.
4. **`doctor.py` (51).** XP refused non-Linux outright. Windows: pairing /
   SDK token / network / Root CAs checks unchanged in substance; Service =
   local endpoint file presence (hint, not proof — a killed engine can leave
   one); Bluetooth = helper configured or not, WARN either way, because only
   the WinRT helper can see the adapter and starting it would advertise
   (doctor is read-only). Hints no longer say sudo/install.sh on Windows.
5. **`network.py` (22).** Online/proxy logic was already portable. SSID via
   `netsh wlan show interfaces` on Windows, best-effort (localized labels may
   not match; falls back to "Use current connection", same as a Linux host
   with no nmcli/wpa_cli).
6. **`reaper.py` (7).** No zombies/PID-1 reaping on Windows: `drain_children`
   returns 0, reaper never starts, `ReapingPopen.poll` is plain `Popen`
   (the stash/`_try_wait` are POSIX internals).
7. **`executor.py` (62).** XP differed from the file this was written against
   by one comment (restored to XP's). `pwd` POSIX-only; Windows account is the
   signed-in user, `lookup()` accepts only that user. **Plainly: upstream's
   root-service/unprivileged-account separation does not exist here; commands
   run as the same user as the service and can read the state directory.**
   `system.run` → inbox PowerShell (`-NoLogo -NoProfile -NonInteractive
   -Command`, UTF-8 prefix, no `-ExecutionPolicy Bypass`), scrubbed-but-usable
   env (SDK token does not pass), no-window process group, threaded draining,
   `taskkill /T /F`, `device.health` from Windows facts only. Unverified on
   Windows: PowerShell exit codes/encoding; drop-in `exec` must be a real
   `.exe` (`.bat`/`.cmd` won't start without a shell, none added).
8. **`commands.py` (44) / `fileops.py` (13).** XP byte-identical to the files
   these were written against. Windows commands loader: no dir-fd/`O_NOFOLLOW`/
   root trust check (same user owns `commands.d`), symlinks still refused.
   Fileops: `O_NOFOLLOW` stand-in, `fchmod` POSIX-only, no-overwrite via XP's
   own O_EXCL reservation.
9. **`cli.py` (45).** `is_root()`; `send-user-msg` via `connect_local()` on
   Windows; signal tolerance; helper failure printed without traceback; setup
   wording honest (Windows friendly name, no `bash install.sh`); `O_BINARY`
   for video-out; permission error doesn't say sudo on Windows.
10. **`service.py` (14).** `serve_local()` Windows branch (loopback endpoint),
    `is_root()`, signal tolerance. Reconnect/token rotation/local requests XP's.
11. **`device_guide.py` (21).** XP's `data/guide.md` tells Muse "Linux, bash,
    sudo, apt" — serving it from Windows would mislead every command. Windows
    gets a same-facts PowerShell guide; `guide.md` itself stays carbon-copy.
12. **`terminal_chat.py` (11) / `terminal_chat_ui.py` (5).** `curses` optional
    at import (Windows CPython has none); `chat` is an honest stub on Windows
    ("not available… use send-user-msg", exit 1) — curses + Unix socket +
    stdin pipe transport are Linux-shaped throughout.
13. **`wakeword.py` (2) / `rtc/opus.py` (6).** `O_NONBLOCK` stand-in; opus also
    tries `opus.dll`/`libopus-0.dll` and its unavailable error no longer says
    `apt install`. Both were already lazy, call-time failures.

## Platform review, the rest

Portable as-is: `pair pairing ble_setup ble_framing identity streaming
muse_turn link_client muse_api` (`/proc/device-tree/model` read already
`OSError`-guarded), `noise/*`, `rtc/{join,media,rtp,srtp,stun}`,
`voice_gate voice_call wakeword_input`. Call-time unavailable on this build,
never import-time: live voice (`voice_audio` lazy `sounddevice`, not bundled),
wake word (no `libmuse_wakeword.so`; `WakeWordUnavailableError`),
`wakeword_check` (PortAudio check raises `CompatibilityError`), video/voice
calls needing libopus (`OpusUnavailable` before any request), `voice_video`
player subprocess (needs a real player exe), terminal chat (stub above).
`cli.main` imports `voice_call` for argument types — portable, verified.

## CLI / environment contract for the shell

```text
pythonw.exe -I -m musegadget pair [--force] [--timeout SECONDS]
pythonw.exe -I -m musegadget run
pythonw.exe -I -m musegadget info | doctor | unpair
pythonw.exe -I -m musegadget send-user-msg [--wait S] [--session-id ID] [--image F] MESSAGE...
```

Env: `MUSEGADGET_BLE_HELPER` (required for `pair`; the exe spawned as
`<helper> --ble-helper <local_name>`), `MUSEGADGET_STATE_DIR`,
`MUSEGADGET_COMMANDS_DIR`, `MUSEGADGET_SOCKET` (optional; default
`%LOCALAPPDATA%\MuseGadgetWin\run\musegadget.sock`, an endpoint file, not a
socket — `run` and `send-user-msg` must agree on it), `PYTHONUTF8=1`
recommended. SDK token: file `sdk_token` in the state dir (or
`MUSEGADGET_SDK_TOKEN`); it must be the computer owner's (Fauve's) token,
entered on the laptop, never Joshua's, never logged. No `--run-as` on Windows
(ignored unless root, which Windows never is). Exit codes: `pair` 0 paired /
1 already-paired, invalid token, window closed, or helper failure; `doctor`
1 on any FAIL; 78 = trust store needs fixing. Stdout/stderr are the log;
`pair` blocks up to `--timeout` (default 600 s), `run` blocks until killed
(no Windows signal handlers — stopping the process is the shutdown path).
The current shell already sets state/commands/helper/PYTHONUTF8 and matches.

## Tests

32 tests pass on this VM (`~/workspace/forge-v2-testenv/bin/python -m unittest
discover -s windows/tests`; compileall clean): fake-helper BLE round trip and
failures, Windows paths/env/PowerShell argv/child draining/token-gated
loopback/commands/fileops, framing, identity, Noise XX, plus new
`test_xp_core.py` — every module imports (44+, `__main__` excluded), a full
phone-side v5 pairing handshake (hello → transcript hash → ECDH keys →
client-finished → records both ways → replay rejected), CLI
info/unpair/doctor/pair-without-helper/send-user-msg-without-service, chat
stub, TLS Windows-store fail-closed, doctor/guide/reaper Windows branches.
No network in tests (doctor TCP mocked).

Not verified, not claimed: anything on Windows (WinRT helper, certificate
store enumeration, PowerShell, taskkill, netsh, ACLs, pythonw children),
upstream's own suite (not in the XP archive), real pairing/registration, that
the Muse app lists a Windows advertisement, or that the server accepts the
carbon-copy `platform: "linux"` from this build. The Acer test decides.
