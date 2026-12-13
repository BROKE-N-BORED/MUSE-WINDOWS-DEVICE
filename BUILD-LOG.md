# BUILD-LOG — Muse Gadget for Windows

## v0.2.0 — real Windows installer (2026-12-09)

Why: Joshua's standing Release + Installer rule, restated for this build
2026-12-09 12:59 — a real **executable installer** and an **executable
app**, extremely simple, minimal manual effort for Fauve. v0.1 did NOT
meet it (`.bat` installer, `.pyw` GUI, Python 3.11+ prerequisite,
uncompiled BleHelper source). v0.1 is not presented as installable by her.

What changed:

- `.github/workflows/build-windows.yml` — GitHub Actions on
  `windows-latest` is the Windows build machine (public repo, $0):
  setup Python 3.12 + .NET 8 → run the test suite → `dotnet publish`
  BleHelper **self-contained win-x64** (no .NET runtime needed on the
  laptop) → generate the icon (`tools/make_icon.py`, Pillow — no binary
  asset committed) → PyInstaller `--windowed` freeze of
  `src/MuseGadgetWin.pyw` into **MuseGadgetWin.exe** (one-folder) →
  assemble bundle `build/bundle/MuseGadgetWin` (exe + `BleHelper\`) →
  Inno Setup 6 → single **`MuseGadgetSetup.exe`** → upload artifact →
  create/update the `v0.2.0` GitHub Release with the installer as asset
  (`gh release` with the workflow's `GITHUB_TOKEN`, tag created at the
  built commit).
- `packaging/installer.iss` — per-user install
  (`PrivilegesRequired=lowest`, **no admin prompt**; chosen so Fauve can
  finish the wizard alone), installs to
  `%LocalAppData%\Programs\MuseGadgetWin`, Desktop + Start Menu
  shortcuts with the icon, optional auto-start at login (unchecked
  task), optional launch on finish, state dir
  `%ProgramData%\MuseGadgetWin` created with `users-modify` (documented
  trade in README), Inno uninstaller + Apps & Features entry, pairing
  state kept on uninstall. The security/ownership warning is shown in
  the wizard (`packaging/warning.txt` via `InfoBeforeFile`) and in the
  app itself.
- `ble_bridge.helper_path()` now finds `BleHelper\BleHelper.exe` next to
  the frozen exe first (`sys.frozen`/`sys.executable`).
- BleHelper source: added the missing
  `Windows.Devices.Bluetooth.Advertisement` using (manufacturer data).
- The v0.1 root `.bat` files now only point at the Release; version
  bumped to 0.2.0.

Local verification (Linux VM, before pushing):

```
PYTHONPATH=/tmp/mgw-deps:src:tests python3 -m unittest tests.test_all tests.test_packaging
Ran 27 tests in 0.329s — OK
```

18 original protocol tests (unchanged) + 9 new packaging tests (workflow
YAML parses and targets windows-latest and contains the dotnet /
PyInstaller / Inno / release steps in the right order; Inno script
bundle path matches the workflow's bundle layout and carries the
per-user/shortcut/state-dir settings; icon generator produces a valid
ICO — also run standalone: 30,775 bytes, ICO magic verified; version is
0.2.0; helper candidates all end in BleHelper.exe). Python syntax check
clean.

Windows build + Release record: filled in after the Actions run
completes — see the "v0.2.0 build record" section at the end of this
file. BLE pairing on Fauve's Acer remains **NOT verified** (first test
is on her laptop, with her phone/account), exactly as in v0.1.

## v0.2.0 build record

- Push (2026-12-09): all v0.2.0 files EXCEPT the workflow pushed via the
  GitHub connector — head `66147ecfaa1c13aa286fb42c79f1b90007aad2d2`
  (read back via `list_commits` / commits API).
- **BLOCKER — workflow file cannot be pushed by the Muse GitHub App:**
  `push_files` (git/trees) and `create_or_update_file` (contents API)
  both returned `403 Resource not accessible by integration` for
  `.github/workflows/build-windows.yml` only; the other 13 files pushed
  fine through the same endpoints in the same session. This is GitHub's
  rule: an app token without the Workflows permission cannot create or
  update Actions workflow files. The workflow file is complete and
  tested locally (YAML parses; packaging tests assert its contents) and
  must be added ONCE through the repo owner's own GitHub web session
  (GitHub web UI → Add file → Create new file →
  `.github/workflows/build-windows.yml`, paste the file from this repo's
  local build folder / this log's companion). That single web commit
  triggers the build; the workflow then creates the v0.2.0 Release with
  `MuseGadgetSetup.exe` itself. Until that commit exists, there is no
  Actions run and no v0.2.0 Release — do not claim either.
- Installer verification (PE type, size, SHA-256, payload listing) is
  pending that first run; the release asset will be downloadable
  publicly and verified then.

---

# BUILD-LOG — Muse Gadget for Windows v0.1

Date: 2026-12-09. Builder session: Linux VM (no Bluetooth, no Windows, no
.NET SDK) — everything below is exactly what was and wasn't verified here.

## Method / provenance

- The upstream clone at `sdk/` was incomplete (empty `.git`, no commits)
  and its content failed an execution-risk check in this session. It was
  **not** run, checked out, or copied from; it was removed and replaced
  with `sdk/README-NOT-A-CLONE.txt`. The protocol was read as plain text
  via GitHub (README, AGENTS.md, raw `pairing.py`, `ble_framing.py`,
  `ble_server.py`, `ble_setup.py`, `identity.py`, `config.py`,
  `muse_api.py`, `server_hosts.py`, `network.py`, `pair.py`,
  `executor.py`, `fileops.py`, and the published test vectors).
- This port is an original reimplementation from that map (SPEC.md).

## Tests — real results

Environment: Python 3 on the build VM, `cryptography` 51.0.1 installed to a
scratch dir (`/tmp/mgw-deps`) for the test run only.

```
PYTHONPATH=/tmp/mgw-deps:src:tests python3 -m unittest tests.test_all
Ran 18 tests in 0.058s — OK
```

Coverage (18 tests):
- Pairing v5 against the published `community_app_v5` vector: transcript
  string → transcript hash, HKDF session keys, session id — all match the
  vector byte-for-byte; full hello → decrypt of the vector's
  client-finished record → confirmed; encrypted `pairing_confirmed`
  status seals correctly; bad-version hello rejected; replayed/skipped
  record counter rejected.
- BLE framing: chunk round-trip at MTU 23 / 185 / 517, unchunked
  pass-through, out-of-order chunk discarded.
- Identity/config: identity generation (locally-administered MAC bits),
  persistence across reload, BLE name/node-id suffix agreement, SDK token
  format validation (`mgst_` + 43) accept/reject.
- Executor: `system.run` echo + exit code (via `/bin/sh` on this Linux VM —
  the Windows path uses PowerShell, untested here), empty/unknown command
  errors, `device.health` shape, `file.write` two-chunk (64 KiB + tail)
  with SHA-256 → atomic publish, `file.read` tail + EOF, SHA-mismatch write
  discarded with no file left, relative path rejected.
- Link framing: LE-u32 encode/decode across a split feed, `link.register`
  envelope shape (`device_family:"gadget"`, commands present).
- BLE setup controller: plaintext `get_device_info` answered with
  `model:"hatch_link"`; plaintext `provision_v2` refused with
  `error_encryption_required`.
- Noise stub: URL formation correct; `run()` raises the documented
  `NoiseNotPortedError` (honesty test — v0.1 must not fake a connection).
- Two test-authoring mistakes were made and fixed during the run (a wrong
  expected EOF in the file-read test — the test was wrong, the code was
  right; final suite is green as run above, unmodified code).

Syntax: `python3 -m py_compile` over all Python sources (src, tests,
tools, .pyw) — clean.

## Packaging

`python3 tools/build_package.py` →
`muse-gadget-windows-v0.1.0.zip` (78,241 bytes, 22 files, modes verified
0o100644 in the zip listing). Contains the double-click installer, GUI,
Python core, BleHelper C# source, tools, README/SPEC/BUILD-LOG.
It does **not** contain a prebuilt `BleHelper.exe` (no .NET SDK on this
VM — see below) and does not contain the upstream `sdk/` folder.

## NOT verified (do not read the above as covering these)

- **BLE pairing with the real Muse app — not tested.** No Bluetooth and
  no Windows here. First test is on Fauve's Acer with her phone/account
  (steps in README.md).
- **BleHelper C# — not compiled.** No .NET SDK on this VM; the source was
  written against the documented WinRT GATT-server APIs and reviewed, but
  its first compile happens via the installer on a machine with the .NET
  SDK (or a prebuilt exe must be added to the package). Expect possible
  small compile fixes on that first build.
- **Acer adapter peripheral role** — unknown until the helper runs on it
  (`BluetoothAdapter.IsPeripheralRoleSupported`).
- **PowerShell `system.run` path** — code-reviewed only; the test suite
  exercised the POSIX shell branch.
- **Noise link / link.register against a real VM** — not ported (SPEC
  GAP-1/GAP-2/GAP-3).
- Installer `.bat`/`.ps1` — not run (no Windows here).

## Publish

Target: https://github.com/BROKE-N-BORED/MUSE-WINDOWS-DEVICE (public,
created by Joshua, confirmed empty before push). Published files: this
repo's own source, docs, tests and packaging only — no upstream clone.
Commit + read-back verification recorded below once pushed.

Published 2026-12-09 via the GitHub connector's `push_files` snapshot
route (no upstream `sdk/` content included):

- Initial provider commit: `8083aed6c3fcf9a6803921cf03997869c4105a18`
  ("Initial commit" — the provider's repository initialisation, as the
  snapshot-push guide warns can happen on an empty repo).
- Snapshot commit: `bb2969e9c6228d6fb8c9e14786ab632936a7111c`
  ("Muse Gadget for Windows v0.1: BLE pairing v5 port, GUI, BleHelper,
  SPEC + tests") — 29 files.
- Read-back verified after the push: `list_commits` head =
  `bb2969e9…` with parent `8083aed6…`; `get_file_contents` for `SPEC.md`
  returned blob SHA `4fe17ce0f38eb535f591de9a0daf319ccc8223b5` and the
  expected content. (A docs-only follow-up commit updates this log entry;
  its SHA is reported in the build report, not in this file.)

---

## v0.2.0 — cross-built single exe (2026-12-09, supersedes the Actions route above)

Why this section exists: the Actions route never produced an installer —
Run #1 of `build-windows.yml` died in 4 seconds because Joshua's GitHub
account is locked for Actions billing ("account is locked due to a
billing issue"). That lock affects **Actions only**; pushing files and
creating Releases are unaffected and were never blocked by it. Rather
than wait on it, the builder was replaced: the exe is cross-built on
this Linux VM. The workflow file stays in the repo, unused by this build.

### .NET SDK acquisition

`dotnet-install.sh` (https://dot.net/v1/dotnet-install.sh, channel 8.0)
into `~/workspace/dotnet/` — **worked**: .NET SDK 8.0.428 / runtime
8.0.34 (`dotnet --info` verified). One cosmetic wrinkle: tar printed
"Cannot change ownership to uid 2001" during extraction; the SDK is
fully functional despite it. No apt used. Big downloads/state were kept
in the workspace (`TMPDIR`, `NUGET_PACKAGES` under `~/workspace/tmp-dotnet`),
not the 512 MB `/tmp` tmpfs.

### The C# port (`src-windows/`, additive — Python untouched)

- `MuseGadget.Core` (net8.0): pairing v5, BLE framing, identity/state.
  HKDF-SHA256 is hand-rolled over HMACSHA256 (the protocol needs
  expand-only for the direction keys; .NET's HKDF.DeriveKey always does
  extract+expand). P-256 public points for the test scalars are computed
  with a small Jacobian scalar-multiplication (used for key import /
  self-test only).
- `MuseGadgetWin` (net8.0-windows10.0.19041.0, WinForms,
  `EnableWindowsTargeting=true`): ONE self-contained single-file exe.
  The WinRT BLE peripheral (`GattServiceProvider`) is merged into the
  app — no helper process. Two compiler-verified fixes vs the
  never-compiled v0.1 BleHelper source: the write-request state enum
  handling (respond to unprepared writes, let prepared writes throw),
  and advertisement — the 19041 .NET projection exposes no
  `Advertisement` property on `GattServiceProvider`, so the provider
  advertises its GATT service itself while a companion
  `BluetoothLEAdvertisementPublisher` carries the local name, service
  UUID and the 0xFFFF/0x00 manufacturer flag.
- Self-installing: the published exe is named `MuseGadgetSetup.exe`
  because it IS the setup — first double-click copies it to
  `%LocalAppData%\Programs\MuseGadgetWin\MuseGadgetWin.exe`, creates
  Desktop + Start Menu shortcuts (+ a "Remove Muse Gadget" shortcut),
  and relaunches from the installed location. `--portable` runs in
  place; `--uninstall` removes shortcuts/auto-start and deletes the
  program folder (pairing state kept); `--selftest` runs the vector
  self-test and writes `selftest-result.txt`. GUI auto-start is an
  in-app checkbox (Startup-folder shortcut).

### Verification (this VM)

```
dotnet run --project src-windows/MuseGadget.SelfTest (Release)
  transcript_hash, mobile_tx_key, mobile_rx_key, session_id,
  device_pub_from_scalar_2, mobile_pub_from_scalar_1, ecdh_secret,
  hello_device_pub, hello_session_id, hello_transcript_hash,
  client_finished_decrypt, client_finished_accepted, confirmed_sealed,
  bad_hello_rejected, ble_framing_roundtrip,
  identity_locally_administered
SELFTEST RESULT: ALL PASS   (16/16 — community_app_v5 vector reproduces in C#)

PYTHONPATH=/tmp/mgw-deps:src:tests python3 -m unittest tests.test_all tests.test_packaging
Ran 27 tests — OK   (Python suite untouched and still green)

dotnet publish src-windows/MuseGadgetWin -c Release -r win-x64 \
  --self-contained true -p:PublishSingleFile=true
build-win/MuseGadgetSetup.exe:
  file:    PE32+ executable (GUI) x86-64, for MS Windows
  size:    178,987,601 bytes (171 MB — self-contained .NET + WinForms +
           WinRT projection; large, but zero prerequisites on the laptop)
  sha256:  e0712d9921e108240932741170a89dae73c0abb9e27b922317d481f161fd1e70
```

### Stub .bat trap removed

The v0.1 root `.bat` files (which in the v0.2 packaging pass had become
stubs telling the user to go download a Release that did not exist yet —
in a cmd window) are **deleted** in this push. A repo download must
never lead to a terminal window pointing at nothing. This README links
no specific Release tag; the Release is created as the normal finishing
step once this push lands, and only read-back from the public API makes
it real.

### Release status at push time

**Not yet created.** The verified asset ready for the Release step is
`build-win/MuseGadgetSetup.exe` (size + SHA-256 above; kept locally in
the build folder, not committed — it is a 171 MB binary). The Release is
published through the GitHub website with the owner's signed-in browser
session (the connector has `push_files` but no release tool), exactly
like every prior BROKE-N-BORED project. Do not treat the v0.2.0 Release
as existing until `releases/tags/v0.2.0` reads back with the
`MuseGadgetSetup.exe` asset listed.

### NOT verified (unchanged honesty list)

- **The exe has never run on Windows.** Cross-built and PE-verified
  here only. First real run = the install on Fauve's Acer.
- **BLE pairing with the real Muse app — not tested.** First test is
  on her laptop, with her phone and her Muse account.
- **WinForms GUI on Windows** — compiled with EnableWindowsTargeting;
  layout/first-run self-install flow unverified until that run.
- **Acer adapter peripheral role** — unknown until the app runs there.
- **Noise link / link.register** — still not ported (SPEC GAP-1).

---

## v0.2.0 — release-exe shrink pass (2026-12-09, local only, NOT pushed)

Why: the original self-contained single-file exe (178,987,601 bytes)
could not be handed to the GitHub Release through the Muse **browser
tool** — its file hand-off refused it ("browser input files exceed the
classification size limit"). Framing, stated plainly: that limit is the
browser tool's alone. It is **not** a GitHub limit (GitHub release
assets allow up to 2 GB) and **not** a code-push limit (the connector
push is already done). Direct git/SSH from this VM is blocked by the
proxy and git-lfs is not installed, so the browser upload remains the
release-asset route and the exe had to get smaller.

Measured candidates (all `dotnet publish`, Release, win-x64,
self-contained unless noted; same source, packaging flags only):

| # | Candidate | Size (bytes) | SHA-256 | Verdict |
|---|-----------|--------------|---------|---------|
| 0 | Original single-file (baseline) | 178,987,601 | `e0712d9921e108240932741170a89dae73c0abb9e27b922317d481f161fd1e70` | too big for the browser hand-off |
| 1 | \+ `EnableCompressionInSingleFile=true` | 74,254,821 | `261b70917b205221cfa53d4616046149da26053c975bce8bf62c4556bb92dc3e` | works, PE32+ GUI x86-64 |
| 2 | \+ `PublishTrimmed=true`, `TrimMode=partial` | **46,277,090** | `309ff3ece126052ec13d7074310dce9eba46abe95b3694d1df0a067ab5d3a37b` | **winner — see below** |
| 3 | Folder publish (trimmed partial, not single-file), zipped `-9` | 48,183,112 (zip) / 119,463,035 uncompressed, 180 files | `fda03cc79d3c64e6596995a1b4e66defdaaad77342d6c1387bb6fd9f870f173b` | zip is LARGER than candidate 2's exe — rejected |

Candidate 2 details:

- The SDK hard-errors on WinForms trimming by default
  (`NETSDK1175: Windows Forms is not supported or recommended with
  trimming enabled`); the publish only proceeds with the SDK's own
  escape hatch `-p:_SuppressWinFormsTrimError=true`. With it, the
  publish succeeds with **zero ILLink trim warnings** in the log.
- No `TrimmerRootAssembly` entries were added: there were no trim
  failures or warnings for them to fix, and rooting the WinRT
  projection would only grow the file. Partial (not full) trim mode
  was used precisely to lower the WinRT/BLE reflection risk.
- `file`: `PE32+ executable (GUI) x86-64, for MS Windows, 10 sections`
  — same as the baseline.
- C# self-test after the trimmed publish: **16/16, SELFTEST RESULT:
  ALL PASS** (`dotnet run --project src-windows/MuseGadget.SelfTest
  -c Release`; the `community_app_v5` vector still reproduces).
  Honest scope: the self-test exercises the Core library built
  untrimmed on Linux; the trimmed Windows exe itself cannot run on
  this VM, so the trimmed build's WinRT/BLE runtime behaviour is
  unverified until its first run on Windows — the same first-run
  caveat the whole cross-built exe already carries.
- Net effect: 178,987,601 → 46,277,090 bytes (**74% smaller**), fully
  self-contained, no new prerequisites on the laptop, and **under
  150 MB** — no candidate needed to exceed that line.

**Deliverable:** `build-win/release-candidate/MuseGadgetSetup.exe`
= candidate 2 (46,277,090 bytes, SHA-256 `309ff3ec…` above). The loose
`*_cor3.dll` files in the publish folder are not part of the asset —
the single-file exe alone was the deliverable definition in the
original build too.

### Additional fallback candidate — tiny bootstrapper (also built)

For if even ~46 MB ever hits a hand-off limit:
`build-win/release-candidate/bootstrapper/`

- `MuseGadgetSetup.exe` — **14,336 bytes**, SHA-256
  `1047ed02e33df32f54232bed6db0f637a2164ace3d054c681e3276b27de5ccc4`,
  `file`: PE32 executable (GUI) Mono/.Net assembly. It targets
  **.NET Framework 4.8, which ships inside Windows 10**, so it runs on
  a stock laptop with nothing installed (source:
  `src-windows/MuseGadget.Bootstrapper/`, new in this pass, local).
  Ships with its 169-byte `MuseGadgetSetup.exe.config`.
- `MuseGadgetApp-win-x64.zip` — **6,436,149 bytes**, SHA-256
  `7b7d975841e08bd720a51ad156f005969c9b6af98dd4db1f0746898a8a310beb`:
  the framework-dependent single-file app publish (25,651,932 bytes
  unzipped) that the bootstrapper downloads at first run.
- How first run works (still exactly one double-click, zero extra user
  steps): the bootstrapper shows a progress window → downloads
  Microsoft's official `dotnet-install.ps1` from dot.net and installs
  the .NET 8 Windows Desktop runtime **per-user, no admin prompt**,
  into `%LocalAppData%\Programs\MuseGadgetWin\runtime` → downloads
  `MuseGadgetApp-win-x64.zip` from the v0.2.0 GitHub Release →
  extracts it beside the runtime, sets the user `DOTNET_ROOT` →
  launches the app exe, whose own SelfInstaller then copies it to
  `MuseGadgetWin.exe`, creates the shortcuts and relaunches.
  Costs/requirements: internet on first run, and the payload zip must
  also be a Release asset (the bootstrapper fetches it from the
  release URL). Never run on Windows here — same first-run caveat.

---

## v0.2.2 — GUI rebuild (2026-12-09, local only, NOT pushed, no Release)

Why: Joshua ran v0.2.1 on Fauve's Acer and reported the UI was "all
tucked up and confusing": he pasted the SDK token, clicked "Save SDK
token to this device", and could not tell anything had happened (the
only feedback was one line in the log at the bottom), with Pair a
separate second step he still had to find.

What changed — `src-windows/MuseGadgetWin/MainForm.cs` ONLY (layout and
form-level wiring; protocol, PairFlow, BleServer, SetupController,
SelfInstaller and Core untouched; the only other edits are the version
strings: `AppVersion` 0.2.0 → 0.2.2 and csproj `<Version>`):

- Roomy window: 780x660 client (min 640x540), Segoe UI 11pt base,
  20px padding, fixed generous row heights — nothing crammed at
  1366x768.
- A large bold status headline (16pt) at the top always states where
  things stand in plain words: "Step 1: paste the SDK token",
  "Token saved ✓ — ready to pair", "PAIRING OPEN — 9:41 left — now
  use the phone: choose MuseGadgetXXXXXX", "Paired ✓", etc.
- The two-paragraph warning no longer fills the window: the main view
  carries two short lines ("Pairs only to the Muse account that made
  the token you paste. Pairing gives that Muse the same access as
  this Windows account.") and the FULL original warning text —
  substance unchanged — is behind a "Read the full warning" button
  that shows it in a dialog.
- Token area: if a token is already saved on the machine it shows
  "SDK token: saved on this laptop ✓" with a "Replace token" button
  instead of an empty box.
- ONE primary button, big and full-width: "Save token and start
  pairing". One click saves the token (if one is in the box), confirms
  "Token saved ✓" in the headline, and starts pairing immediately.
  Empty box + no saved token → headline says "Paste the SDK token
  first" and nothing else happens. Invalid token → headline + dialog
  say so at once.
- During pairing the headline carries the live countdown (1s timer)
  and the device name; the log stays below as secondary detail.
  Every button click changes the headline immediately — no silent
  actions.
- Device name / node ID / paired status and the autostart checkbox
  sit small in a bottom strip.

Verification (this VM):

```
dotnet build src-windows/MuseGadgetWin -c Release -r win-x64
  Build succeeded — 0 errors (1 pre-existing CS0067 warning in
  BleServer.cs, untouched)

dotnet run --project src-windows/MuseGadget.SelfTest -c Release
  16 PASS lines — SELFTEST RESULT: ALL PASS (16/16)

PYTHONPATH=/tmp/mgw-deps:src:tests python3 -m unittest tests.test_all tests.test_packaging
  Ran 27 tests — OK (27/27)
  (Note: /tmp/mgw-deps had lost the `cryptography` package since the
  earlier session — reinstalled via pip before this run; first attempt
  failed on that import only, no test failures.)

dotnet publish src-windows/MuseGadgetWin -c Release -r win-x64 \
  --self-contained true -p:PublishSingleFile=true \
  -p:EnableCompressionInSingleFile=true \
  -o build-win/release-candidate-v022
  — EXACTLY the v0.2.1 flags. NO trimming of any kind (trimming
  disabled built-in COM and broke v0.2.0 — not repeated).
```

**Release candidate:** `build-win/release-candidate-v022/MuseGadgetSetup.exe`

```
  file:    PE32+ executable (GUI) x86-64, for MS Windows, 10 sections
  size:    74,257,079 bytes (v0.2.1 was 74,254,821 — +2,258 B of GUI code)
  sha256:  b9e202475bf48ccc42c57de400427cf8f5e8433bedcde796b935458517f9fb09
```

(The loose `*_cor3.dll`/`.pdb` files in that folder are publish
byproducts, not part of the asset — the single-file exe alone is the
deliverable, same as v0.2.1.)

### NOT verified (unchanged honesty list)

- **The exe has never run on Windows** — the new layout is compiled
  and PE-verified here only. First real run of the new GUI = the
  install on Fauve's Acer; headline/countdown behaviour on a live
  pairing is unverified until then.
- BLE pairing with the real Muse app — not tested.
- Acer adapter peripheral role — unknown until the app runs there.
- Noise link / link.register — still not ported (SPEC GAP-1).

Release status: **not published, nothing pushed** — publishing is the
parent's step, after read-back verification like prior versions.

## v0.2.3 — PairFlow ordering fix + adapter diagnostics (2026-12-09, local only, NOT pushed, no Release)

Why: on Fauve's Acer the v0.2.1/v0.2.2 log printed "Pairing is OPEN
for 10 minutes" and THEN "Pairing could not start" — the OPEN line
was a lie told before the failure. Found in a parent code audit.

What changed:

1. `src-windows/MuseGadgetWin/PairFlow.cs` — BUG FIX (ordering):
   `PairAsync` called `onOpen(...)` BEFORE
   `await transport.StartAsync(...)`. The form's onOpen prints
   "Pairing is OPEN", so a StartAsync failure (the peripheral-role
   throw) surfaced only after a false OPEN. Now StartAsync is
   awaited first and onOpen fires only after it succeeds; if
   StartAsync throws, onOpen never fires and the failure is what
   the user sees. SetupWindow payload unchanged.

2. `src-windows/MuseGadgetWin/BleServer.cs` — DIAGNOSTICS:
   `StartAsync` now calls a new `LogAdapterReport(adapter)` right
   after `BluetoothAdapter.GetDefaultAsync()` and before the
   peripheral-role gate. It logs, in plain lines via the existing
   Log event: adapter device id, adapter Bluetooth address (MAC),
   `low_energy_supported`, `central_role_supported`,
   `peripheral_role_supported`, and the Bluetooth radio name +
   state from `Windows.Devices.Radios.Radio.GetRadiosAsync()`
   (Kind == Bluetooth); if the radio query throws, it logs that
   honestly instead. The IsPeripheralRoleSupported check itself
   is UNCHANGED — it stays the gate, nothing bypassed.

3. Version strings: `AppVersion` 0.2.2 → 0.2.3 (MuseApi.cs) and
   csproj `<Version>` 0.2.2 → 0.2.3. Nothing else touched.

Verification (this VM):

```
dotnet build src-windows/MuseGadgetWin -c Release -r win-x64
  Build succeeded — 0 errors (1 pre-existing CS0067 warning,
  BleServer.CentralDisconnected, pre-dates this change)

dotnet run --project src-windows/MuseGadget.SelfTest -c Release
  16 PASS lines — SELFTEST RESULT: ALL PASS (16/16)

PYTHONPATH=/tmp/mgw-deps:src:tests python3 -m unittest tests.test_all tests.test_packaging
  Ran 27 tests — OK (27/27)

dotnet publish src-windows/MuseGadgetWin -c Release -r win-x64 \
  --self-contained true -p:PublishSingleFile=true \
  -p:EnableCompressionInSingleFile=true \
  -o build-win/release-candidate-v023
  — EXACTLY the v0.2.1/v0.2.2 flags. NO trimming of any kind.
```

**Release candidate:** `build-win/release-candidate-v023/MuseGadgetSetup.exe`

```
  file:    PE32+ executable (GUI) x86-64, for MS Windows, 10 sections
  size:    74,258,319 bytes (v0.2.2 was 74,257,079 — +1,240 B)
  sha256:  6b41dbf429364dd0e9ee6946b36e87db0645eada4658b553d0ef674bb37cc935
```

### NOT verified (unchanged honesty list)

- **The exe has never run on Windows** — the adapter-report lines
  and the fixed OPEN ordering are compiled and PE-verified here
  only. First real run = Fauve's Acer.
- BLE pairing with the real Muse app — not tested.
- Whether the Acer's Intel AC 7265 ever reports peripheral role
  true under Windows — the new report will show exactly what
  Windows reports, in one shot, on the next run there.
- Noise link / link.register — still not ported (SPEC GAP-1).

Release status: **not published, nothing pushed** — publishing is
the parent's step.

---

## v0.3.0 — carbon-copy from XP installed Linux gadget (2026-12-13)

Joshua directed a carbon copy of the working Linux version instead of
the v0.2 reimplementation. Source was the installed `musegadget` tree
on XP (49 files, program files only; no pairing state or tokens).
33 engine files byte-identical, 16 changed for Windows, plus
`_platform.py`; see `carbon-port/windows/UPSTREAM-DIFF.md`.
WinRT Bluetooth is `GattServiceProvider` only (the v0.2.3 invalid
companion advertisement is gone).

Tests: engine 32/32, packaging 24/24. Asset `MuseGadgetWin.exe`,
89,064,009 bytes, SHA-256
`f58a790bf43ab24d2ea2b004e2e38a55d50819bc069d2a17767b512eb3809751`,
PE32+ GUI x86-64, single-file compressed, PublishTrimmed=false.
Source pushed 2026-12-13 as commit
`2b373274a38b653b45a057ffbb570b7178a1017f` (71 files).

NOT verified: v0.3.0 has not run on Fauve's Acer. Windows Bluetooth
friendly-name discovery/acceptance by the Muse app, pairing, Noise
registration, PowerShell, and auto-start all remain real-laptop tests.
Targus/Realtek peripheral-role adapter required; Fauve's own token only.
