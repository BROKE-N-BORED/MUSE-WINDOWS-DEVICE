# SPEC — Muse Gadget for Windows: protocol map of the Linux SDK

How the Linux Muse Gadget SDK works, mapped from its source, and how this
Windows port mirrors it. Sources are upstream files in
`facebookincubator/muse-gadget-sdk` (Apache 2.0), read as plain text via
GitHub on 2026-12-09. Line citations are to the fetched copies.

> Provenance note: the local `sdk/` clone in this workspace was incomplete
> (an empty `.git`, no commits) and its content failed an execution-risk
> check in the build session, so **no upstream code was run, checked out, or
> copied from that clone**. Everything below was read through GitHub web
> pages (README, AGENTS.md, and raw source files). This port is an original
> reimplementation following that map; it shares constants and wire formats
> (which are the protocol), not upstream code files.

## 1. Overview

A Python package (`musegadget`) makes a Linux computer into a Muse Gadget:
it pairs with the Muse phone app over BLE, then holds an encrypted Noise
session to the user's Muse VM and runs the commands Muse sends it. It is
the Linux counterpart of the ESP32 firmware and speaks the same pairing and
control protocols, so the same app pairs either. — `linux/AGENTS.md` module
table (pair.py, pairing.py, ble_*, identity.py, muse_api.py, link_client.py,
service.py, executor.py, fileops.py, config.py, noise/).

## 2. BLE pairing — Community pairing v5 (`pairing.py`)

- Community mode only: `pairing_auth: "none"` (no manufacturer proof),
  epoch 0, policy `confirm_app` — the app's own confirmation stands in for a
  physical button. BLE only advertises while pairing runs (600 s window,
  `pair.py: SETUP_WINDOW_S = 600`).
- Suite `p256-hkdf-sha256-aes-gcm-v1`, model `hatch_link`, version 5.
- Handshake:
  1. Phone (plaintext, chunked — §3) sends `pairing_client_hello`
     `{version:5, pairing_auth:"none", pairing_policy:"confirm_app",
     mobile_pub, mobile_nonce}` — `mobile_pub` is a 65-byte uncompressed
     P-256 point (0x04…), nonce 16 bytes (pairing.py `handle_hello`).
  2. Device generates an ephemeral P-256 key + 16-byte nonce, builds the
     canonical transcript (below), ECDH, derives keys, replies
     `pairing_ready` with `device_pub`, `device_nonce`, `transcript_hash`,
     `session_id`, plus device_id/node_id/mac/model/firmware_version.
  3. Phone sends encrypted records (`pairing_encrypted`, §2.1); the first
     must decrypt to exactly `{"action":"pairing_client_finished"}` and be
     counter 0 → session becomes READY (`handle_client_finished` requires
     rx_counter == 1 after it). Device replies encrypted status
     `pairing_confirmed` — which, if the device holds an SDK token, carries
     `sdk_token` inside the encrypted record (`encrypt_status`).
  4. Encrypted `wifi_scan` → device replies `wifi_scan_result` with a single
     entry for its current connection (§4). Encrypted `provision_v2` (§4)
     completes setup.
- Transcript (SHA-256 of it = `transcript_hash`), newline-joined fields:
  `hatch-link-pairing-v5`, `version=5`, `initiator_role=mobile`,
  `responder_role=link`, `device_id=`, `node_id=`, `mac=`, `model=hatch_link`,
  `firmware_version=`, `selected_cipher_suite=p256-hkdf-sha256-aes-gcm-v1`,
  `pairing_auth=none`, `pairing_auth_epoch=0`, `pairing_policy=confirm_app`,
  `confirm_timeout_seconds=0`, `mobile_pub=`, `device_pub=`,
  `mobile_nonce=`, `device_nonce=` (all values base64url, unpadded).
