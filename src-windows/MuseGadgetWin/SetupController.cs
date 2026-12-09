using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using MuseGadget.Core;

namespace MuseGadgetWin;

/// <summary>BLE setup commands — port of ble_setup.py. Sensitive actions
/// only inside encrypted records, and only after pairing_client_finished.</summary>
public interface IBleTransport
{
    int Mtu { get; }
    void SendPackets(List<byte[]> packets);
    void Disconnect(double delaySeconds);
    event Action<byte[]>? PacketWritten;
    event Action? CentralDisconnected;
}

public interface INetworkInfo
{
    bool IsOnline();
    JsonObject CurrentConnectionEntry();
}

public sealed record Credentials(string AccessToken, string RefreshToken, string Username,
    string ApiUrl, string ApiUrlV2, string NoiseHost, string PreferredVmId);

public sealed class ProvisionFailed : Exception
{
    public string Status { get; }
    public ProvisionFailed(string status) : base(status) => Status = status;
}

public sealed class SetupController
{
    private static readonly HashSet<string> Sensitive = new()
    { "provision", "provision_v2", "wifi_scan", "ota", "device.ota", "unpair", "set_wifi", "set_auth" };

    private readonly PairingSession _pairing;
    private readonly Identity _identity;
    private readonly string _version;
    private readonly IBleTransport _transport;
    private readonly INetworkInfo _network;
    private readonly Action<Credentials, Func<Func<bool>, bool>> _provision;
    private readonly Action _onComplete;
    private readonly ChunkAssembler _assembler = new();
    private readonly object _txLock = new();
    private readonly object _stateLock = new();
    private bool _plaintextBlocked, _provisioning;

    public SetupController(PairingSession pairing, Identity identity, string version,
        IBleTransport transport, INetworkInfo network,
        Action<Credentials, Func<Func<bool>, bool>> provision, Action onComplete)
    {
        _pairing = pairing; _identity = identity; _version = version;
        _transport = transport; _network = network; _provision = provision; _onComplete = onComplete;
        _transport.PacketWritten += packet =>
        {
            var msg = _assembler.Feed(packet);
            if (msg != null) ThreadPool.QueueUserWorkItem(_ => HandleMessage(msg));
        };
        _transport.CentralDisconnected += () =>
        {
            _assembler.Reset();
            lock (_stateLock) _plaintextBlocked = false;
            _pairing.Reset();
        };
    }

    private static string Compact(JsonObject o) => o.ToJsonString();

    public void SendJson(JsonObject obj)
    {
        lock (_txLock)
            _transport.SendPackets(BleFraming.EncodeChunks(Encoding.UTF8.GetBytes(Compact(obj)), _transport.Mtu));
    }

    public void SendEncryptedJson(JsonObject obj, long generation = 0)
    {
        var env = _pairing.EncryptJson(Compact(obj), generation);
        if (env != null) SendJson(env);
    }

    public void SendStatus(string status, long generation = 0)
    {
        var env = _pairing.EncryptStatus(status, generation);
        if (env != null) SendJson(env);
        else SendJson(new JsonObject { ["type"] = "status", ["status"] = status });
    }

    public JsonObject DeviceInfo()
    {
        var info = new JsonObject
        {
            ["type"] = "device_info", ["node_id"] = _identity.SetupNodeId,
            ["version"] = _version, ["build_sha"] = "", ["network_ready"] = _network.IsOnline(),
        };
        foreach (var kv in _pairing.DeviceInfo()) info[kv.Key] = kv.Value?.DeepClone();
        return info;
    }

    public void HandleMessage(byte[] raw, bool decrypted = false)
    {
        JsonObject? command;
        try { command = JsonNode.Parse(Encoding.UTF8.GetString(raw)) as JsonObject; }
        catch { SendStatus("error_invalid_command"); return; }
        if (command == null) { SendStatus("error_invalid_command"); return; }
        var action = command["action"] is JsonValue v && v.TryGetValue<string>(out var a) ? a : "";
        bool plaintextBlocked;
        lock (_stateLock) plaintextBlocked = _plaintextBlocked;

        if (!decrypted && action == "pairing_client_hello") HandleHello(command);
        else if (!decrypted && action == "pairing_encrypted") HandleRecord(command);
        else if (action == "get_device_info") SendJson(DeviceInfo());
        else if (!decrypted && plaintextBlocked) { /* plaintext ignored after pairing started */ }
        else if (!decrypted && Sensitive.Contains(action)) SendStatus("error_encryption_required");
        else if (decrypted && action == "pairing_client_finished") HandleClientFinished(command);
        else if (decrypted && Sensitive.Contains(action) && !_pairing.Confirmed)
            SendStatus("error_pairing_confirm_required");
        else if (decrypted && action == "wifi_scan")
        {
            var networks = new JsonArray();
            if (_network.IsOnline()) networks.Add(_network.CurrentConnectionEntry());
            SendEncryptedJson(new JsonObject { ["type"] = "wifi_scan_result", ["networks"] = networks });
        }
        else if (decrypted && action == "provision_v2") HandleProvision(command);
        else SendStatus("error_unknown_action");
    }

