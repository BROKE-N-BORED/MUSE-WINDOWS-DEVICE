using System.Runtime.InteropServices;
using System.Runtime.InteropServices.WindowsRuntime;
using System.Text;
using System.Text.Json;
using Windows.Devices.Bluetooth;
using Windows.Devices.Bluetooth.GenericAttributeProfile;
using Windows.Devices.Radios;
using Windows.Storage.Streams;

namespace MuseGadgetWin;

/// <summary>WinRT BLE peripheral helper — BLE only, no gadget logic.
/// The carbon-copy Python engine spawns `MuseGadgetWin.exe --ble-helper
/// &lt;local_name&gt;` and owns all pairing/framing/setup logic.
///
/// ONE advertiser: GattServiceProvider only. There is deliberately no
/// companion advertisement publisher: Windows reserves Flags / LocalName /
/// 128-bit service-UUID sections for the system, and a publisher carrying
/// them throws "Invalid advertisement payload" at Start() — that is exactly
/// what broke v0.2.3 (see ../../WINRT-BLE-NOTES.md). Consequences, stated
/// honestly in the log: Windows controls the advertised Bluetooth name (its
/// friendly name, not necessarily the requested local_name), there is no
/// manufacturer-data paired flag, and WinRT cannot force-disconnect a phone.
///
/// JSON lines protocol (one object per line, UTF-8):
///   stdout: {"event":"log","message":str}
///           {"event":"started"}                  only after the provider
///                                                reports Started (or
///                                                StartedWithoutAllAdvertisementData,
///                                                with a warning log line)
///           {"event":"write","data_b64":str,"mtu":int?}
///           {"event":"disconnect"}
///           {"event":"error","message":str}
///           {"event":"status","message":str}
///   stdin:  {"cmd":"notify","data_b64":str}
///           {"cmd":"disconnect"}   honest no-op (no WinRT API), local reset
///           {"cmd":"stop"}
///
/// stdout carries ONLY protocol lines. The SDK token never reaches this
/// process and nothing here logs payload contents.</summary>
public static class BleHelper
{
    public static readonly Guid ServiceUuid = Guid.Parse("7fdd3d1c-38ea-46cf-8b46-314ecf5f240c");
    public static readonly Guid RxUuid = Guid.Parse("4d593029-28a2-4a6e-a1f0-3c2d5e8f9b01");
    public static readonly Guid TxUuid = Guid.Parse("d75dc4ca-7b2b-4e9c-8f0a-1d2e3f4a5b6c");

    private static readonly object OutLock = new();
    private static StreamWriter? _out;

    private static GattServiceProvider? _provider;
    private static GattLocalCharacteristic? _tx;
    private static byte[] _lastTxValue = Array.Empty<byte>();
    private static bool _connected;
    private static readonly List<GattSession> HookedSessions = new();
    private static readonly object StateLock = new();

    // ---- protocol output -------------------------------------------------
    private static void Emit(object payload)
    {
        lock (OutLock)
        {
            _out?.WriteLine(JsonSerializer.Serialize(payload));
            _out?.Flush();
        }
    }
    private static void Log(string m) => Emit(new { @event = "log", message = m });
    private static void Status(string m) => Emit(new { @event = "status", message = m });
    private static void Error(string m) => Emit(new { @event = "error", message = m });

