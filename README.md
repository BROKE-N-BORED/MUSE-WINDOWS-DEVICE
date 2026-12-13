# Muse Gadget for Windows (v0.3.0 test build)

Turns a Windows 10 laptop into a Muse gadget. v0.3.0 is a carbon-copy
build: made from the working Linux Muse Gadget installed on XP, with
only the Windows platform parts changed. 33 engine files are
byte-identical to the XP copy, including pairing, Noise, and the
always-on link. The old v0.2 reimplementation in `src/` and
`src-windows/` is kept for history; the v0.3.0 build is in
[`carbon-port/`](carbon-port/).

> **Status — read this first.** Tests on the build computer passed
> 32/32 (engine) and 24/24 (packaging). **v0.3.0 has not yet run on
> Fauve's Acer.** Windows controls the Bluetooth name it broadcasts,
> so it is not yet proven that the Muse app will list or accept this
> laptop. Do not treat pairing as proven until the real-laptop test.
> See [`carbon-port/RELEASE-v0.3.0.md`](carbon-port/RELEASE-v0.3.0.md)
> and [`carbon-port/windows/UPSTREAM-DIFF.md`](carbon-port/windows/UPSTREAM-DIFF.md).

## Whose Muse does it pair to?

**The token's owner, only.** This laptop is Fauve's, so use **Fauve's
own** SDK token from her gadgets.muse.ai account, entered on her
laptop. Never use Joshua's token. GitHub here is code hosting only;
downloading from here does not link the laptop to anyone's Muse.

Pairing gives Muse the same access as the Windows account signed in on
the laptop: it can run PowerShell commands and read and write files as
that account. Only pair with a Muse account you trust, at home, on a
network you trust.

## Install and pair

A Bluetooth adapter that supports BLE peripheral role is required.
On Fauve's Acer that means the Targus/Realtek USB adapter plugged in;
the built-in Intel card does not support it.

1. Download **`MuseGadgetWin.exe`** from the v0.3.0 entry on this
   project's GitHub **Releases** page.
2. Double-click it. Do not run it as administrator. If Windows
   SmartScreen appears, click **More info**, then **Run anyway**.
3. Confirm the window says v0.3.0. Paste Fauve's own SDK token and
   click **Save token**. Do not send the token to anyone.
4. Click **Pair with the Muse app** and keep the log visible. Windows
   may show the laptop's friendly name instead of `MuseGadgetXXXXXX`.
5. On Fauve's phone, in the Muse app: Settings > Devices > Developer
   mode on > + Add Device. Look for the laptop/Windows friendly name,
   accept the community-device warning, and choose the current
   Wi-Fi/connection shown.
6. If pairing finishes cleanly, the app starts the service
   automatically.

v0.3.0 asset: `MuseGadgetWin.exe`, 89,064,009 bytes, SHA-256
`f58a790bf43ab24d2ea2b004e2e38a55d50819bc069d2a17767b512eb3809751`,
single-file, no trimming.

## What's in here

- `carbon-port/windows/engine/` — the XP Linux gadget engine plus the
  Windows platform layer, with Apache License 2.0 `LICENSE`.
- `carbon-port/windows/shell/` — the double-click Windows GUI and
  WinRT Bluetooth helper (`GattServiceProvider` only).
- `carbon-port/windows/packaging/` and `carbon-port/windows/tests/` —
  single-file packaging and tests.
- `src/`, `src-windows/`, `SPEC.md`, `BUILD-LOG.md` — the earlier
  v0.1/v0.2 reimplementation and its history. Not the v0.3.0 build.

## Attribution and licence

Community build based on the **Muse Gadget SDK** by Meta Platforms
(https://github.com/facebookincubator/muse-gadget-sdk), Apache License
2.0. Per-file headers and the license are preserved in
`carbon-port/windows/engine/`. Not affiliated with or endorsed by Meta.