    private void HandleHello(JsonObject command)
    {
        JsonObject ready;
        try { ready = _pairing.HandleHello(command); }
        catch (PairingError err) { SendStatus(err.Status); return; }
        lock (_stateLock) _plaintextBlocked = true;
        SendJson(ready);
    }

    private void HandleRecord(JsonObject envelope)
    {
        string plain;
        try { plain = _pairing.Decrypt(envelope); }
        catch (PairingError err) { SendStatus(err.Status); _transport.Disconnect(0.3); return; }
        HandleMessage(Encoding.UTF8.GetBytes(plain), decrypted: true);
    }

    private void HandleClientFinished(JsonObject command)
    {
        var gen = _pairing.HandleClientFinished(command);
        if (gen == 0) { SendStatus("error_pairing_decrypt"); _transport.Disconnect(0.3); return; }
        SendStatus("pairing_confirmed", gen);
    }

    private static string Text(JsonObject o, string key) =>
        o[key] is JsonValue v && v.TryGetValue<string>(out var s) ? s : "";

    public static string PreferredVm(JsonNode? value)
    {
        if (value is not JsonValue v || !v.TryGetValue<string>(out var s)) return "";
        if (s.Length == 0 || s.Length > 64) return "";
        return s.All(c => c >= '!' && c <= '~') ? s : "";
    }

    private void HandleProvision(JsonObject command)
    {
        if (command["ssid"] is not JsonValue || command["password"] is not JsonValue
            || Text(command, "access_token").Length == 0 || Text(command, "refresh_token").Length == 0
            || Text(command, "token_type") != "device")
        { SendStatus("error_missing_credentials"); return; }
        if (!ServerHosts.ApiAllowed(Text(command, "api_url")) || !ServerHosts.ApiAllowed(Text(command, "api_url_v2"))
            || !ServerHosts.NoiseAllowed(Text(command, "noise_host")))
        { SendStatus("error_invalid_host"); return; }

        long generation; string? refusal = null;
        lock (_stateLock)
        {
            if (_provisioning) { refusal = "error_operation_in_progress"; generation = 0; }
            else
            {
                generation = _pairing.MarkProvisioning();
                refusal = generation != 0 ? null : "error_pairing_confirm_required";
                _provisioning = generation != 0;
            }
        }
        if (refusal != null) { SendStatus(refusal); return; }
        var creds = new Credentials(Text(command, "access_token"), Text(command, "refresh_token"),
            Text(command, "username"), Text(command, "api_url"), Text(command, "api_url_v2"),
            Text(command, "noise_host"), PreferredVm(command["preferred_vm_id"]));
        var gen = generation;
        new Thread(() => RunProvision(creds, gen)) { IsBackground = true, Name = "provision" }.Start();
    }

    private void RunProvision(Credentials creds, long generation)
    {
        try
        {
            SendStatus("wifi_connecting", generation);
            if (!_network.IsOnline())
            {
                _pairing.ExtendProvisioning(generation);
                SendStatus("wifi_failed", generation);
                return;
            }
            SendStatus("wifi_connected", generation);
            try { _provision(creds, commit => _pairing.CommitProvisioning(generation, commit)); }
            catch (ProvisionFailed err) { SendStatus(err.Status, generation); return; }
            SendStatus("auth_ok", generation);
            _onComplete();
        }
        finally { lock (_stateLock) _provisioning = false; }
    }
}

public static class ServerHosts
{
    public static readonly string[] ApiUrls = { "https://api.muse.ai", "https://hatch-api.meta.ai" };
    public const string DefaultNoiseHost = "hatch.metaaivm.com";
    private static bool Custom => Environment.GetEnvironmentVariable("MUSEGADGET_CUSTOM_SERVER_HOSTS") == "1";
    public static bool ApiAllowed(string? url) =>
        string.IsNullOrEmpty(url) || (url != null && (Custom || ApiUrls.Contains(url)));
    public static bool NoiseAllowed(string? host) =>
        string.IsNullOrEmpty(host) || (host != null && (Custom || host == DefaultNoiseHost));
}
