# WinRT BLE notes — Windows adapter for the carbon-copy port

Research only, 2026-12-13. Sources: Microsoft Learn (URLs inline), current
`src-windows/MuseGadgetWin/{BleServer,PairFlow,SetupController}.cs`, `SPEC.md`,
upstream `facebookincubator/muse-gadget-sdk` `linux/AGENTS.md`,
`linux/src/musegadget/identity.py`, and `ble_server.py` read via the GitHub
connector (blob `1eaf789063e86a0e9e9342b8f9c2a356c6a199c5`).

## Why v0.2.3 threw "Invalid advertisement payload"

Documented, not a size guess. `BluetoothLEAdvertisementPublisher` only allows
Manufacturer Specific Information (0xFF) and non-standard types not reserved
by the system. System-reserved / not allowed include Flags (0x01), incomplete
and complete 128-bit Service UUID lists (0x06/0x07), Shortened/Complete Local
Name (0x08/0x09), and Service Data 128-bit (0x21). Microsoft states you can't
add `Advertisement.Flags` or `Advertisement.LocalName`; trying to set those
restricted values results in a runtime exception, and an advertisement
containing reserved types is rejected with an exception when `Start()` is
called:
https://learn.microsoft.com/en-us/uwp/api/windows.devices.bluetooth.advertisement.bluetoothleadvertisementpublisher?view=winrt-26100
https://learn.microsoft.com/en-us/uwp/api/windows.devices.bluetooth.advertisement.bluetoothleadvertisementpublisher.-ctor?view=winrt-28000

Current `BleServer.cs` does exactly the forbidden thing in its companion
publisher — `LocalName = localName`, `ServiceUuids.Add(7fdd3d1c-…)`, plus
manufacturer data — and calls `_publisher.Start()` **before**
`_provider.StartAdvertising(...)`. So the GATT provider never got to advertise.
Size would also not fit one legacy packet (Flags 3 + 128-bit UUID section 18 +
`MuseGadgetXXXXXX` name section 18 + manufacturer section 5 = 44 of 31 bytes),
but the reserved-type policy is sufficient and documented; do not "fix" it by
trimming bytes.

## What GattServiceProvider advertising actually gives

- `GattServiceProviderAdvertisingParameters` has only `IsConnectable`,
  `IsDiscoverable`, `ServiceData`, and PHY options — no local name, no
  manufacturer data:
  https://learn.microsoft.com/en-us/uwp/api/windows.devices.bluetooth.genericattributeprofile.gattserviceprovideradvertisingparameters?view=winrt-28000
- Microsoft's GATT server guide: `IsDiscoverable` "advertises the friendly name
  to remote devices"; `IsConnectable` advertises a connectable advertisement
  for peripheral role; when both are true "the system will add the Service Uuid
  to the advertisement packet. There are only 31 bytes in the Advertisement
  packet and a 128-bit UUID takes up 16 of them!"
  https://learn.microsoft.com/en-us/windows/uwp/devices-sensors/gatt-server
- GAP, GATT, Device Information and Scan Parameters services are
  system-reserved and cannot be published (same guide). So there is **no
  documented WinRT app API to set a custom advertised local name or the GAP
  device name**. The friendly name is Windows-controlled. Exact on-air layout
  (advertisement vs scan response, truncation of a long friendly name beside
  an 18-byte UUID section) is **unknown / undocumented** — verify with a BLE
  scanner, don't assert it.
- `ServiceData` (added Windows 10 1903 / 18362) adds a ServiceData section for
  the service UUID "if space is available"; it is not manufacturer data (0xFF)
  and upstream/the app have no documented use for it. Don't use it as a
  substitute for the 0xFFFF flag:
  https://learn.microsoft.com/en-us/uwp/api/windows.devices.bluetooth.genericattributeprofile.gattserviceprovideradvertisingparameters.servicedata?view=winrt-26100
- Status: `Created/Stopped/Started/Aborted/StartedWithoutAllAdvertisementData`
  (last added 1903/18362); event args carry `Status` and `Error`:
  https://learn.microsoft.com/en-us/uwp/api/windows.devices.bluetooth.genericattributeprofile.gattserviceprovideradvertisementstatus?view=winrt-28000
  https://learn.microsoft.com/en-us/uwp/api/windows.devices.bluetooth.genericattributeprofile.gattserviceprovideradvertisementstatuschangedeventargs?view=winrt-28000
- No API to force-disconnect a central:
  https://learn.microsoft.com/en-us/uwp/api/windows.devices.bluetooth.genericattributeprofile.gattserviceprovider?view=winrt-28000
