using MuseGadget.Core;

namespace MuseGadgetWin;

/// <summary>One simple window — same words/behaviour as the Python GUI:
/// ownership/security warning, token paste box, Pair button, plain-English
/// status log.</summary>
public sealed class MainForm : Form
{
    private readonly TextBox _token = new() { UseSystemPasswordChar = true, Dock = DockStyle.Fill };
    private readonly TextBox _log = new()
    { Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Vertical, Dock = DockStyle.Fill };
    private readonly Button _pairButton = new()
    { Text = "Pair — open the 10-minute pairing window", Dock = DockStyle.Fill, Height = 36 };
    private readonly Label _info = new() { Dock = DockStyle.Top, AutoSize = true, Padding = new Padding(12, 6, 12, 6) };
    private readonly CheckBox _autoStart = new() { Text = "Start automatically when I sign in", Dock = DockStyle.Top, AutoSize = true, Padding = new Padding(12, 0, 12, 0) };

    public MainForm()
    {
        Text = $"Muse Gadget for Windows  v{AppVersion.Value}";
        ClientSize = new Size(560, 560);
        MinimumSize = new Size(500, 480);

        var warning = new Label
        {
            Dock = DockStyle.Top, AutoSize = true, Padding = new Padding(12, 12, 12, 6),
            MaximumSize = new Size(536, 0),
            Text =
                "WHOSE MUSE: This laptop pairs ONLY to the Muse account that created " +
                "the SDK token pasted below. Use a token from THIS laptop owner's own " +
                "gadgets.muse.ai account (Fauve's) — never someone else's token, or this " +
                "laptop will pair to their Muse instead. Downloading this program from " +
                "GitHub does not link this laptop to anyone's Muse or GitHub account; " +
                "the token you paste is the only thing that decides whose Muse it pairs to.\r\n\r\n" +
                "WARNING: pairing this laptop gives Muse the SAME access as the Windows " +
                "account signed in here — it can run commands and read/write files as that " +
                "account. If this account is an administrator, Muse gets administrator " +
                "access too. Only pair it with a Muse account you trust, on a network " +
                "you trust. Community pairing cannot stop an active man-in-the-middle; " +
                "pair at home, not on public Wi-Fi.",
        };

        var ident = Identity.LoadOrCreate();
        _info.Text = $"Device name:  {ident.BleName}\r\nNode ID:  {ident.NodeId}\r\n" +
                     $"Paired:  {(DeviceState.LoadJson(DeviceState.PairingFile) != null ? "yes" : "no")}";

        var tokenLabel = new Label
        {
            Dock = DockStyle.Top, AutoSize = true, Padding = new Padding(12, 6, 12, 0),
            MaximumSize = new Size(536, 0),
            Text = "SDK token — from the laptop owner's OWN Muse account at gadgets.muse.ai > Account > SDK tokens. " +
                   "This pairs to the Muse account that created the SDK token you paste. Paste here; it stays on this laptop:",
        };
        var tokenRow = new TableLayoutPanel { Dock = DockStyle.Top, ColumnCount = 1, Height = 30, Padding = new Padding(12, 4, 12, 0) };
        tokenRow.Controls.Add(_token);
        var saveButton = new Button { Text = "Save token on this laptop", AutoSize = true, Margin = new Padding(12, 4, 0, 0) };
        saveButton.Click += (_, _) => SaveToken();
        var pairRow = new Panel { Dock = DockStyle.Top, Height = 48, Padding = new Padding(12, 8, 12, 4) };
        pairRow.Controls.Add(_pairButton);
        _pairButton.Click += async (_, _) => await StartPairAsync();
        var hint = new Label
        {
            Dock = DockStyle.Top, AutoSize = true, Padding = new Padding(12, 0, 12, 6),
            MaximumSize = new Size(536, 0),
            Text = "Then, on the phone with the Muse app: turn on Settings > Devices > " +
                   "Developer mode (Allow community devices), tap + Add Device, and choose " +
                   "the device name above.",
        };
        var logPanel = new Panel { Dock = DockStyle.Fill, Padding = new Padding(12, 6, 12, 12) };
        logPanel.Controls.Add(_log);

        _autoStart.Checked = SelfInstaller.AutoStartEnabled;
        _autoStart.CheckedChanged += (_, _) => SelfInstaller.SetAutoStart(_autoStart.Checked);

        Controls.Add(logPanel);
        Controls.Add(hint);
        Controls.Add(pairRow);
        Controls.Add(saveButton);
        Controls.Add(tokenRow);
        Controls.Add(tokenLabel);
        Controls.Add(_autoStart);
        Controls.Add(_info);
        Controls.Add(warning);

        Say("Ready. Note: BLE pairing is being tested on this laptop for the first time — the log here will say plainly whether it worked.");
        Say("After pairing, the always-on Muse link (Noise) is not ported yet — see README. The app will show this honestly, not pretend.");
    }

    public void Say(string text)
    {
        if (InvokeRequired) { BeginInvoke(() => Say(text)); return; }
        _log.AppendText(text + "\r\n");
    }

    private void SaveToken()
    {
        try
        {
            DeviceState.SaveSdkToken(_token.Text.Trim());
            Say("Token saved on this laptop (it is never shown again).");
        }
        catch (Exception ex)
        {
            MessageBox.Show(ex.Message, "Token problem", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }

    private async Task StartPairAsync()
    {
        if (_token.Text.Trim().Length > 0) SaveToken();
        _pairButton.Enabled = false;
        try
        {
            var transport = new BleServer();
            var result = await PairFlow.PairAsync(transport,
                onOpen: w => Say($"Pairing is OPEN for {w.TimeoutS / 60} minutes — find {w.BleName} in the Muse app now."),
                log: Say);
            Say(result.Outcome switch
            {
                PairOutcome.Paired => "Pairing finished: paired",
                PairOutcome.AlreadyPaired => "Pairing finished: already paired — this laptop is already paired. Pair again only after unpairing.",
                PairOutcome.InvalidSdkToken => $"Pairing finished: invalid SDK token ({result.SdkTokenProblem})",
                _ => "Pairing finished: the 10-minute window closed with no pairing. Click Pair to try again.",
            });
            var ident = Identity.LoadOrCreate();
            _info.Text = $"Device name:  {ident.BleName}\r\nNode ID:  {ident.NodeId}\r\n" +
                         $"Paired:  {(DeviceState.LoadJson(DeviceState.PairingFile) != null ? "yes" : "no")}";
        }
        catch (Exception ex)
        {
            Say($"Pairing could not start: {ex.GetType().Name}: {ex.Message}");
        }
        finally
        {
            _pairButton.Enabled = true;
        }
    }
}