- Key schedule: `salt = SHA256(mobile_nonce ‖ device_nonce ‖ transcript_hash)`;
  `session_secret = HKDF-SHA256(ecdh_secret, salt, info="hatch-link ble setup v1", 32)`;
  `mobile_tx = HKDF-Expand(session_secret, "mobile->device", 32)`;
  `mobile_rx = HKDF-Expand(session_secret, "device->mobile", 32)`;
  `session_id = SHA256("hatch-link session id v1" ‖ transcript_hash ‖ ecdh_secret)[:16]`.
  Device decrypts with mobile_tx, encrypts with mobile_rx.
- Records: AES-256-GCM, nonce = `direction_byte ‖ 0,0,0 ‖ counter_u64_be`
  (direction 0 = to-device, 1 = from-device), AAD =
  `"hatch-link ble setup v1|<session_id_b64>|m2d|d2m|<counter>"`, counter as
  a decimal string in the envelope `{type:"pairing_encrypted", session_id,
  counter, ciphertext, tag}` (ciphertext/tag split, base64url). Any failure
  (wrong session, skipped/replayed counter, bad tag, expiry) clears the
  session. Timeouts: client-finished 60 s, confirmed 120 s, provisioning 120 s.
- Test vectors: `linux/tests/vectors/link_pairing_v5.json` (public synthetic
  data). This port's tests use the `community_app_v5` vector and reproduce
  its transcript hash, both keys, session id, and the client-finished record
  byte-for-byte (see BUILD-LOG.md).
- Security truth (upstream README + pairing.py docstring): community pairing
  protects setup secrets from passive observers; it does **not** authenticate
  the ECDH peer and cannot stop an active man-in-the-middle. Pair on a
  trusted network.

## 3. BLE transport (`ble_server.py`, `ble_framing.py`)

- GATT service `7fdd3d1c-38ea-46cf-8b46-314ecf5f240c`; RX (phone writes:
  write + write-without-response) `4d593029-28a2-4a6e-a1f0-3c2d5e8f9b01`;
  TX (device notifies, read+notify) `d75dc4ca-7b2b-4e9c-8f0a-1d2e3f4a5b6c`.
- Advertisement: type peripheral, LocalName = BLE name, ServiceUUIDs =
  [service UUID], ManufacturerData company `0xFFFF` → one byte `0x00`
  (the "not paired" flag; informational, unauthenticated).
- Framing: packet `0xFE, index, total, fragment…`; a packet not starting
  with 0xFE is a whole message. Max packet 160 B, max 255 chunks, max
  message 8192 B; notifications paced 50 ms apart (`CHUNK_STAGGER_S`).
  Reassembly is strict in-order; index 0 or a changed total restarts.
- Android note: the app writes `negotiatedMtu − 3` with no cap and rejects
  writes > 512 B; on Linux the installer pins BlueZ `ExchangeMTU = 256`.
  Windows has no equivalent pin (see §6).

## 4. Setup commands (`ble_setup.py`, `pair.py`, `network.py`)

- Dispatch is one-at-a-time, in order. Plaintext allowed: `pairing_client_hello`,
  `pairing_encrypted`, and `get_device_info` at any time (apps re-read it when
  restarting a handshake). After a hello, other plaintext is ignored.
  Sensitive actions (`provision`, `provision_v2`, `wifi_scan`, `ota`,
  `device.ota`, `unpair`, `set_wifi`, `set_auth`) in plaintext →
  `error_encryption_required`; encrypted but unconfirmed →
  `error_pairing_confirm_required`; unknown → `error_unknown_action`.
- `get_device_info` → `{type:"device_info", node_id, version, device_id, mac,
  model:"hatch_link", pairing_protocol:5, pairing_auth:"none",
  pairing_auth_epoch:0, pairing_policy:"confirm_app", build_sha:"",
  network_ready}`. `model` **must** be `hatch_link` (AGENTS.md).
- `wifi_scan` (encrypted, confirmed) → `{type:"wifi_scan_result",
  networks:[{ssid:<current SSID or "Use current connection">, rssi:-40,
  secure:false}]}` — offered only when online; the device ignores the Wi-Fi
  fields that come back and never stores them.
