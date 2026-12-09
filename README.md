# Muse Gadget for Windows (v0.2.0)

Turns a Windows 10 laptop into a Muse gadget — the Windows counterpart of
the Linux Muse Gadget SDK, built for Fauve's Acer Aspire 5
(A515-43-R19L, Windows 10 Home). Same BLE pairing protocol (community
pairing v5), same commands, designed so the real Muse app pairs with it
unchanged.

> **Status — read this first.** The pairing protocol core is built and
> unit-tested against the upstream published test vectors — in Python
> (27 tests) and again in C# (the `community_app_v5` vector reproduces
> byte-for-byte, full session included). **BLE pairing has NOT been
> verified yet** — that can only happen on the actual laptop, with Fauve's
> phone and her Muse account. The always-on post-pairing link (Noise
> session to the Muse VM) is **not ported yet** — see GAP-1 in
> [SPEC.md](SPEC.md). The app tells you this in its own window; it does
> not pretend to be connected when it isn't.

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
active man-in-the-middle attack. The app shows this warning on its main
screen.

## Install — one file, no terminal, nothing to install first

1. Download **`MuseGadgetSetup.exe`** from this project's GitHub
   **Releases** page (the v0.2.0 release).
2. Double-click it. That's the whole install: it copies itself into
   place (`%LocalAppData%\Programs\MuseGadgetWin`), puts **Muse Gadget
   for Windows** shortcuts on the desktop and in the Start Menu, and
   opens the app. No administrator password, no wizard, **no Python, no
   .NET, no .bat files** — the one exe is a self-contained Windows
   program (app + Bluetooth, all compiled in).
   - Inside the app you can tick "start automatically when I sign in".
3. In the app: paste the **SDK token** from gadgets.muse.ai
   (Account → SDK tokens, on *Fauve's* account) into the box and click
   **Save token**. The token stays on this laptop.
4. Click **Pair**. For the next 10 minutes, on Fauve's phone: Muse app →
   Settings → Devices → turn on Developer mode (Allow community devices) →
   **+** Add Device → choose **MuseGadgetXXXXXX** (the name shown in the
   app window) → accept the community-device warning → pick the Wi-Fi
   network shown.

To remove it: use the **Remove Muse Gadget** Start Menu shortcut (or run
the installed app with `--uninstall`). Shortcuts and the program folder
are removed; the pairing state folder (`%ProgramData%\MuseGadgetWin`)
is deliberately kept, so reinstalling doesn't erase a pairing.

### How this build is made (no GitHub Actions)

The exe is **cross-built on Linux** with the .NET 8 SDK:
`dotnet publish -r win-x64 --self-contained -p:PublishSingleFile=true`
against `net8.0-windows10.0.19041.0` with `EnableWindowsTargeting` — one
real Windows PE executable, verified with `file` and hashed in
BUILD-LOG.md. The earlier GitHub Actions builder route is bypassed (the
repo's workflow file remains, unused for this build). The exe has never
run on Windows in the build environment — its first real run is the
install step above, on Fauve's Acer.

## What's in here

- `src-windows/` — the shipping Windows program, pure C# (no Python
  runtime on the laptop):
  - `MuseGadget.Core/` — pairing v5 (P-256 ECDH, HKDF-SHA256,
    AES-256-GCM), BLE chunk framing, identity/state, and the self-test
    that reproduces the published `community_app_v5` vector.
  - `MuseGadgetWin/` — the single-file WinForms app: the BLE peripheral
    (WinRT `GattServiceProvider`, merged in — no helper process), the
    setup controller, the Muse API client, the self-installer, and the
    one-window GUI (token box, Pair button, status log).
  - `MuseGadget.SelfTest/` — console runner for the vector self-test
    (`dotnet run --project src-windows/MuseGadget.SelfTest`).
- `src/muse_gadget_win/` — the original Python core (pairing v5, BLE
  framing/setup, identity/state, Muse API client, command executor),
  kept and still tested; `src/BleHelper/` — the earlier C# BLE helper
  whose WinRT code was merged into the app above.
- `tests/` — the Python headless unit tests (27) incl. the upstream
  pairing test vector. `SPEC.md` — the full protocol map, with sources
  and the GAP list. `BUILD-LOG.md` — what was actually tested, with
  results.
- There are **no .bat files** in this project anymore. A repo download is
  source code for builders; the program for the laptop is only ever the
  single exe from Releases.

## On-laptop verification (the next step)

On Fauve's Acer, with her phone: install as above → Pair → confirm the
app finds `MuseGadgetXXXXXX`, completes through Wi-Fi selection, and the
window reports *paired*. If the app reports the Bluetooth adapter cannot
advertise (peripheral role not supported), that adapter can't pair this
way — that answer is also a result. Then check
`%ProgramData%\MuseGadgetWin\pairing.json` exists (don't share its
contents — it holds device tokens).

## Attribution & licence

A community port of the **Muse Gadget SDK** by Meta Platforms
(https://github.com/facebookincubator/muse-gadget-sdk, Apache License
2.0). Protocol constants and wire formats follow that SDK so the Muse
apps pair unchanged; this implementation was written from its published
source and documentation. Not affiliated with or endorsed by Meta.
