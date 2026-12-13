using System.Reflection;

namespace MuseGadgetWin;

/// <summary>One exe, two modes:
///  * normal (double-click): WinForms GUI. Extracts the embedded Python
///    engine payload, saves the SDK token, launches the carbon-copy Python
///    engine (`pythonw.exe -I -m musegadget pair|run`) and shows its log.
///    ALL gadget logic lives in that Python engine; this C# is only the
///    Windows GUI + Bluetooth platform layer.
///  * `--ble-helper &lt;local_name&gt;`: headless WinRT GATT-server helper the
///    Python engine spawns, speaking JSON lines on stdin/stdout
///    (see BleHelper.cs and README-shell.md).
///  * `--autostart`: GUI, started by the HKCU Run key; starts the engine
///    service (`run`) on its own if payload + token are present.</summary>
internal static class Program
{
    public static string Version =>
        Assembly.GetExecutingAssembly().GetName().Version?.ToString(3) ?? "0.0.0";

    public static string CurrentExe =>
        Environment.ProcessPath ?? Application.ExecutablePath;

    [STAThread]
    private static int Main(string[] args)
    {
        if (args.Length >= 1 && args[0] == "--ble-helper")
        {
            string localName = args.Length >= 2 ? args[1] : "";
            // WinRT async work; no WinForms, no message loop needed.
            return BleHelper.RunAsync(localName).GetAwaiter().GetResult();
        }

        ApplicationConfiguration.Initialize();
        Application.Run(new MainForm(autoStart: args.Contains("--autostart")));
        return 0;
    }
}
