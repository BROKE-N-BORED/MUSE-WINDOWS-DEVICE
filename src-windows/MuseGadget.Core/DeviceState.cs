using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace MuseGadget.Core;

/// <summary>Persistent device state — port of config.py + identity.py.
/// State dir: %ProgramData%\MuseGadgetWin (override MUSEGADGETWIN_STATE_DIR),
/// same folder the Python build used, so pairing state carries over.</summary>
public static class DeviceState
{
    public const string IdentityFile = "identity.json";
    public const string PairingFile = "pairing.json";
    public const string SdkTokenFile = "sdk_token";
    private static readonly Regex TokenRe = new(@"^mgst_[A-Za-z0-9_-]{43}$", RegexOptions.Compiled);
    private static readonly Regex MacRe = new(@"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$", RegexOptions.Compiled);

    public static string StateDir()
    {
        var env = Environment.GetEnvironmentVariable("MUSEGADGETWIN_STATE_DIR");
        if (!string.IsNullOrEmpty(env)) return env;
        var baseDir = Environment.GetEnvironmentVariable("ProgramData")
                      ?? Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData);
        if (string.IsNullOrEmpty(baseDir)) baseDir = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        return Path.Combine(baseDir, "MuseGadgetWin");
    }

    public static JsonObject? LoadJson(string name, string? dir = null)
    {
        try
        {
            var text = File.ReadAllText(Path.Combine(dir ?? StateDir(), name));
            return JsonNode.Parse(text) as JsonObject;
        }
        catch { return null; }
    }

    public static void SaveJson(string name, JsonObject data, string? dir = null)
    {
        var d = dir ?? StateDir();
        Directory.CreateDirectory(d);
        var path = Path.Combine(d, name);
        var tmp = path + ".tmp";
        File.WriteAllText(tmp, data.ToJsonString(new JsonSerializerOptions { WriteIndented = true }));
        File.Move(tmp, path, overwrite: true);
    }

    public static void SavePairing(JsonObject record, string? dir = null) => SaveJson(PairingFile, record, dir);

    public static string? SdkToken(string? dir = null)
    {
        var token = Environment.GetEnvironmentVariable("MUSEGADGET_SDK_TOKEN");
        if (string.IsNullOrEmpty(token))
        {
            try { token = File.ReadAllText(Path.Combine(dir ?? StateDir(), SdkTokenFile)); }
            catch { return null; }
        }
        token = token.Trim();
        if (token.Length == 0) return null;
        if (!TokenRe.IsMatch(token))
            throw new InvalidOperationException("the SDK token is not valid; copy it again from gadgets.muse.ai");
        return token;
    }

    public static void SaveSdkToken(string token, string? dir = null)
    {
        token = (token ?? "").Trim();
        if (!TokenRe.IsMatch(token))
            throw new InvalidOperationException("the SDK token is not valid; copy it again from gadgets.muse.ai");
        var d = dir ?? StateDir();
        Directory.CreateDirectory(d);
        File.WriteAllText(Path.Combine(d, SdkTokenFile), token);
    }

    public static string? PairingProblem(JsonObject? saved)
    {
        if (saved == null) return "Saved pairing lacks device tokens.";
        foreach (var k in new[] { "access_token", "refresh_token" })
            if (saved[k] is not JsonValue v || !v.TryGetValue<string>(out var s) || string.IsNullOrWhiteSpace(s))
                return "Saved pairing lacks device tokens.";
        return null;
    }
}

public sealed class Identity
{
    public string Mac { get; }
    public string? Paired { get; }
    public Identity(string mac, string? paired = null) { Mac = mac; Paired = paired; }

    public string Suffix => Mac.Replace(":", "")[^6..];
    public bool GadgetNodeIds =>
        (Environment.GetEnvironmentVariable("MUSEGADGET_GADGET_NODE_ID") ?? "1") == "1";
    public string SetupNodeId => (GadgetNodeIds ? "gadget-" : "homelink-") + Suffix;
    public string LegacyNodeId => "homelink-" + Suffix;
    public string NodeId => Paired ?? SetupNodeId;
    public string DeviceId => "hatch-link:" + Mac;
    public string BleName => "MuseGadget" + Suffix.ToUpperInvariant();

    public string PairedNodeId(JsonObject? pairing)
    {
        if (pairing?["node_id"] is JsonValue v && v.TryGetValue<string>(out var s)
            && Regex.IsMatch(s, @"^[a-z]+-[0-9a-f]{6}$")) return s;
        return LegacyNodeId;
    }

    public static string GenerateMac()
    {
        var octets = RandomNumberGenerator.GetBytes(6);
        octets[0] = (byte)((octets[0] & 0xFC) | 0x02); // unicast, locally administered
        return string.Join(":", octets.Select(b => b.ToString("x2")));
    }

    public static Identity LoadOrCreate(string? dir = null)
    {
        var stored = DeviceState.LoadJson(DeviceState.IdentityFile, dir);
        string? mac = stored?["mac"] is JsonValue v && v.TryGetValue<string>(out var s) ? s : null;
        Identity identity;
        if (mac != null && Regex.IsMatch(mac, @"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$"))
            identity = new Identity(mac);
        else
        {
            identity = new Identity(GenerateMac());
            DeviceState.SaveJson(DeviceState.IdentityFile,
                new JsonObject { ["mac"] = identity.Mac }, dir);
        }
        var pairing = DeviceState.LoadJson(DeviceState.PairingFile, dir);
        return pairing == null ? identity : new Identity(identity.Mac, identity.PairedNodeId(pairing));
    }
}
