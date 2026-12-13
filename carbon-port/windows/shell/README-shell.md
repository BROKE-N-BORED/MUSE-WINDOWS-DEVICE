# Muse Gadget for Windows — C# shell + BLE helper

One exe, Windows platform layer only. **All gadget logic is the carbon-copy
Python engine** (`musegadget`); this C# is the double-click GUI plus the
WinRT Bluetooth helper the engine spawns. Hard $0, no admin, per-user install.

Files: `MuseGadgetWin.csproj`, `Program.cs` (mode dispatch),
`MainForm.cs` (GUI), `BleHelper.cs` (`--ble-helper`).

## Modes

### Normal GUI (double-click), plus `--autostart`

- Extracts embedded `payload.zip` (if this build has one) to
  `%LocalAppData%\Programs\MuseGadgetWin\app-<version>`, via a staging folder,
  with `.extract-complete` written **last** so a half-finished extract
  self-heals. The marker holds the payload SHA-256, so a same-version
  rebuild re-extracts instead of running the old engine. Payload must
  contain `python\pythonw.exe` and `LICENSE`.
- **If the payload is absent (dev build), the GUI says plainly that the engine
  payload is missing and leaves Pair/Start disabled.** Nothing is faked.
- State: `%LocalAppData%\MuseGadgetWin\state`; commands:
  `%LocalAppData%\MuseGadgetWin\commands.d`.
- SDK token: password-masked paste box → `state\sdk_token`. The token is never
  logged, echoed, or left on screen. Warning (short on screen, full behind a
  button): pairs only to the token owner's Muse account — use the computer
  owner's (Fauve's) own token; pairing gives that Muse the same access as the
  signed-in Windows account, administrator included; pair at home.
- **Pair** launches `python\pythonw.exe -I -u -X utf8 -m musegadget pair`
  (`-I` ignores `PYTHON*` env vars, so unbuffered/UTF-8 are flags, not env);
  on a clean exit (code 0, not user-stopped) it automatically starts
  `-m musegadget run`. A failed token save never starts the engine on an old
  token. Engine stdout+stderr go to the log pane AND
  `%LocalAppData%\MuseGadgetWin\logs\musegadget.log` (5 MB rotation), with
  `mgst_` token shapes redacted from every line.
- Engine environment: `MUSEGADGET_STATE_DIR`, `MUSEGADGET_COMMANDS_DIR`,
  `MUSEGADGET_SOCKET`, `MUSEGADGET_BLE_HELPER=<current exe path>`;
  inherited `MUSEGADGET_SDK_TOKEN` / `MUSEGADGET_RUN_AS` are removed, so the
  saved token file is the only token source.
- Auto-start checkbox: HKCU `Software\Microsoft\Windows\CurrentVersion\Run`,
  value `MuseGadgetWin` = `"<exe>" --autostart`. `--autostart` opens the GUI
  and starts `run` if payload + token are present.

### `--ble-helper <local_name>` (spawned by the Python engine)

WinRT `GattServiceProvider` **only** — no companion advertisement publisher
anywhere in this code (grep-verified). That publisher carrying LocalName /
service UUID is what threw "Invalid advertisement payload" in v0.2.3; Windows
reserves those sections. See `../../WINRT-BLE-NOTES.md`.

- Service `7fdd3d1c-38ea-46cf-8b46-314ecf5f240c`,
  RX `4d593029-28a2-4a6e-a1f0-3c2d5e8f9b01` (Write | WriteWithoutResponse, Plain),
  TX `d75dc4ca-7b2b-4e9c-8f0a-1d2e3f4a5b6c` (Read | Notify, Plain).
