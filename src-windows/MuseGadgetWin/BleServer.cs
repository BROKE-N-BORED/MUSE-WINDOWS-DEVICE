using System.Runtime.InteropServices.WindowsRuntime;
using Windows.Devices.Bluetooth;
using Windows.Devices.Bluetooth.Advertisement;
using Windows.Devices.Bluetooth.GenericAttributeProfile;
using Windows.Storage.Streams;
using MuseGadget.Core;

namespace MuseGadgetWin;

/// <summary>Windows BLE peripheral — the former BleHelper merged INTO the
/// app (one exe total). Uses the documented WinRT GATT server APIs
/// (GattServiceProvider) to advertise the Muse setup service and serve its
/// RX/TX characteristics. Known WinRT limits, same as the helper had:
///  * the radio must report BluetoothAdapter.IsPeripheralRoleSupported
///  * WinRT GATT server has no API to force-disconnect a central, so
///    Disconnect() is answered honestly as unsupported
///  * ATT MTU is negotiated by Windows (up to 517); chunking (packets of
///    at most 160 B) makes the exact MTU non-critical.</summary>
public sealed class BleServer : IBleTransport
{
    public static readonly Guid ServiceUuid = Guid.Parse("7fdd3d1c-38ea-46cf-8b46-314ecf5f240c");
    public static readonly Guid RxUuid = Guid.Parse("4d593029-28a2-4a6e-a1f0-3c2d5e8f9b01");
    public static readonly Guid TxUuid = Guid.Parse("d75dc4ca-7b2b-4e9c-8f0a-1d2e3f4a5b6c");

    private GattServiceProvider? _provider;
    private GattLocalCharacteristic? _tx;
    private BluetoothLEAdvertisementPublisher? _publisher;
    private readonly object _sendLock = new();

    public int Mtu => BleFraming.MaxPacketBytes + 3; // assumed, as in the Python bridge
    public event Action<byte[]>? PacketWritten;
    public event Action? CentralDisconnected;
    public event Action<string>? Log;

    public async Task StartAsync(string localName)
    {
        var adapter = await BluetoothAdapter.GetDefaultAsync();
        if (adapter == null) throw new InvalidOperationException("no Bluetooth adapter found");
        if (!adapter.IsPeripheralRoleSupported)
        {
            Log?.Invoke("peripheral_role_supported: false — this Bluetooth adapter cannot advertise, so this laptop cannot pair this way.");
            throw new InvalidOperationException("Bluetooth peripheral role is not supported on this adapter");
        }

        var result = await GattServiceProvider.CreateAsync(ServiceUuid);
        if (result.Error != BluetoothError.Success)
            throw new InvalidOperationException("GATT service create failed: " + result.Error);
        _provider = result.ServiceProvider;

        var rxParams = new GattLocalCharacteristicParameters
        {
            CharacteristicProperties = GattCharacteristicProperties.Write |
                                       GattCharacteristicProperties.WriteWithoutResponse,
            WriteProtectionLevel = GattProtectionLevel.Plain,
        };
        var rxResult = await _provider.Service.CreateCharacteristicAsync(RxUuid, rxParams);
        if (rxResult.Error != BluetoothError.Success)
            throw new InvalidOperationException("RX characteristic failed: " + rxResult.Error);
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
                    PacketWritten?.Invoke(bytes);
                    // Respond to ordinary (unprepared) writes. A prepared
                    // (queued) write must not be answered individually —
                    // Respond() throws for those, so let it.
                    try { request.Respond(); } catch { }
                }
            }
            finally { deferral.Complete(); }
        };

        var txParams = new GattLocalCharacteristicParameters
        {
            CharacteristicProperties = GattCharacteristicProperties.Notify |
                                       GattCharacteristicProperties.Read,
            ReadProtectionLevel = GattProtectionLevel.Plain,
        };
        var txResult = await _provider.Service.CreateCharacteristicAsync(TxUuid, txParams);
        if (txResult.Error != BluetoothError.Success)
            throw new InvalidOperationException("TX characteristic failed: " + txResult.Error);
        _tx = txResult.Characteristic;
        _tx.SubscribedClientsChanged += (sender, args) =>
            Log?.Invoke($"Bluetooth: {sender.SubscribedClients.Count} phone(s) subscribed");

        // Advertisement: the 19041 .NET projection exposes no Advertisement
        // settings property on GattServiceProvider (compiler-verified), so
        // the provider advertises its GATT service itself, and a companion
        // BluetoothLEAdvertisementPublisher carries the local name +
        // service UUID + manufacturer data (company 0xFFFF, one byte 0x00
        // = "not paired" flag, matching the Linux advertisement).
        var writer = new DataWriter();
        writer.WriteByte(0);
        var advertisement = new BluetoothLEAdvertisement
        {
            LocalName = localName,
        };
        advertisement.ServiceUuids.Add(ServiceUuid);
        advertisement.ManufacturerData.Add(
            new BluetoothLEManufacturerData(0xFFFF, writer.DetachBuffer()));
        _publisher = new BluetoothLEAdvertisementPublisher(advertisement);
        _publisher.Start();
        _provider.StartAdvertising(new GattServiceProviderAdvertisingParameters
        {
            IsDiscoverable = true,
            IsConnectable = true,
        });
        Log?.Invoke($"Bluetooth: advertising as {localName}");
    }

    public void SendPackets(List<byte[]> packets)
    {
        lock (_sendLock)
        {
            for (int i = 0; i < packets.Count; i++)
            {
                if (i > 0) Thread.Sleep(50); // CHUNK_STAGGER_S from ble_framing
                if (_tx == null) return;
                var bytes = packets[i];
                foreach (var client in _tx.SubscribedClients)
                    _tx.NotifyValueAsync(bytes.AsBuffer(), client).AsTask().Wait();
            }
        }
    }

    public void Disconnect(double delaySeconds)
    {
        // No WinRT GATT-server API can drop a central. Say so in the log
        // instead of pretending (the pairing layer treats a failed record
        // the same way after its own timeout).
        Log?.Invoke("Bluetooth: disconnect requested — Windows cannot force-disconnect a phone; the session times out on its own.");
    }

    public void Stop()
    {
        try { _publisher?.Stop(); } catch { }
        try { _provider?.StopAdvertising(); } catch { }
        _publisher = null; _provider = null; _tx = null;
    }
}