    public static async Task<int> RunAsync(string localName)
    {
        // GUI-subsystem exe: talk to the inherited pipe handles directly,
        // not Console (which may have no console attached).
        _out = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false));
        using var stdin = new StreamReader(Console.OpenStandardInput(), Encoding.UTF8);
        try
        {
            await StartAsync(localName);
        }
        catch (Exception ex)
        {
            Error($"{ex.GetType().Name}: {ex.Message}");
            StopProvider();
            return 1;
        }

        // Command loop until {"cmd":"stop"} or stdin closes (engine died).
        string? line;
        while ((line = await stdin.ReadLineAsync()) != null)
        {
            if (string.IsNullOrWhiteSpace(line)) continue;
            JsonDocument doc;
            try { doc = JsonDocument.Parse(line); }
            catch (Exception ex) { Status($"ignored malformed command line ({ex.GetType().Name})"); continue; }
            using (doc)
            {
                string cmd = doc.RootElement.ValueKind == JsonValueKind.Object &&
                             doc.RootElement.TryGetProperty("cmd", out var c) &&
                             c.ValueKind == JsonValueKind.String ? c.GetString() ?? "" : "";
                switch (cmd)
                {
                    case "notify":
                        string b64 = doc.RootElement.TryGetProperty("data_b64", out var d) &&
                                     d.ValueKind == JsonValueKind.String
                            ? d.GetString() ?? "" : "";
                        byte[] bytes;
                        try { bytes = Convert.FromBase64String(b64); }
                        catch { Error("notify: data_b64 is not valid base64; nothing sent"); break; }
                        await NotifyAsync(bytes);
                        break;
                    case "disconnect":
                        // Honest no-op: WinRT's GATT server has no API to drop
                        // a central. Deliberately do NOT clear _connected or
                        // the TX value: the phone is still connected, and
                        // clearing the flag would suppress the real
                        // disconnect event the engine needs to reset its
                        // pairing session when the phone does leave.
                        Status("disconnect requested: Windows cannot force-disconnect a phone " +
                               "(no WinRT API); nothing was dropped, the session ends on its own " +
                               "and that real disconnect will be reported");
                        break;
                    case "stop":
                        StopProvider();
                        Status("stopped");
                        return 0;
                    default:
                        Status($"ignored unknown command '{cmd}'");
                        break;
                }
            }
        }
        StopProvider();
        return 0;
    }

    private static async Task StartAsync(string localName)
    {
        Log($"Bluetooth helper starting; requested local name '{localName}' " +
            "(Windows controls the advertised name — the laptop may appear under " +
            "its Windows friendly name instead; pairing is unverified until tested on hardware)");

        var adapter = await BluetoothAdapter.GetDefaultAsync();
        if (adapter == null) throw new InvalidOperationException("no Bluetooth adapter found");
        await LogAdapterReportAsync(adapter);
        if (!adapter.IsPeripheralRoleSupported)
            throw new InvalidOperationException(
                "Bluetooth peripheral role is not supported on this adapter, so this " +
                "computer cannot advertise and cannot pair this way");

        var result = await GattServiceProvider.CreateAsync(ServiceUuid);
        if (result.Error != BluetoothError.Success)
            throw new InvalidOperationException("GATT service create failed: " + result.Error);
        _provider = result.ServiceProvider;

        // RX: phone writes to us.
        var rxResult = await _provider.Service.CreateCharacteristicAsync(RxUuid,
            new GattLocalCharacteristicParameters
            {
                CharacteristicProperties = GattCharacteristicProperties.Write |
                                           GattCharacteristicProperties.WriteWithoutResponse,
                WriteProtectionLevel = GattProtectionLevel.Plain,
            });
        if (rxResult.Error != BluetoothError.Success)
            throw new InvalidOperationException("RX characteristic failed: " + rxResult.Error);
        rxResult.Characteristic.WriteRequested += OnWriteRequested;

        // TX: we notify the phone; reads return the last notified value
        // (upstream BlueZ ReadValue behaviour). Every declared property gets
        // a handler — a missing handler completes requests with UnlikelyError.
        var txResult = await _provider.Service.CreateCharacteristicAsync(TxUuid,
            new GattLocalCharacteristicParameters
            {
                CharacteristicProperties = GattCharacteristicProperties.Notify |
                                           GattCharacteristicProperties.Read,
                ReadProtectionLevel = GattProtectionLevel.Plain,
            });
        if (txResult.Error != BluetoothError.Success)
            throw new InvalidOperationException("TX characteristic failed: " + txResult.Error);
        _tx = txResult.Characteristic;
        _tx.ReadRequested += OnReadRequested;
        _tx.SubscribedClientsChanged += OnSubscribedClientsChanged;

        // Subscribe BEFORE StartAdvertising; StartAdvertising returning is
        // not proof of being on air. "started" is emitted only on Started /
        // StartedWithoutAllAdvertisementData.
        var started = new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
        _provider.AdvertisementStatusChanged += (_, args) =>
        {
            Status($"advertisement status: {args.Status} (error: {args.Error})");
            switch (args.Status)
            {
                case GattServiceProviderAdvertisementStatus.Started:
                    started.TrySetResult("Started");
                    break;
                case GattServiceProviderAdvertisementStatus.StartedWithoutAllAdvertisementData:
                    Log("WARNING: advertising started WITHOUT all advertisement data — " +
                        "Windows could not fit everything (the 128-bit service UUID alone " +
                        "takes 18 of 31 bytes); the phone may not see the full advertisement");
                    started.TrySetResult("StartedWithoutAllAdvertisementData");
                    break;
                case GattServiceProviderAdvertisementStatus.Aborted:
                    if (!started.TrySetException(new InvalidOperationException(
                            $"advertising aborted by Windows (error: {args.Error})")))
                    {
                        // Aborted AFTER Started: nothing is on the air any
                        // more. Say so and exit, so the engine fails setup
                        // at once instead of waiting out its timeout on a
                        // dead advertisement. (Before Started, the exception
                        // above is the single error the engine gets.)
                        Error($"advertising aborted after starting (error: {args.Error}); helper exiting");
                        StopProvider();
                        Environment.Exit(1);
                    }
                    break;
            }
        };
        _provider.StartAdvertising(new GattServiceProviderAdvertisingParameters
        {
            IsDiscoverable = true,   // system adds friendly name
            IsConnectable = true,    // both true: system adds the service UUID
            // No ServiceData: not manufacturer data, no documented use upstream.
        });

        var finished = await Task.WhenAny(started.Task, Task.Delay(TimeSpan.FromSeconds(15)));
        if (finished != started.Task)
            throw new TimeoutException(
                "advertising did not report Started within 15 seconds; " +
                "not claiming to be on air");
        string how = await started.Task;   // rethrows Aborted
        Log($"Bluetooth: GATT service {ServiceUuid} advertising ({how}); " +
            "name on air is Windows-controlled");
        Emit(new { @event = "started" });
    }

    private static async Task LogAdapterReportAsync(BluetoothAdapter adapter)
    {
        var os = Environment.OSVersion.Version;
        Log("Bluetooth adapter report — what Windows says:");
        Log($"  os: {RuntimeInformation.OSDescription} (version {os}, build {os.Build})");
        Log($"  adapter device id: {adapter.DeviceId}");
        ulong addr = adapter.BluetoothAddress;
        Log("  adapter address: " + string.Join(":", Enumerable.Range(0, 6)
            .Select(i => ((addr >> (8 * (5 - i))) & 0xFF).ToString("X2"))));
        Log($"  low_energy_supported: {adapter.IsLowEnergySupported}");
        Log($"  central_role_supported: {adapter.IsCentralRoleSupported}");
        Log($"  peripheral_role_supported: {adapter.IsPeripheralRoleSupported}");
        try
        {
            var radios = await Radio.GetRadiosAsync();
            var bt = radios.FirstOrDefault(r => r.Kind == RadioKind.Bluetooth);
            Log(bt != null ? $"  radio: {bt.Name} — state: {bt.State}"
                           : "  radio: no Bluetooth radio in the Windows radio list");
        }
        catch (Exception ex)
        {
            Log($"  radio: state not reachable ({ex.GetType().Name}: {ex.Message})");
        }
    }

    // ---- GATT handlers ---------------------------------------------------
    private static async void OnWriteRequested(GattLocalCharacteristic sender,
                                               GattWriteRequestedEventArgs args)
    {
        var deferral = args.GetDeferral();
        try
        {
            HookSession(args.Session);
            var request = await args.GetRequestAsync();
            if (request == null) { Status("write request arrived but Windows gave no request object"); return; }
            var bytes = new byte[request.Value.Length];
            DataReader.FromBuffer(request.Value).ReadBytes(bytes);
            int mtu = 0;
            try { mtu = args.Session.MaxPduSize; } catch { }
            Log($"RX write: {bytes.Length} bytes, offset {request.Offset}, " +
                $"option {request.Option}, MTU (MaxPduSize) {(mtu > 0 ? mtu.ToString() : "unknown")}");
            if (request.Offset != 0)
                Log("WARNING: non-zero write offset (prepared/long write); WinRT " +
                    "behaviour here is undocumented — bytes forwarded as received, no reassembly invented");
            lock (StateLock) _connected = true;
            if (mtu > 0)
                Emit(new { @event = "write", data_b64 = Convert.ToBase64String(bytes), mtu });
            else
                Emit(new { @event = "write", data_b64 = Convert.ToBase64String(bytes) });
            if (request.Option == GattWriteOption.WriteWithResponse)
            {
                try { request.Respond(); }
                catch (Exception ex) { Status($"write Respond() failed: {ex.GetType().Name}: {ex.Message}"); }
            }
        }
        catch (Exception ex) { Error($"RX write handler: {ex.GetType().Name}: {ex.Message}"); }
        finally { deferral.Complete(); }
    }

    private static async void OnReadRequested(GattLocalCharacteristic sender,
                                              GattReadRequestedEventArgs args)
    {
        var deferral = args.GetDeferral();
        try
        {
            HookSession(args.Session);
            var request = await args.GetRequestAsync();
            if (request == null) return;
            byte[] value;
            lock (StateLock) value = _lastTxValue;
            int offset = (int)Math.Min(request.Offset, (uint)value.Length);
            int length = (int)Math.Min(request.Length, (uint)(value.Length - offset));
            var slice = new byte[length];
            Array.Copy(value, offset, slice, 0, length);
            Log($"TX read: offset {request.Offset}, asked {request.Length}, returning {length} of {value.Length} bytes");
            request.RespondWithValue(slice.AsBuffer());
        }
        catch (Exception ex) { Error($"TX read handler: {ex.GetType().Name}: {ex.Message}"); }
        finally { deferral.Complete(); }
    }

    private static void OnSubscribedClientsChanged(GattLocalCharacteristic sender, object args)
    {
        var clients = sender.SubscribedClients;
        foreach (var c in clients)
        {
            HookSession(c.Session);
            int mtu = 0; try { mtu = c.Session.MaxPduSize; } catch { }
            Status($"phone subscribed: max notification size {c.MaxNotificationSize} bytes, " +
                   $"MTU (MaxPduSize) {(mtu > 0 ? mtu.ToString() : "unknown")}");
        }
        bool was;
        lock (StateLock) { was = _connected; if (clients.Count > 0) _connected = true; }
        Status($"{clients.Count} phone(s) subscribed");
        if (clients.Count == 0 && was) EmitDisconnect();
    }

    private static void HookSession(GattSession? session)
    {
        if (session == null) return;
        lock (StateLock)
        {
            if (HookedSessions.Any(s => ReferenceEquals(s, session))) return;
            HookedSessions.Add(session);
        }
        session.MaxPduSizeChanged += (s, _) =>
            Status($"MTU changed: MaxPduSize is now {s.MaxPduSize}");
        session.SessionStatusChanged += (s, args) =>
        {
            Status($"session status: {args.Status} (error: {args.Error})");
            if (args.Status == GattSessionStatus.Closed) EmitDisconnect();
        };
    }

    private static void EmitDisconnect()
    {
        bool was;
        lock (StateLock) { was = _connected; _connected = false; }
        if (was) Emit(new { @event = "disconnect" });
    }

    private static async Task NotifyAsync(byte[] bytes)
    {
        if (_tx == null) { Error("notify: GATT service is not running"); return; }
        lock (StateLock) _lastTxValue = bytes;
        var clients = _tx.SubscribedClients;
        if (clients.Count == 0)
        {
            Status($"notify: {bytes.Length} bytes held as TX value, but no phone is subscribed — nothing was sent");
            return;
        }
        foreach (var client in clients)
        {
            // Windows truncates anything over MaxNotificationSize. Never send
            // oversize silently: refuse loudly. The engine chunks by the MTU
            // reported with each RX write and has no re-chunk path for this
            // error, so this firing means MTU and MaxNotificationSize
            // disagree -- a real hardware finding, logged with both sizes.
            if (bytes.Length > client.MaxNotificationSize)
            {
                Error($"notify refused: {bytes.Length} bytes exceeds this phone's max " +
                      $"notification size {client.MaxNotificationSize} (Windows would truncate it)");
                continue;
            }
            try
            {
                var result = await _tx.NotifyValueAsync(bytes.AsBuffer(), client);
                if (result.Status != GattCommunicationStatus.Success)
                    Error($"notify failed: {result.Status} ({bytes.Length} bytes)");
            }
            catch (Exception ex) { Error($"notify: {ex.GetType().Name}: {ex.Message}"); }
        }
    }

    private static void StopProvider()
    {
        try { _provider?.StopAdvertising(); } catch { }
        _provider = null;
        _tx = null;
    }
}
