using MuseGadget.Core;

namespace MuseGadgetWin;

internal static class Program
{
    [STAThread]
    private static int Main(string[] args)
    {
        if (args.Contains("--selftest"))
        {
            var (ok, lines) = SelfTest.RunAll();
            var text = string.Join(Environment.NewLine, lines);
            Console.WriteLine(text);
            try { File.WriteAllText(Path.Combine(AppContext.BaseDirectory, "selftest-result.txt"), text); }
            catch { }
            return ok ? 0 : 1;
        }
        if (args.Contains("--uninstall"))
        {
            SelfInstaller.Uninstall();
            return 0;
        }

        ApplicationConfiguration.Initialize();

        // First double-click of the downloaded MuseGadgetSetup.exe:
        // install, then relaunch from the installed location and exit.
        // (--portable runs in place, for testing.)
        if (!args.Contains("--portable"))
        {
            try
            {
                if (SelfInstaller.EnsureInstalled()) return 0;
            }
            catch (Exception ex)
            {
                MessageBox.Show("Setup hit a problem: " + ex.Message +
                    "\r\n\r\nThe program will open anyway, in place.",
                    "Muse Gadget for Windows — setup", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
        }
        Application.Run(new MainForm());
        return 0;
    }
}