- `provision_v2` (encrypted, confirmed) requires string `ssid` + `password`,
  non-empty `access_token` + `refresh_token`, `token_type == "device"`, else
  `error_missing_credentials`. Hosts are validated first (§5) →
  `error_invalid_host`. Statuses: `wifi_connecting` → (offline:
  `wifi_failed`, stay in provisioning) → `wifi_connected` → provision →
  `auth_ok` / a `ProvisionFailed` status (`auth_failed`, `error_storage`).
- Provision (`pair.py _verify_and_save`): the device **verifies** the device
  tokens by calling `fetch_vms` (§5) and only then saves `pairing.json`:
  `{access_token, refresh_token, token_type:"device", username, api_url,
  api_url_v2, noise_host, access_token_saved_at, sdk_token_hint,
  preferred_vm_id?, node_id}` — saved under the pairing lock, atomically.

## 5. Muse API + server hosts (`muse_api.py`, `server_hosts.py`)

- Allowed hosts, exactly: API `https://api.muse.ai` (api_url_v2 / default)
  and `https://hatch-api.meta.ai` (legacy api_url, ignored by this client);
  Noise host `hatch.metaaivm.com`. Anything else in provision_v2 →
  `error_invalid_host` before anything is saved; a disallowed saved value
  falls back to the default. `MUSEGADGET_CUSTOM_SERVER_HOSTS=1` lifts the
  check (development only).
