// BleHelper — Windows BLE peripheral for Muse Gadget (Windows port).
//
// Why this exists: Python has no BLE *peripheral* library (bleak is
// central-only). This tiny .NET helper uses the documented WinRT GATT
// server APIs (Windows.Devices.Bluetooth.GenericAttributeProfile) to
// advertise the Muse setup service and serve its RX/TX characteristics,
// and talks JSON lines to the Python app over stdin/stdout.
// See ../../SPEC.md section 6 for the design and the known WinRT limits:
//  * the radio must report BluetoothAdapter.IsPeripheralRoleSupported
//  * WinRT GATT server has no API to force-disconnect a central, so the
//    Python "disconnect" command is answered with an event, not an action
//  * ATT MTU is negotiated by Windows (up to 517); it cannot be pinned
//    the way BlueZ ExchangeMTU=256 is on Linux. Chunking (<=160 B
//    packets) makes the exact MTU non-critical.
//
// Protocol (one JSON object per line):
//   in : {"cmd":"start","local_name":"...","service_uuid":"...",
//         "rx_uuid":"...","tx_uuid":"..."}
//        {"cmd":"notify","data_b64":"..."}  {"cmd":"disconnect"}
//        {"cmd":"stop"}
//   out: {"event":"ready","peripheral_role_supported":true}
//        {"event":"write","data_b64":"..."} {"event":"subscribed"}
//        {"event":"error","message":"..."}
using System;
using System.IO;
using System.Runtime.InteropServices.WindowsRuntime;
using System.Text.Json;
using System.Threading.Tasks;
using Windows.Devices.Bluetooth;
using Windows.Devices.Bluetooth.Advertisement;
using Windows.Devices.Bluetooth.GenericAttributeProfile;
using Windows.Storage.Streams;

internal static class Program
{
    private static GattServiceProvider? _provider;
    private static GattLocalCharacteristic? _tx;
    private static readonly object OutLock = new();

    private static void Emit(object obj)
    {
        lock (OutLock)
        {
            Console.Out.WriteLine(JsonSerializer.Serialize(obj));
            Console.Out.Flush();
        }
    }

    private static async Task Main()
    {
        string? line;
        while ((line = Console.In.ReadLine()) != null)
        {
            JsonDocument doc;
            try { doc = JsonDocument.Parse(line); }
            catch { continue; }
            var root = doc.RootElement;
            var cmd = root.TryGetProperty("cmd", out var c) ? c.GetString() : "";
            try
            {
                switch (cmd)
                {
                    case "start":
                        await StartAsync(root);
                        break;
                    case "notify":
                        await NotifyAsync(root.GetProperty("data_b64").GetString() ?? "");
                        break;
                    case "disconnect":
                        // No WinRT GATT-server API can drop a central. The
                        // Python side treats a failed record the same way
                        // after its own timeout; say so honestly.
                        Emit(new { @event = "disconnect_unsupported" });
                        break;
                    case "stop":
                        _provider?.StopAdvertising();
                        return;
                }
            }
            catch (Exception ex)
            {
                Emit(new { @event = "error", message = ex.GetType().Name + ": " + ex.Message });
            }
        }
    }

    private static async Task StartAsync(JsonElement root)
    {
        var adapter = await BluetoothAdapter.GetDefaultAsync();
        if (adapter == null)
        {
            Emit(new { @event = "error", message = "no Bluetooth adapter found" });
            return;
        }
        if (!adapter.IsPeripheralRoleSupported)
        {
            Emit(new { @event = "ready", peripheral_role_supported = false });
            return;
        }

        var serviceUuid = Guid.Parse(root.GetProperty("service_uuid").GetString()!);
        var rxUuid = Guid.Parse(root.GetProperty("rx_uuid").GetString()!);
        var txUuid = Guid.Parse(root.GetProperty("tx_uuid").GetString()!);
        var localName = root.GetProperty("local_name").GetString() ?? "MuseGadget";

        var result = await GattServiceProvider.CreateAsync(serviceUuid);
        if (result.Error != BluetoothError.Success)
        {
            Emit(new { @event = "error", message = "GATT service create failed: " + result.Error });
            return;
        }
        _provider = result.ServiceProvider;

        // RX: the phone writes commands here.
        var rxParams = new GattLocalCharacteristicParameters
        {
            CharacteristicProperties = GattCharacteristicProperties.Write |
                                       GattCharacteristicProperties.WriteWithoutResponse,
            WriteProtectionLevel = GattProtectionLevel.Plain,
        };
        var rxResult = await _provider.Service.CreateCharacteristicAsync(rxUuid, rxParams);
        if (rxResult.Error != BluetoothError.Success)
        {
            Emit(new { @event = "error", message = "RX characteristic failed: " + rxResult.Error });
            return;
        }
        rxResult.Characteristic.WriteRequested += async (sender, args) =>
        {
            var deferral = args.GetDeferral();
            try
            {
                var request = await args.GetRequestAsync();
                if (request != null)
                {
                    var bytes = new byte[request.Value.Length];
                    DataReader.FromBuffer(request.Value).ReadBytes(bytes);
                    Emit(new { @event = "write", data_b64 = Convert.ToBase64String(bytes) });
                    if (request.State == GattWriteRequestState.Unprepared)
                        request.Respond();
                }
            }
            finally { deferral.Complete(); }
        };

        // TX: the device notifies responses here.
        var txParams = new GattLocalCharacteristicParameters
        {
            CharacteristicProperties = GattCharacteristicProperties.Notify |
                                       GattCharacteristicProperties.Read,
            ReadProtectionLevel = GattProtectionLevel.Plain,
        };
        var txResult = await _provider.Service.CreateCharacteristicAsync(txUuid, txParams);
        if (txResult.Error != BluetoothError.Success)
        {
            Emit(new { @event = "error", message = "TX characteristic failed: " + txResult.Error });
            return;
        }
        _tx = txResult.Characteristic;
        _tx.SubscribedClientsChanged += (sender, args) =>
            Emit(new { @event = "subscribed", clients = sender.SubscribedClients.Count });

        // Advertisement: local name + setup service UUID + manufacturer
        // data (company 0xFFFF, one byte 0x00 = "not paired" flag, matching
        // the Linux advertisement in ble_server.py).
        var adv = _provider.Advertisement;
        adv.LocalName = localName;
        adv.ServiceUuids.Add(serviceUuid);
        var writer = new DataWriter();
        writer.WriteByte(0);
        var mfr = new BluetoothLEManufacturerData(0xFFFF, writer.DetachBuffer());
        adv.ManufacturerData.Add(mfr);
        _provider.StartAdvertising(new GattServiceProviderAdvertisingParameters
        {
            IsDiscoverable = true,
            IsConnectable = true,
        });
        Emit(new { @event = "ready", peripheral_role_supported = true });
    }

    private static async Task NotifyAsync(string dataB64)
    {
        if (_tx == null) return;
        var bytes = Convert.FromBase64String(dataB64);
        foreach (var client in _tx.SubscribedClients)
            await _tx.NotifyValueAsync(bytes.AsBuffer(), client);
    }
}
