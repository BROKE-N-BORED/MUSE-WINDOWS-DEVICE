using System.Diagnostics;
using System.Net.Sockets;
using System.Text.Json.Nodes;

namespace MuseGadgetWin;

/// <summary>Port of network_win.py: online = TCP 443 to api.muse.ai; the one
/// wifi_scan entry is the current connection (the laptop is already online
/// and ignores the Wi-Fi fields provision_v2 sends back).</summary>
public sealed class NetworkInfo : INetworkInfo
{
    public bool IsOnline()
    {
        try
        {
            using var tcp = new TcpClient();
            var task = tcp.ConnectAsync("api.muse.ai", 443);
            return task.Wait(TimeSpan.FromSeconds(5)) && tcp.Connected;
        }
        catch { return false; }
    }

    public string? ActiveWifiSsid()
    {
        try
        {
            var psi = new ProcessStartInfo("netsh", "wlan show interfaces")
            { RedirectStandardOutput = true, UseShellExecute = false, CreateNoWindow = true };
            using var p = Process.Start(psi);
            if (p == null) return null;
            var output = p.StandardOutput.ReadToEnd();
            p.WaitForExit(5000);
            foreach (var line in output.Split('\n'))
            {
                var idx = line.IndexOf(':');
                if (idx < 0) continue;
                if (line[..idx].Trim().Equals("ssid", StringComparison.OrdinalIgnoreCase))
                {
                    var value = line[(idx + 1)..].Trim();
                    if (value.Length > 0) return value;
                }
            }
        }
        catch { }
        return null;
    }

    public JsonObject CurrentConnectionEntry() => new()
    {
        ["ssid"] = ActiveWifiSsid() ?? "Use current connection",
        ["rssi"] = -40, ["secure"] = false,
    };
}