- `GET {api_root}/fetch_vms`, headers `Authorization: Bearer <device
  access_token>`, `X-API-Version: 1.0.0`; response `vm_list[]` with
  `vm_ws_url|vm_url`, `vm_token`, `vm_name`, `vm_id`, `default`. 401 = token
  rejected (retry won't fix it).
- `POST {api_root}/device_token/refresh`, body `{device_id, sdk_token?}`,
  header `Authorization: Bearer hatch_refresh:<refresh token without any
  existing prefix>`; returns a fresh `{access_token, refresh_token}` pair
  (possibly under `payload`). 401 = pairing is gone, pair again. The access
  token is never presented to refresh (ESP32 rule, kept).
- Token-carrying requests follow ≤ 5 redirects, same origin only
  (scheme/host/port); POST only on 307/308.
- VM selection (service.select_vm, rules 3–4 for this client): the VM its
  device key is bound to / `device.set_vm` don't exist here; then
  `preferred_vm_id` while fetch_vms lists it; then the account's default VM,
  else the first listed.

## 6. Identity, SDK token, state (`identity.py`, `config.py`)

- Identity: a random locally administered MAC-shaped value (first octet
  `& 0xFC | 0x02`), generated once, kept across unpairing, **not** read from
  hardware. `suffix` = last 6 hex digits of the MAC.
  `device_id = "hatch-link:" + mac`; `ble_name = "MuseGadget" + suffix.upper()`
  (no separator — apps compare the text after the prefix with the node id's
  last six digits); node id offered by a new pairing is `homelink-<suffix>`
  by default, or `gadget-<suffix>` with `MUSEGADGET_GADGET_NODE_ID=1`. The
  node id a pairing was made with is stored in pairing.json and is the id in
  use until re-pairing; never rename a stored id.
- SDK token: from gadgets.muse.ai (Account > SDK tokens); format
  `mgst_` + 43 base64url chars (48 total). Stored in the state dir, readable
  only by root on Linux; only its hint (first 12 chars) goes into
  pairing.json, and only a fingerprint (`"<n> chars, sha256 <8 hex>"`) may be
  printed. Muse records a device's SDK token only when it pairs.
- State dir `/var/lib/musegadget` (mode 0700): `identity.json` (survives
  unpair), `pairing.json` (device tokens), `sdk_token`, `error_report.json`.
  JSON saves are atomic (tmp + rename, 0600). Pairing / rotation / unpairing
  hold an owner lock. Local socket `/run/musegadget/musegadget.sock`.

## 7. Post-pairing link (`link_client.py` via AGENTS.md; `noise/` summarised only)

- Connect `wss://<noise_host>/v1/noise?vm_id=<vm_id>` with the per-VM bearer
  from fetch_vms in an `Authorization` header. 401/403 on the upgrade =
  fetch fresh VM credentials, don't retry the same bearer.
- Noise XX handshake (module `noise/`: handshake, framing, service
  envelopes), then: open `POST /api/gadget/control` on the VM's Gadget API
  service (`SERVICE_GADGET`, 6) and leave the body open; every other request
  goes to the daemon service (`SERVICE_DAEMON`). Both directions carry JSON
  messages, each prefixed with a **little-endian u32 length**. Device sends
  `link.register`, then a `link.result` for each `link.invoke`.
  `link.unpaired` = the Muse removed the device.
  (Older AGENTS.md revisions called the control path `/link-control`; the
  current one says `/api/gadget/control` — GAP-2.)
- `link.register` params (from AGENTS.md + register construction):
  `{node_id, display_name, platform:"linux", version, device_family:"gadget",
  model_id, metadata:{model_name}, is_wakeup_supported, commands_v2:{…}}`
  as a `{type:"req", id, method:"link.register", params}` envelope.
  Every SDK device registers `device_family:"gadget"`; other families are
  reserved for Muse's own devices. Default Linux `model_id` =
  `muse-gadget-linux`, `model_name` = `Linux gadget`.
- VM accepts at most 256 KiB per control message; command output is cut at
  96 KiB per stream. At most 4 commands run at once; disconnect does not stop
  a started command; queued commands from a dead session are cancelled and
  results are not resent after reconnect.
- Service loop (`service.py`): fetch VMs → connect → on failure reconnect
  with backoff; rotate the device token via §5 refresh; a healthy start logs
  `commands run as <user>`, `Noise session established`, `sent link.register`,
  `registered with the Muse`.
- Device→Muse messages: separate `POST /chat/stream` on the same session,
  `{message, output_modality:"text", device_id:<node_id>, session_id?}`;
  reply is only an ack (`message_id`).

## 8. Commands Muse can invoke (`executor.py`, `fileops.py`)

Result envelope everywhere: `{"ok": true, "payload": {...}}` or
`{"ok": false, "error": "..."}`.

| Command | Params | Behaviour |
|---|---|---|
| `system.run` | required `command`; optional `cwd`, `timeout_ms` (default 120 s, max 600 s) | Runs via `/bin/bash -c` on Linux; returns `{stdout, stderr, exit_code, timed_out, truncated, duration_ms}`; each stream clipped to 96 KiB |
| `file.read` | required `path` (absolute); optional `offset` (0), `limit` (≤ 65536) | Returns `{path, size, offset, next_offset, eof, data_b64}` |
| `file.write` | required `path`, `data_b64`; optional `offset`, `final`, `sha256`, `create_parents`, `overwrite` (true) | Chunks ≤ 64 KiB land in `.<name>.musegadget-partial`; on `final`, SHA-256 checked, then published atomically (replace, or link-without-overwrite) |
| `device.health` | — | Uptime, load, memory, disk, temperature, version (fields vary by platform) |
| `device.guide` | — | The session answers it itself from the device's guide Markdown (≤ 4096 B) when set |

Commands run as the chosen account, never as the service account that owns
the credentials; drop-in commands from `/etc/musegadget/commands.d/*.json`
are also supported upstream (not in this port's v0.1).

## 9. Windows design — same wire, different platform

| Linux piece | Windows port (this repo) |
|---|---|
| BlueZ GATT peripheral (D-Bus/GLib) | C#/.NET helper (`src/BleHelper`) using WinRT `Windows.Devices.Bluetooth.GenericAttributeProfile`: `GattServiceProvider`, RX write characteristic, TX notify characteristic, `BluetoothLEAdvertisementPublisher`-equivalent via `GattServiceProvider.Advertisement` (LocalName, ServiceUuids, ManufacturerData 0xFFFF→[0]). Python core talks to it over stdin/stdout JSON lines (base64 packets). |
| Why not Python BLE? | `bleak` is central-only — it cannot advertise or serve GATT. Python WinRT projections (`winrt`/`winsdk`) can reach these APIs, but their async/delegate handling for `GattServiceProvider` is fragile; a 200-line documented-API .NET helper is the stack that actually advertises. The protocol core stays Python, identical to upstream's shape. |
| `/var/lib/musegadget` (0700, root-only) | `%ProgramData%\MuseGadgetWin`, ACL restricted by the installer to Administrators + SYSTEM (`icacls /inheritance:r`); same files inside. Override: `MUSEGADGETWIN_STATE_DIR`. |
| systemd service | v0.1: the GUI app holds the pairing window. A Windows Service / Task Scheduler entry is v0.2 work (GAP-5). |
| `bash -c` in system.run | PowerShell `-NoProfile -NonInteractive -Command` — and the registered `system.run` description says PowerShell, so Muse knows (GAP-4). |
| BlueZ `ExchangeMTU=256` pin | No Windows equivalent: WinRT negotiates ATT MTU (up to 517) itself. Chunking at ≤160 B packets works at any MTU ≥ 23; the app-side >512 B write rejection is a phone/BlueZ issue, not a peripheral one — still, real-app behaviour is unverified (GAP-6). |
| TLS trust-store check (`tls.py`, distrusted eMudhra roots, exit 78) | Not ported in v0.1; Windows uses the OS trust store via urllib/.NET defaults (GAP-7). |

Windows BLE peripheral limits that matter here (documented WinRT behaviour):
the radio must report `BluetoothAdapter.IsPeripheralRoleSupported` (the
helper checks and reports it — some older BT 4.0 adapters, possibly including
this Acer's, do **not** support the peripheral role); only one GATT service
provider advertisement of this kind should run at a time; WinRT GATT server
has **no API to force-disconnect a central**, so the upstream
"disconnect 0.3 s after a bad record" step is reported by the helper as
`disconnect_unsupported` and the session simply resets locally.

## 10. GAPs — not determined, not invented

- **GAP-1 (blocker for the always-on link):** the exact Noise protocol name/
  prologue, static-key derivation from device identity, and service-envelope
  framing inside the Noise transport live in upstream `linux/src/musegadget/noise/`,
  which was only summarised (AGENTS.md module table), not read line-by-line in
  this session. `noise_client.py` is therefore an interface + explicit
  `NotImplementedError`, and the GUI says so. Pairing (§2–§5) does **not**
  depend on it: pairing completes over BLE and saves pairing.json. Porting
  `noise/` faithfully is the v0.2 task.
- **GAP-2:** control path name: current AGENTS.md says
  `POST /api/gadget/control` on SERVICE_GADGET (6); an older revision said
  `/link-control`. Port uses the current one; confirm when GAP-1 is ported.
- **GAP-3:** `link.register` `platform` — the Linux client is documented to
  register `platform:"linux"`. Whether the server accepts `"windows"` is
  unknown; the port's register builder defaults to `"linux"` and makes it a
  parameter, to be settled by the first real registration attempt.
- **GAP-4:** `system.run` shell semantics differ (PowerShell vs bash). The
  command spec Muse sees says PowerShell. Commands Muse sends that assume
  bash will fail on Windows — inherent to any Windows port.
- **GAP-5:** no Windows service / auto-start yet; v0.1 pairing runs from the
  GUI. Nothing connects at boot.
- **GAP-6:** BLE pairing with the real Muse app is **unverified** — it can
  only be tested on Fauve's Acer with her phone and her Muse account
  (peripheral-role support of that adapter included).
- **GAP-7:** upstream's distrusted-root-CA refusal is not ported.
- **GAP-8:** `device.health` temperature/load fields are Linux-shaped
  upstream; the Windows port returns uptime/memory/disk/version and nulls
  for the rest rather than inventing values.
- No evidence was found of any server-side attestation that would reject a
  non-Linux client at pairing time: community pairing is `pairing_auth:"none"`
  by design, and the SDK token check at provision time is a plain
  `fetch_vms` call. The pairing path is therefore buildable in full; the
  unproven surface is GAP-1/GAP-3/GAP-6, all post- or at-pairing behaviours
  that need the real app/VM to settle.