- A manufacturer-data-only `BluetoothLEAdvertisementPublisher` is documented
  as the broadcaster/beacon class, best-effort, limited resource
  (https://learn.microsoft.com/en-us/windows/uwp/devices-sensors/bluetooth-low-energy-overview).
  Microsoft does **not** document it merging into the GATT provider's
  connectable advertisement, sharing its address, or being associable by a
  scanner with the service. Unknown; not a reliable way to deliver the
  0xFFFF/[0] flag to the Muse app.

## What upstream needs — the real risk

Upstream BlueZ advertises peripheral type, `LocalName=MuseGadgetXXXXXX`
(10-char prefix + last 6 hex, no separator), `ServiceUUIDs=[7fdd3d1c-…]`,
`ManufacturerData{0xFFFF:[0]}` ("manufacturer data the apps read as the
device's paired flag… informational, not authenticated"), and also sets the
adapter Alias because "the phone reads the GAP name as well as the advertised
one." `linux/AGENTS.md`: "the apps compare the text after the prefix with the
six hex digits that end the node id"; `ble_name` is "the device to choose in
the Muse app."

So discovery is **not proven UUID-only**. Evidence points to the name mattering
at least for display/validation, and possibly for scan filtering — the app
itself is not in the SDK, so which stage is **unknown**. Removing the companion
publisher fixes the crash and should put the service UUID + Windows friendly
name on air; it does **not** guarantee the Muse app lists or accepts the
laptop. Do not rename the PC (out of scope, and unproven as a fix).

## Recommended adapter (thin C# WinRT helper, Python owns logic)

1. **One advertiser: `GattServiceProvider` only.** Delete the companion
   publisher from the design. `CreateAsync(service UUID)` → RX
   Write|WriteWithoutResponse / Plain, TX Read|Notify / Plain → subscribe
   `AdvertisementStatusChanged` **before**
   `StartAdvertising({IsDiscoverable=true, IsConnectable=true})`, no
   `ServiceData`. Only report "pairing open" after `Started` (or
   `StartedWithoutAllAdvertisementData`, logged as a warning); surface
   `Aborted` + `Error`, and a start timeout, as failures. `StartAdvertising`
   returning is not proof of being on air.
2. **Handlers for every property declared.** Microsoft: failing to register a
   handler completes the request immediately with UnlikelyError (GATT server
   guide above). Current code declares TX Read with no `ReadRequested` — fix:
   return the last notified value (upstream `ReadValue` behaviour), honouring
   offset/length. RX: deferral, copy bytes, `Respond()` only when
   `Option == WriteWithResponse` (guide's pattern), log `Option`/`Offset`/length;
   prepared/long-write behaviour in WinRT is undocumented here — log it, don't
   invent reassembly.
3. **MTU / notify:** `GattSubscribedClient.MaxNotificationSize` — "any data
   larger than the maximum size will be truncated by the system" (guide).
   `GattSession.MaxPduSize` is read-only, OS-managed; Windows cannot be pinned
   to BlueZ's `ExchangeMTU=256`:
   https://learn.microsoft.com/en-us/uwp/api/windows.devices.bluetooth.genericattributeprofile.gattsession.maxpdusize?view=winrt-28000
   https://learn.microsoft.com/en-us/uwp/api/windows.devices.bluetooth.genericattributeprofile.gattsubscribedclient?view=winrt-28000
   Adapter must report actual `MaxPduSize`/`MaxNotificationSize` (+ changes) to
   Python and never silently send a packet larger than `MaxNotificationSize`;
   keep upstream ≤160 B packets / 50 ms stagger, check each
   `NotifyValueAsync` result. Risk carried from upstream notes: Android writes
   `negotiatedMtu-3` uncapped and rejects writes >512 B; if Windows negotiates
   a large MTU, provision may fail app-side. Unverified until a real phone.
4. **Disconnect:** honest no-op + local reset (no WinRT API). Detect loss via
   `SubscribedClientsChanged` / `GattSession.SessionStatusChanged` (Closed)
   and emit it to Python — current `CentralDisconnected` is never raised.
5. **IPC:** helper does BLE only: start/stop, write-received (bytes),
   notify (bytes), status/error/MTU/subscribe/disconnect events, adapter
   report. All pairing/framing/setup logic stays in the carbon-copy Python.
   Optional manufacturer-only beacon experiment, if ever tried, must be
   non-fatal, after the provider is Started, separately logged — not default.

## Windows version / TFM

- GATT server + peripheral role: Windows 10 Creators Update 15063
  (`GattServiceProvider`, characteristics, session); publisher since 10240;
  `ServiceData` and `StartedWithoutAllAdvertisementData` since 1903/18362.
  Publisher `UseExtendedAdvertisement`/`IsAnonymous`/TX-power options are
  2004/19041 — don't call them.
- The Acer was **originally** Windows 10 Home 1903 (build 18362). Its **current
  build is unconfirmed** — a feature update may have moved it, and nothing in
  the log provided here establishes the build v0.2.3 ran on. Do not treat 18362
  as current, and do not claim v0.2.3 proved anything about running on 18362.
- Conditional assessment, if it were still on 18362: every BLE API this design
  uses exists by 18362 (above), and Microsoft says the TFM version "indicates
  which APIs are available to your app. It doesn't control the OS version that
  your app supports at runtime"; to support older than the TFM you set
  `SupportedOSPlatformVersion`:
  https://learn.microsoft.com/en-us/windows/apps/desktop/modernize/desktop-to-uwp-enhance
  So a `net8.0-windows10.0.19041.0` WinForms/helper program **could** still run
  on 18362 as long as it calls no 19041-only API — plausible, not proven for
  this laptop. The real hazards of keeping 19041 are silent use of a
  19041-only API and no compile-time warning.
- Recommendation: target `net8.0-windows10.0.18362.0` outright (nothing here
  needs newer), or keep 19041 with
  `SupportedOSPlatformVersion`/`TargetPlatformMinVersion` 10.0.18362.0. Log the
  actual OS build in the adapter report on every start so this stops being a
  guess.

## Honest GUI wording / unknowns

Say: Windows controls the Bluetooth name, so the laptop may appear under its
Windows friendly name, not `MuseGadgetXXXXXX`; pairing with the Muse app is
unverified until tested; Windows cannot force-disconnect the phone; a
peripheral-role-capable adapter is required. Never show "advertising as
MuseGadgetXXXXXX".

Unknowns to settle only on hardware, in order: (1) BLE scanner sees connectable
advertisement with service UUID `7fdd3d1c-38ea-46cf-8b46-314ecf5f240c`, what
name, any scan-response/manufacturer data; (2) Muse app lists it despite the
name/flag gap; (3) connect, MTU, RX/TX, full pairing incl. provision write size.
