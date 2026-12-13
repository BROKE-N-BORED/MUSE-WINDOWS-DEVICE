using System.Diagnostics;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using Microsoft.Win32;

namespace MuseGadgetWin;

/// <summary>The whole GUI. It does no gadget logic: it extracts the embedded
/// Python engine, saves the SDK token, launches
/// `pythonw.exe -I -m musegadget pair|run`, and shows that process's
/// stdout/stderr. Honest status throughout — if the engine payload is not in
/// this build, or the engine exits with an error, the headline says so.</summary>
public sealed class MainForm : Form
{
    private const string FullWarning =
        "WHOSE MUSE: This computer pairs ONLY to the Muse account that created " +
        "the SDK token pasted here. Use a token from THIS computer owner's own " +
        "gadgets.muse.ai account (Fauve's) — never someone else's token, or this " +
        "computer will pair to their Muse instead. Downloading this program does " +
        "not link this computer to anyone's Muse or GitHub account; the token you " +
        "paste is the only thing that decides whose Muse it pairs to.\r\n\r\n" +
        "WARNING: pairing gives that Muse the SAME access as the Windows account " +
        "signed in here — it can run commands and read/write files as that account, " +
        "including this program's own state folder. Do not run this program as " +
        "administrator: if you do, Muse gets administrator access too. " +
        "Only pair with a Muse account you trust, on a network you trust. " +
        "Community pairing cannot stop an active man-in-the-middle; pair at home, " +
        "not on public Wi-Fi.\r\n\r\n" +
        "BLUETOOTH, HONESTLY: Windows controls the Bluetooth name, so this computer " +
        "may appear in the Muse app under its Windows friendly name, not a " +
        "MuseGadget name. Pairing with the Muse app is unverified until it is " +
        "tested on this hardware. Windows cannot force-disconnect the phone, and " +
        "a Bluetooth adapter that supports peripheral role is required.";

    // ---- locations --------------------------------------------------------
    private static string LocalAppData =>
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
    public static string AppDir => Path.Combine(
        LocalAppData, "Programs", "MuseGadgetWin", "app-" + Program.Version);
    public static string StateDir => Path.Combine(LocalAppData, "MuseGadgetWin", "state");
    public static string CommandsDir => Path.Combine(LocalAppData, "MuseGadgetWin", "commands.d");
    private static string TokenPath => Path.Combine(StateDir, "sdk_token");
    private static string SocketPath => Path.Combine(LocalAppData, "MuseGadgetWin", "run", "musegadget.sock");
    private static string LogPath => Path.Combine(LocalAppData, "MuseGadgetWin", "logs", "musegadget.log");
    private static string Pythonw => Path.Combine(AppDir, "python", "pythonw.exe");
    private static string Marker => Path.Combine(AppDir, ".extract-complete");
    private static readonly object LogLock = new();
    // A real SDK token is mgst_ + base64url (engine config.py). Redact that
    // shape from EVERY log line, engine output included, pane and file alike.
    private static readonly Regex TokenShape = new(@"mgst_[A-Za-z0-9_-]{8,}", RegexOptions.Compiled);

    private readonly bool _autoStartLaunch;
    private Process? _engine;
    private string _engineMode = "";
    private bool _payloadReady;
    private bool _stopping;

    private readonly Label _headline = new()
    {
        Dock = DockStyle.Fill, AutoSize = false,
        Font = new Font("Segoe UI", 15f, FontStyle.Bold),
        TextAlign = ContentAlignment.MiddleLeft,
    };
    private readonly TextBox _token = new()
    {
        Dock = DockStyle.Fill, UseSystemPasswordChar = true,
        PlaceholderText = "Paste the SDK token here",
    };
    private readonly Button _saveToken = new() { Text = "Save token", AutoSize = true, Height = 36 };
    private readonly Button _pair = new()
    {
        Text = "Pair with the Muse app", Dock = DockStyle.Fill,
        Font = new Font("Segoe UI", 13f, FontStyle.Bold),
    };
    private readonly Button _run = new() { Text = "Start service", Dock = DockStyle.Fill };
    private readonly Button _stop = new() { Text = "Stop", Dock = DockStyle.Fill, Enabled = false };
    private readonly CheckBox _autoStart = new()
    { Text = "Start automatically when I sign in", AutoSize = true };
    private readonly TextBox _log = new()
    {
        Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Vertical,
        Dock = DockStyle.Fill, Font = new Font("Consolas", 9.5f),
    };