- Adapter report on every start: OS description/version/**build**, adapter id
  and address, low-energy / central / **peripheral** support, radio state.
  No peripheral role → clear error, exit 1.
- `AdvertisementStatusChanged` subscribed **before**
  `StartAdvertising({IsDiscoverable, IsConnectable})`, no ServiceData.
  `{"event":"started"}` only after `Started`, or
  `StartedWithoutAllAdvertisementData` with a warning log line. `Aborted`
  (+ error) and a 15-second start timeout are failures, never "on air".
- RX write handler: deferral, bytes forwarded, `Respond()` only for
  WriteWithResponse, offset/option/MTU logged, non-zero offset warned about
  (no invented reassembly). TX read handler returns the last notified value,
  honouring offset/length.
- MTU: `GattSession.MaxPduSize` reported on subscribe/write and on change;
  `MaxNotificationSize` reported per phone. A notify larger than
  `MaxNotificationSize` is **refused with an error event** (Windows would
  silently truncate it; the engine has no re-chunk path, so this firing is a
  hardware finding). Notify result status checked. `Aborted` after Started
  errors and exits the helper so setup fails at once.
- Disconnect detection: `SubscribedClientsChanged` (to zero) and
  `GattSession.SessionStatusChanged` (Closed), de-duplicated.
  `{"cmd":"disconnect"}` is an honest no-op — WinRT has no API to
  force-disconnect a phone — and deliberately does not clear the connected
  flag, so the real disconnect is still reported to the engine.

Honest limits, stated in the GUI and log: Windows controls the Bluetooth name
(the computer may appear under its Windows friendly name, not a MuseGadget
name — the helper never claims to advertise as `<local_name>`), there is no
manufacturer-data paired flag, pairing with the Muse app is **unverified until
tested on hardware**, and a peripheral-role-capable adapter is required.

#### JSON lines protocol (UTF-8, one object per line; stdout = protocol only)

```
stdout  {"event":"log","message":str}
        {"event":"started"}
        {"event":"write","data_b64":str,"mtu":int}   mtu omitted if unknown
        {"event":"disconnect"}
        {"event":"error","message":str}
        {"event":"status","message":str}
stdin   {"cmd":"notify","data_b64":str}
        {"cmd":"disconnect"}
        {"cmd":"stop"}
```

Malformed/unknown commands get a `status` line and are ignored; stdin closing
(engine died) stops advertising and exits 0. The SDK token never reaches this
process; payload contents are never logged (lengths only).

## TFM

`net8.0-windows10.0.19041.0` with `SupportedOSPlatformVersion` /
`TargetPlatformMinVersion` `10.0.18362.0`. Reason: offline, the only cached
Windows SDK ref pack is `microsoft.windows.sdk.net.ref 10.0.19041.56`, so a
18362 TFM cannot restore. The code calls no API newer than 18362 (newest:
`StartedWithoutAllAdvertisementData`). If a 18362 ref pack is ever cached,
switch the TFM outright. The Acer's current build is unconfirmed — the helper
logs the real build on every start.

## Build (offline, cached NuGet only)

```bash
export NUGET_PACKAGES=~/workspace/muse-gadget-windows/carbon-port/vendor-cache/nuget
export DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1
# offline guard: a nuget.config with <packageSources><clear/></packageSources>
~/workspace/dotnet/dotnet publish MuseGadgetWin.csproj -c Release -r win-x64 \
  --self-contained true -p:PublishSingleFile=true \
  -p:EnableCompressionInSingleFile=true -p:PublishTrimmed=false \
  -p:PayloadZip=<path-to-payload.zip> --configfile <offline-nuget.config> -o <out>
```

Payload: `-p:PayloadZip=<path>`, or a `payload.zip` beside the csproj.
**No trimming, ever** (v0.2.0 trimming killed built-in COM, which WinRT needs).
Version defaults to 0.3.0 in the csproj; packaging may override `-p:Version=…`
(the install folder is `app-<version>`, so bump it when the payload changes).

Verified 2026-12-13, fully offline (cleared package sources, vendor-cache
NuGet): Release build 0 warnings / 0 errors; single-file win-x64 publish test
without payload = 74,237,002 B PE32+ GUI x86-64 (test output deleted so a
payload-less exe can't be mistaken for a release); a dummy payload supplied via
`-p:PayloadZip=` was confirmed embedded in the managed dll. **Never run on
Windows** — GUI, extraction, pythonw launch, and all BLE behaviour are
first-run unknowns on Fauve's Acer.
