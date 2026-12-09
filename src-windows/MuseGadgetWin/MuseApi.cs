using System.Net.Http.Headers;
using System.Text.Json.Nodes;
using MuseGadget.Core;

namespace MuseGadgetWin;

/// <summary>Muse device API client — port of muse_api.py.
/// GET {api_root}/fetch_vms with the device access token; used to verify
/// provisioned tokens BEFORE saving them.</summary>
public static class MuseApi
{
    public const string ApiBase = "https://api.muse.ai";
    public static readonly TimeSpan FetchTimeout = TimeSpan.FromSeconds(15);

    public static string ApiRoot(string apiUrlV2 = "") =>
        (ServerHosts.ApiAllowed(apiUrlV2) && apiUrlV2.Length > 0 ? apiUrlV2 : ApiBase).TrimEnd('/');

    public static async Task<(List<JsonObject> Vms, int? Status)> FetchVmsWithStatusAsync(
        string accessToken, string? root = null, CancellationToken ct = default)
    {
        root ??= ApiRoot();
        using var http = new HttpClient { Timeout = FetchTimeout };
        using var req = new HttpRequestMessage(HttpMethod.Get, root + "/fetch_vms");
        req.Headers.Authorization = new AuthenticationHeaderValue("Bearer", accessToken);
        req.Headers.Add("X-API-Version", "1.0.0");
        req.Headers.Add("User-Agent", $"musegadget-win/{AppVersion.Value} (Windows NT) dotnet");
        try
        {
            using var resp = await http.SendAsync(req, ct);
            var status = (int)resp.StatusCode;
            if (!resp.IsSuccessStatusCode) return (new(), status);
            var data = JsonNode.Parse(await resp.Content.ReadAsStringAsync(ct)) as JsonObject;
            if (data == null || data["error_title"] != null || data["backend_error_code"] != null)
                return (new(), status);
            var vms = new List<JsonObject>();
            if (data["vm_list"] is JsonArray list)
                foreach (var entry in list)
                {
                    if (entry is not JsonObject e) continue;
                    var vmUrl = (string?)e["vm_ws_url"] ?? (string?)e["vm_url"];
                    var vmToken = (string?)e["vm_token"];
                    if (vmUrl == null || vmToken == null) continue;
                    vms.Add(new JsonObject
                    {
                        ["vm_url"] = vmUrl, ["vm_auth_token"] = vmToken,
                        ["vm_name"] = (string?)e["vm_name"] ?? "", ["vm_id"] = (string?)e["vm_id"] ?? "",
                        ["is_default"] = (bool?)e["default"] ?? false,
                    });
                }
            return (vms, status);
        }
        catch { return (new(), null); }
    }

    /// <summary>Verify tokens via fetch_vms, then save pairing.json through
    /// the pairing session's commit gate — port of pair_flow.verify_and_save.</summary>
    public static void VerifyAndSave(Credentials creds, Func<Func<bool>, bool> commit,
        string? sdkToken, string? nodeId)
    {
        var apiUrl = creds.ApiUrl.StartsWith("https://") ? creds.ApiUrl : "";
        var apiUrlV2 = creds.ApiUrlV2.StartsWith("https://") ? creds.ApiUrlV2 : "";
        var (vms, _) = FetchVmsWithStatusAsync(creds.AccessToken, ApiRoot(apiUrlV2))
            .GetAwaiter().GetResult();
        if (vms.Count == 0) throw new ProvisionFailed("auth_failed");
        var record = new JsonObject
        {
            ["access_token"] = creds.AccessToken, ["refresh_token"] = creds.RefreshToken,
            ["token_type"] = "device", ["username"] = creds.Username,
            ["api_url"] = apiUrl, ["api_url_v2"] = apiUrlV2, ["noise_host"] = creds.NoiseHost,
            ["access_token_saved_at"] = DateTimeOffset.UtcNow.ToUnixTimeSeconds(),
            ["sdk_token_hint"] = sdkToken != null && sdkToken.Length >= 12 ? sdkToken[..12] : "none",
        };
        if (creds.PreferredVmId.Length > 0) record["preferred_vm_id"] = creds.PreferredVmId;
        if (nodeId != null) record["node_id"] = nodeId;
        if (!commit(() => { DeviceState.SavePairing(record); return true; }))
            throw new ProvisionFailed("error_storage");
    }
}

public static class AppVersion
{
    public const string Value = "0.2.0";
}
