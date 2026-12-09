using System.Diagnostics;

namespace MuseGadgetWin;

/// <summary>Self-install on first double-click — this single exe IS the
/// setup (it is named MuseGadgetSetup.exe in the Release):
/// if it is not running from %LocalAppData%\Programs\MuseGadgetWin, it
/// copies itself there (as MuseGadgetWin.exe), creates Desktop + Start
/// Menu shortcuts, then relaunches from the installed location.
/// Pairing state (%ProgramData%\MuseGadgetWin) is never touched here.</summary>
public static class SelfInstaller
{
    public static string InstallDir => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "Programs", "MuseGadgetWin");
    public static string InstalledExe => Path.Combine(InstallDir, "MuseGadgetWin.exe");
    public const string AppDisplayName = "Muse Gadget for Windows";

    public static string CurrentExe =>
        Environment.ProcessPath ?? Application.ExecutablePath;

    public static bool IsInstalledLocation =>
        string.Equals(Path.GetFullPath(CurrentExe), Path.GetFullPath(InstalledExe),
            StringComparison.OrdinalIgnoreCase);

    /// <summary>Returns true when this process should exit (it relaunched
    /// from the installed location after copying itself there).</summary>
    public static bool EnsureInstalled()
    {
        if (IsInstalledLocation) return false;
        Directory.CreateDirectory(InstallDir);
        // Copy self. The single-file exe is the whole program; if a copy
        // is already installed and identical, skip the copy.
        bool needCopy = true;
        if (File.Exists(InstalledExe))
        {
            try { needCopy = new FileInfo(InstalledExe).Length != new FileInfo(CurrentExe).Length; }
            catch { needCopy = true; }
        }
        if (needCopy) File.Copy(CurrentExe, InstalledExe, overwrite: true);
        CreateShortcuts();
        Process.Start(new ProcessStartInfo(InstalledExe)
        { UseShellExecute = true, WorkingDirectory = InstallDir });
        return true;
    }

    public static void CreateShortcuts()
    {
        var desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
        CreateShortcut(Path.Combine(desktop, "Muse Gadget for Windows.lnk"), InstalledExe,
            "Pair this laptop with the Muse app");
        var startMenu = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
            @"Microsoft\Windows\Start Menu\Programs");
        Directory.CreateDirectory(startMenu);
        CreateShortcut(Path.Combine(startMenu, "Muse Gadget for Windows.lnk"), InstalledExe,
            "Pair this laptop with the Muse app");
        CreateShortcut(Path.Combine(startMenu, "Remove Muse Gadget.lnk"), InstalledExe,
            "Remove Muse Gadget for Windows (pairing state is kept)", "--uninstall");
    }

    public static string StartupShortcut => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.Startup),
        "Muse Gadget for Windows.lnk");

    public static bool AutoStartEnabled => File.Exists(StartupShortcut);

    public static void SetAutoStart(bool enabled)
    {
        if (enabled) CreateShortcut(StartupShortcut, InstalledExe, "Start Muse Gadget for Windows at sign-in");
        else if (File.Exists(StartupShortcut)) File.Delete(StartupShortcut);
    }

    private static void CreateShortcut(string path, string target, string description, string arguments = "")
    {
        // WScript.Shell COM, late-bound — no interop assembly needed.
        var shellType = Type.GetTypeFromProgID("WScript.Shell");
        if (shellType == null) return;
        dynamic shell = Activator.CreateInstance(shellType)!;
        dynamic shortcut = shell.CreateShortcut(path);
        shortcut.TargetPath = target;
        shortcut.Arguments = arguments;
        shortcut.WorkingDirectory = Path.GetDirectoryName(target);
        shortcut.Description = description;
        shortcut.IconLocation = target + ",0";
        shortcut.Save();
    }

    private static void DeleteShortcut(string path)
    {
        try { if (File.Exists(path)) File.Delete(path); } catch { }
    }

    /// <summary>--uninstall: remove shortcuts + auto-start, then delete the
    /// program folder via a detached delayed command (an exe cannot delete
    /// itself while running). Pairing state is KEPT, as in the Inno build.</summary>
    public static void Uninstall()
    {
        var desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
        DeleteShortcut(Path.Combine(desktop, "Muse Gadget for Windows.lnk"));
        var startMenu = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
            @"Microsoft\Windows\Start Menu\Programs");
        DeleteShortcut(Path.Combine(startMenu, "Muse Gadget for Windows.lnk"));
        DeleteShortcut(Path.Combine(startMenu, "Remove Muse Gadget.lnk"));
        SetAutoStart(false);
        var cmd = $"/c timeout /t 2 /nobreak >nul & rmdir /s /q \"{InstallDir}\"";
        Process.Start(new ProcessStartInfo("cmd.exe", cmd)
        { UseShellExecute = false, CreateNoWindow = true, WindowStyle = ProcessWindowStyle.Hidden });
    }
}
