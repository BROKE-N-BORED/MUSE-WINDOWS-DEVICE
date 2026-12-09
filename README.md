# Muse Gadget for Windows (v0.1 prototype)

Turns a Windows 10 laptop into a Muse gadget — the Windows counterpart of
the Linux Muse Gadget SDK, built for Fauve's Acer Aspire 5
(A515-43-R19L, Windows 10 Home). Same BLE pairing protocol (community
pairing v5), same commands, designed so the real Muse app pairs with it
unchanged.

> **Status — read this first.** The pairing protocol core is built and
> unit-tested against the upstream published test vectors. **BLE pairing
> has NOT been verified yet** — that can only happen on the actual laptop,
> with Fauve's phone and her Muse account. The always-on post-pairing
> link (Noise session to the Muse VM) is **not ported in v0.1** — see
> GAP-1 in [SPEC.md](SPEC.md). The app tells you this in its own window;
> it does not pretend to be connected when it isn't.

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
Joshua's Muse, Joshua's GitHub, or anyone else's account. The GitHub
App repository-access used to publish the code was a GitHub-only step for
putting files in that repo — it pairs nothing to anyone's Muse.

## ⚠️ What pairing means

Pairing gives Muse **the same access to this laptop as the Windows
account signed in on it**: it can run commands (PowerShell) and read and
write files as that account. If that account is an administrator, Muse
gets administrator access too. Only pair with a Muse account you trust,
and pair at home on a network you trust — community pairing cannot stop an
active man-in-the-middle attack.

## Install (no terminal)

1. Download / unzip `muse-gadget-windows-v0.1.0.zip`.
2. Double-click **`Install Muse Gadget.bat`**. It installs the app, the
   one Python dependency (`cryptography`), sets up a private state folder,
   and puts a **Muse Gadget for Windows** shortcut on the desktop.
   - Python 3.11+ must be installed first (python.org, tick "Add to PATH")
     — the installer tells you if it's missing.
   - Bluetooth needs the small `BleHelper` program: the installer builds
     it if the .NET SDK is present, or uses a prebuilt `BleHelper.exe` in
     the package. If neither is there, pairing will say so plainly.
3. Double-click the desktop shortcut. Paste the **SDK token** from
   gadgets.muse.ai (Account → SDK tokens, on *Fauve's* account) into the
   box and click **Save token**. The token stays on this laptop.
4. Click **Pair**. For the next 10 minutes, on Fauve's phone: Muse app →
   Settings → Devices → turn on Developer mode (Allow community devices) →
   **+** Add Device → choose **MuseGadgetXXXXXX** (the name shown in the
   app window) → accept the community-device warning → pick the Wi-Fi
   network shown.

## What's in here

- `src/muse_gadget_win/` — Python core: pairing v5, BLE framing/setup,
  identity/state, Muse API client, command executor (PowerShell
  `system.run`, `file.read`/`file.write`, `device.health`), link framing.
- `src/BleHelper/` — C#/.NET WinRT BLE peripheral helper (Python has no
  BLE peripheral library; see SPEC.md §9).
- `src/MuseGadgetWin.pyw` — the GUI (token box, Pair button, status log).
- `tools/` — installer (`install.ps1` + double-click `.bat`) and the zip
  packaging script.
- `tests/` — headless unit tests incl. the upstream pairing test vector.
- `SPEC.md` — the full protocol map this was built from, with sources and
  the GAP list. `BUILD-LOG.md` — what was actually tested, with results.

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
