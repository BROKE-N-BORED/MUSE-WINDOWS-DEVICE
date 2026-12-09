# Muse Gadget for Windows (v0.2.0)

Turns a Windows 10 laptop into a Muse gadget — the Windows counterpart of
the Linux Muse Gadget SDK, built for Fauve's Acer Aspire 5
(A515-43-R19L, Windows 10 Home). Same BLE pairing protocol (community
pairing v5), same commands, designed so the real Muse app pairs with it
unchanged.

> **Status — read this first.** The pairing protocol core is built and
> unit-tested against the upstream published test vectors, and v0.2.0 is
> built on a real Windows builder (GitHub Actions) into a single
> executable installer. **BLE pairing has NOT been verified yet** — that
> can only happen on the actual laptop, with Fauve's phone and her Muse
> account. The always-on post-pairing link (Noise session to the Muse VM)
> is **not ported yet** — see GAP-1 in [SPEC.md](SPEC.md). The app tells
> you this in its own window; it does not pretend to be connected when it
> isn't.

## Whose Muse does it pair to? — the token's owner, only

**This pairs to the Muse account that created the SDK token you paste —
and to no other account.** This laptop is Fauve's computer, so the token
must come from **Fauve's own** gadgets.muse.ai account, created while she
is logged in as herself, and entered on her laptop. Never use Joshua's
token or anyone else's: whoever's token is pasted is whose Muse the
laptop pairs to.

The code being hosted in the `BROKE-N-BORED` GitHub repository changes
nothing about that. GitHub is only public code hosting for this project:
downloading or installing from there does **not** link this laptop to
Joshua's Muse, Joshua's GitHub, or anyone else's account.

## ⚠️ What pairing means

Pairing gives Muse **the same access to this laptop as the Windows
account signed in on it**: it can run commands (PowerShell) and read and
write files as that account. If that account is an administrator, Muse
gets administrator access too. Only pair with a Muse account you trust,
and pair at home on a network you trust — community pairing cannot stop an
active man-in-the-middle attack. The installer shows this warning before
it installs, and the app shows it on its main screen.

## Install — one file, no terminal, nothing to install first

1. Download **`MuseGadgetSetup.exe`** from this repo's
   [v0.2.0 Release](https://github.com/BROKE-N-BORED/MUSE-WINDOWS-DEVICE/releases/tag/v0.2.0).
2. Double-click it and finish the wizard (Next → Install → Finish).
   No administrator password is asked for: it installs just for the
   signed-in user, puts **Muse Gadget for Windows** shortcuts on the
   desktop and in the Start Menu, and can open the app when it finishes.
   You can also tick "start automatically when I sign in" in the wizard.
   - There is **no Python to install, no .NET to install, no .bat
     files** — the app (`MuseGadgetWin.exe`) and its Bluetooth helper
     (`BleHelper.exe`) are real compiled executables inside the
     installer.
3. In the app: paste the **SDK token** from gadgets.muse.ai
   (Account → SDK tokens, on *Fauve's* account) into the box and click
   **Save token**. The token stays on this laptop.
4. Click **Pair**. For the next 10 minutes, on Fauve's phone: Muse app →
   Settings → Devices → turn on Developer mode (Allow community devices) →
   **+** Add Device → choose **MuseGadgetXXXXXX** (the name shown in the
   app window) → accept the community-device warning → pick the Wi-Fi
   network shown.

To remove it: Settings → Apps → **Muse Gadget for Windows** → Uninstall
(Inno Setup uninstaller). The pairing state folder
(`%ProgramData%\MuseGadgetWin`) is deliberately kept, so reinstalling
doesn't erase a pairing.

### Install design notes

- **Per-user install, no admin prompt** — chosen so setup is one wizard
  Fauve can finish alone. The state folder is created under
  `%ProgramData%\MuseGadgetWin` with modify permission for this
  laptop's signed-in users (the trade for no admin prompt: on a shared
  PC, other local users could read the token/pairing files — this is a
  single-user laptop, and the trade is documented here, not hidden).
- The installer is built by `.github/workflows/build-windows.yml` on a
  `windows-latest` GitHub Actions runner: tests run there first, then
  BleHelper is compiled self-contained (.NET 8), the Python app is frozen
  with PyInstaller, and Inno Setup packages both into
  `MuseGadgetSetup.exe`, which the same workflow publishes to the
  Release.

## What's in here

- `src/muse_gadget_win/` — Python core: pairing v5, BLE framing/setup,
  identity/state, Muse API client, command executor (PowerShell
  `system.run`, `file.read`/`file.write`, `device.health`), link framing.
- `src/BleHelper/` — C#/.NET WinRT BLE peripheral helper (Python has no
  BLE peripheral library; see SPEC.md §9), compiled in CI.
- `src/MuseGadgetWin.pyw` — the GUI (token box, Pair button, status log),
  frozen into `MuseGadgetWin.exe`.
- `packaging/` — Inno Setup script + the warning shown in the wizard;
  `tools/make_icon.py` — generates the app icon (no binary committed).
- `.github/workflows/build-windows.yml` — the Windows build + Release.
- `tests/` — headless unit tests incl. the upstream pairing test vector
  and the packaging checks.
- `SPEC.md` — the full protocol map this was built from, with sources and
  the GAP list. `BUILD-LOG.md` — what was actually tested, with results.
- The v0.1 prototype `.bat` files and `tools/install.ps1` are **not** used
  by v0.2.0 (the `.bat` files now just point at the Release).

## On-laptop verification (the next step)

On Fauve's Acer, with her phone: install as above → Pair → confirm the
app finds `MuseGadgetXXXXXX`, completes through Wi-Fi selection, and the
window reports *paired*. If the helper reports
`peripheral_role_supported: false`, that adapter can't advertise and this
laptop can't pair this way — that answer is also a result. Then check
`%ProgramData%\MuseGadgetWin\pairing.json` exists (don't share its
contents — it holds device tokens).

## Attribution & licence

A community port of the **Muse Gadget SDK** by Meta Platforms
(https://github.com/facebookincubator/muse-gadget-sdk, Apache License
2.0). Protocol constants and wire formats follow that SDK so the Muse
apps pair unchanged; this implementation was written from its published
source and documentation. Not affiliated with or endorsed by Meta.
