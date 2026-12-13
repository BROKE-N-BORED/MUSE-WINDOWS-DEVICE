# Muse Gadget for Windows v0.3.0

Carbon-copy build: made from the working Linux Muse Gadget installed on
XP, with only the Windows platform parts changed. 33 engine files are
byte-identical to the XP copy, including pairing, Noise, and the
always-on link. Apache License 2.0 headers and LICENSE are preserved.
Community build, not affiliated with or endorsed by Meta.

Tests on the build computer: engine 32/32, packaging 24/24.

**Not yet run on Fauve's Acer.** This is the real-laptop test build.
The biggest unknown is Windows Bluetooth: Windows controls the
advertised name, so it is not yet proven that the Muse app will list
or accept this laptop. Do not treat pairing as proven until it is
tested on the Acer with Fauve's phone.

## Before you start

- Keep the Targus/Realtek USB Bluetooth adapter plugged in. A
  Bluetooth adapter that supports BLE peripheral role is required;
  the Acer's built-in Intel card does not.
- Bluetooth on. Close Bluetooth LE Explorer if it is open.
- Use **Fauve's own** SDK token from her gadgets.muse.ai account
  only. Never use Joshua's token. Whoever's token is pasted is whose
  Muse the laptop pairs to.
- Pairing gives Muse the same access as the Windows account signed in
  on the laptop.

## Install and pair

1. Download `MuseGadgetWin.exe` from this release.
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

Asset: `MuseGadgetWin.exe`, 89,064,009 bytes,
SHA-256 `f58a790bf43ab24d2ea2b004e2e38a55d50819bc069d2a17767b512eb3809751`,
PE32+ GUI x86-64, single-file, no trimming.