    public MainForm(bool autoStart = false)
    {
        _autoStartLaunch = autoStart;
        Text = $"Muse Gadget for Windows  v{Program.Version}";
        Font = new Font("Segoe UI", 11f);
        ClientSize = new Size(800, 680);
        MinimumSize = new Size(640, 540);

        var warning = new Label
        {
            Dock = DockStyle.Fill, AutoSize = false,
            Text = "Pairs only to the Muse account that made the token you paste " +
                   "(use the computer owner's own token). Pairing gives that Muse " +
                   "the same access as this Windows account.",
        };
        var warningButton = new Button { Text = "Read the full warning", AutoSize = true, Height = 36 };
        warningButton.Click += (_, _) => MessageBox.Show(FullWarning,
            "Before you pair — please read", MessageBoxButtons.OK, MessageBoxIcon.Warning);
        var warningRow = Row(2); warningRow.Controls.Add(warning, 0, 0);
        warningRow.Controls.Add(warningButton, 1, 0);

        var tokenLabel = new Label
        {
            Dock = DockStyle.Fill, AutoSize = false,
            Text = "SDK token — from the computer owner's OWN Muse account at " +
                   "gadgets.muse.ai > Account > SDK tokens. It stays on this " +
                   "computer and is never shown in the log:",
        };
        var tokenRow = Row(2); tokenRow.Controls.Add(_token, 0, 0);
        tokenRow.Controls.Add(_saveToken, 1, 0);
        _saveToken.Click += (_, _) => SaveToken();

        var buttons = new TableLayoutPanel
        { Dock = DockStyle.Fill, ColumnCount = 3, RowCount = 1, Margin = Padding.Empty };
        buttons.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 55));
        buttons.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 30));
        buttons.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 15));
        buttons.Controls.Add(_pair, 0, 0); buttons.Controls.Add(_run, 1, 0);
        buttons.Controls.Add(_stop, 2, 0);
        _pair.Click += (_, _) => StartEngine("pair");
        _run.Click += (_, _) => StartEngine("run");
        _stop.Click += (_, _) => StopEngine();

        _autoStart.Checked = AutoStartEnabled();
        _autoStart.CheckedChanged += (_, _) =>
        {
            try
            {
                SetAutoStart(_autoStart.Checked);
                Say(_autoStart.Checked
                    ? "Auto-start is ON — Muse Gadget will start when you sign in."
                    : "Auto-start is OFF.");
            }
            catch (Exception ex) { Say($"Auto-start could not be changed: {ex.Message}"); }
        };

        var root = new TableLayoutPanel
        { Dock = DockStyle.Fill, ColumnCount = 1, Padding = new Padding(20), Margin = Padding.Empty };
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 72));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 60));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 52));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 42));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 60));
        root.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 36));
        root.Controls.Add(_headline, 0, 0);
        root.Controls.Add(warningRow, 0, 1);
        root.Controls.Add(tokenLabel, 0, 2);
        root.Controls.Add(tokenRow, 0, 3);
        root.Controls.Add(buttons, 0, 4);
        root.Controls.Add(_log, 0, 5);
        root.Controls.Add(_autoStart, 0, 6);
        Controls.Add(root);

        Shown += async (_, _) => await InitialiseAsync();
        FormClosing += (_, _) => StopEngine(quiet: true);
    }

    private static TableLayoutPanel Row(int cols)
    {
        var p = new TableLayoutPanel
        { Dock = DockStyle.Fill, ColumnCount = cols, RowCount = 1, Margin = Padding.Empty };
        p.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        p.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        return p;
    }

    // ---- startup / payload ------------------------------------------------
    private async Task InitialiseAsync()
    {
        SetHeadline("Getting ready…");
        _pair.Enabled = _run.Enabled = false;
        try
        {
            Directory.CreateDirectory(StateDir);
            Directory.CreateDirectory(CommandsDir);
            _payloadReady = await Task.Run(EnsurePayload);
        }
        catch (Exception ex)
        {
            _payloadReady = false;
            Say($"Engine install failed: {ex.GetType().Name}: {ex.Message}");
        }
        if (!_payloadReady)
        {
            SetHeadline("The engine payload is missing from this build, so pairing " +
                        "and the service cannot run. This is a development build — " +
                        "use a release build that includes the engine.");
            Say("No embedded payload.zip (or it did not contain python\\pythonw.exe). " +
                "Nothing was faked: the buttons stay off.");
            return;
        }
        Say($"Engine ready: {AppDir}");
        Say($"Licence: {Path.Combine(AppDir, "LICENSE")} (Apache-2.0)");
        Say($"State folder: {StateDir}");
        Say($"Log file: {LogPath}");
        RefreshIdle();
        if (_autoStartLaunch && File.Exists(TokenPath)) StartEngine("run");
    }

    /// <summary>Extract embedded payload.zip once per payload, not just per
    /// version: the marker (written LAST, so a half-finished extract
    /// self-heals) holds the payload SHA-256, so a same-version rebuild
    /// never silently runs the old engine. Returns false (plainly, no throw)
    /// when this build has no payload -- an old extract is not claimed as
    /// this build's engine.</summary>
    private bool EnsurePayload()
    {
        using var stream = Assembly.GetExecutingAssembly()
            .GetManifestResourceStream("payload.zip");
        if (stream == null) return false;
        string hash = Convert.ToHexString(SHA256.HashData(stream)).ToLowerInvariant();
        stream.Position = 0;
        if (File.Exists(Pythonw) && File.Exists(Marker) &&
            File.ReadAllText(Marker).Contains(hash)) return true;

        string staging = AppDir + ".tmp-" + Environment.ProcessId;
        if (Directory.Exists(staging)) Directory.Delete(staging, recursive: true);
        Directory.CreateDirectory(staging);
        using (var zip = new ZipArchive(stream, ZipArchiveMode.Read))
            zip.ExtractToDirectory(staging);   // .NET 8 rejects paths escaping the folder
        if (!File.Exists(Path.Combine(staging, "python", "pythonw.exe")) ||
            !File.Exists(Path.Combine(staging, "LICENSE")))
        {
            Directory.Delete(staging, recursive: true);
            return false;
        }
        if (Directory.Exists(AppDir)) Directory.Delete(AppDir, recursive: true);
        Directory.CreateDirectory(Path.GetDirectoryName(AppDir)!);
        Directory.Move(staging, AppDir);
        File.WriteAllText(Marker, $"{Program.Version} {hash}");   // last
        return true;
    }

    // ---- token ------------------------------------------------------------
    private bool SaveToken()
    {
        string token = _token.Text.Trim();
        if (token.Length == 0) { SetHeadline("Paste the SDK token first, then click Save token."); return false; }
        try
        {
            Directory.CreateDirectory(StateDir);
            string tmp = TokenPath + ".tmp-" + Environment.ProcessId;
            File.WriteAllText(tmp, token + "\n", new UTF8Encoding(false));
            File.Move(tmp, TokenPath, overwrite: true);   // never a half-written token
            _token.Clear();   // token is never logged, shown, or kept on screen
            Say("SDK token saved on this computer (not shown in this log). " +
                "The engine checks its shape when pairing starts.");
            RefreshIdle();
            return true;
        }
        catch (Exception ex)
        {
            SetHeadline($"The token could not be saved: {ex.Message}");
            return false;   // caller must NOT start the engine on an old token
        }
    }

    // ---- engine process ---------------------------------------------------
    private void StartEngine(string mode)
    {
        if (_engine is { HasExited: false }) { Say($"The engine is already running ({_engineMode})."); return; }
        if (!_payloadReady) { SetHeadline("The engine payload is missing from this build."); return; }
        if (_token.Text.Trim().Length > 0 && !SaveToken()) return;
        if (!File.Exists(TokenPath))
        {
            SetHeadline("Paste the computer owner's SDK token and click Save token first.");
            return;
        }
        var psi = new ProcessStartInfo(Pythonw)
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8,
            WorkingDirectory = AppDir,
        };
        // -I implies -E, so PYTHONUTF8/PYTHONUNBUFFERED would be IGNORED:
        // unbuffered + UTF-8 must be command-line flags, or pythonw's piped
        // output sits in a buffer and the log looks dead.
        psi.ArgumentList.Add("-I");
        psi.ArgumentList.Add("-u");
        psi.ArgumentList.Add("-X");
        psi.ArgumentList.Add("utf8");
        psi.ArgumentList.Add("-m");
        psi.ArgumentList.Add("musegadget");
        psi.ArgumentList.Add(mode);
        psi.Environment["MUSEGADGET_STATE_DIR"] = StateDir;
        psi.Environment["MUSEGADGET_COMMANDS_DIR"] = CommandsDir;
        psi.Environment["MUSEGADGET_SOCKET"] = SocketPath;
        psi.Environment["MUSEGADGET_BLE_HELPER"] = Program.CurrentExe;
        // The saved file is the only token source: an inherited environment
        // token (or run-as) must never pair this PC to someone else.
        psi.Environment.Remove("MUSEGADGET_SDK_TOKEN");
        psi.Environment.Remove("MUSEGADGET_RUN_AS");
        Directory.CreateDirectory(Path.GetDirectoryName(SocketPath)!);

        try { _engine = Process.Start(psi); }
        catch (Exception ex)
        {
            SetHeadline($"The engine could not be started: {ex.Message}");
            Say($"Launch failed: {ex.GetType().Name}: {ex.Message}");
            return;
        }
        if (_engine == null) { SetHeadline("The engine could not be started."); return; }
        _engineMode = mode;
        _stopping = false;
        var proc = _engine;
        proc.OutputDataReceived += (_, e) => { if (e.Data != null) Say(e.Data); };
        proc.ErrorDataReceived += (_, e) => { if (e.Data != null) Say(e.Data); };
        proc.EnableRaisingEvents = true;
        proc.Exited += (_, _) => OnEngineExited(proc, mode);
        proc.BeginOutputReadLine();
        proc.BeginErrorReadLine();
        _pair.Enabled = _run.Enabled = false;
        _stop.Enabled = true;
        SetHeadline(mode == "pair"
            ? "Pairing is running — follow the log below, then add this computer in the Muse app."
            : "Service is running. The log below is the engine's own output.");
        Say($"Started engine: musegadget {mode}");
    }

    private void OnEngineExited(Process proc, string mode)
    {
        int code;
        try { code = proc.ExitCode; } catch { code = -1; }
        if (IsDisposed) return;
        BeginInvoke(() =>
        {
            if (ReferenceEquals(_engine, proc)) _engine = null;
            _stop.Enabled = false;
            Say($"Engine ({mode}) exited with code {code}.");
            if (mode == "pair" && code == 0 && !_stopping)
            {
                Say("Pairing finished cleanly — starting the service.");
                StartEngine("run");
                return;
            }
            _pair.Enabled = _run.Enabled = _payloadReady;
            SetHeadline(_stopping ? "Stopped."
                : code == 0 ? "Stopped cleanly."
                : $"The engine stopped with an error (exit code {code}). The log below says why.");
            _stopping = false;
        });
    }

    private void StopEngine(bool quiet = false)
    {
        var proc = _engine;
        if (proc is not { HasExited: false }) return;
        _stopping = true;
        if (!quiet) Say("Stopping the engine…");
        try { proc.Kill(entireProcessTree: true); } catch { }
    }

    // ---- auto-start (HKCU Run, per-user, no admin) ------------------------
    private const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run";
    private const string RunName = "MuseGadgetWin";

    private static bool AutoStartEnabled()
    {
        try
        {
            using var key = Registry.CurrentUser.OpenSubKey(RunKey);
            return key?.GetValue(RunName) != null;
        }
        catch { return false; }
    }

    private static void SetAutoStart(bool enabled)
    {
        using var key = Registry.CurrentUser.CreateSubKey(RunKey, writable: true);
        if (enabled) key.SetValue(RunName, $"\"{Program.CurrentExe}\" --autostart");
        else key.DeleteValue(RunName, throwOnMissingValue: false);
    }

    // ---- display ----------------------------------------------------------
    private void RefreshIdle()
    {
        _pair.Enabled = _run.Enabled = _payloadReady && _engine == null;
        SetHeadline(File.Exists(TokenPath)
            ? "Token saved. Click \"Pair with the Muse app\", or start the service if already paired."
            : "Paste the computer owner's SDK token, save it, then click Pair.");
    }

    private void SetHeadline(string text)
    {
        if (InvokeRequired) { BeginInvoke(() => SetHeadline(text)); return; }
        _headline.Text = text;
    }

    private void Say(string line)
    {
        line = TokenShape.Replace(line, "mgst_[redacted]");
        // Persistent log too: an auto-start failure must still be readable
        // after the window is gone. One 5 MB rotation, no unbounded growth.
        lock (LogLock)
        {
            try
            {
                Directory.CreateDirectory(Path.GetDirectoryName(LogPath)!);
                if (File.Exists(LogPath) && new FileInfo(LogPath).Length > 5_000_000)
                    File.Move(LogPath, LogPath + ".old", overwrite: true);
                File.AppendAllText(LogPath,
                    $"{DateTime.Now:yyyy-MM-dd HH:mm:ss} {line}{Environment.NewLine}");
            }
            catch { /* the pane below still shows it */ }
        }
        if (IsDisposed) return;
        if (InvokeRequired) { try { BeginInvoke(() => AppendPane(line)); } catch { } return; }
        AppendPane(line);
    }

    private void AppendPane(string line)
    {
        if (!IsDisposed) _log.AppendText(line + Environment.NewLine);
    }
}
