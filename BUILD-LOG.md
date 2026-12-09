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
