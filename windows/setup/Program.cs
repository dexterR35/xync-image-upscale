using System;
using System.Diagnostics;
using System.IO;
using System.Threading;
using System.Windows.Forms;

namespace Xync
{
    internal static class Program
    {
        [STAThread]
        static int Main(string[] args)
        {
            bool quiet = Array.IndexOf(args, "--quiet") >= 0;
            bool updating = args.Length == 1 && args[0].StartsWith("--app-update=", StringComparison.Ordinal);
            bool handedOff = false, installed = false;
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            try
            {
                var job = new Install();
                if (!updating) foreach (string arg in args)
                {
                    if (arg == "--video") job.Video = true;
                    else if (arg == "--cuda12") job.PreferCuda12 = true;
                    else if (arg == "--portable") job.Portable = true;
                    else if (arg == "--no-desktop") job.DesktopLink = false;
                    else if (arg == "--no-update-check") job.CheckOnStartup = false;
                    else if (arg.StartsWith("--dir=")) job.Root = Path.GetFullPath(arg.Substring(6));
                    else if (arg.StartsWith("--source-comfy=")) job.SourceComfy = Path.GetFullPath(arg.Substring(15));
                    else if (arg.StartsWith("--source-runtime=")) job.SourceRuntime = Path.GetFullPath(arg.Substring(17));
                    else if (arg != "--quiet") throw new ArgumentException("Unknown setup option " + arg);
                }
                if (job.Portable && (!quiet || !Array.Exists(args, a => a.StartsWith("--dir=")) ||
                    job.SourceComfy != null || job.SourceRuntime != null))
                    throw new ArgumentException("Portable setup requires --quiet and --dir, with no local sources.");
                bool first, launch = false;
                using (var guard = new Mutex(true, InstallScope.For(job.Root, job.Portable) + "Install", out first))
                {
                    if (!first) throw new InvalidOperationException("Xync setup is already running.");
                    if (updating)
                    {
                        UpdateDiagnostics.Log(Install.Existing, "Setup " + UpdateProof.Current + " checking the installed app and update.");
                        AppUpdate.Run(Install.Existing, Int32.Parse(args[0].Substring("--app-update=".Length)),
                            delegate { handedOff = true; });
                        installed = true;
                        launch = true;
                    }
                    else if (quiet)
                    {
                        job.Pc = Hardware.Check();
                        if (!job.Pc.Compatible) { Console.Error.WriteLine(job.Pc.Error); return 2; }
                        job.Progress = Console.WriteLine;
                        job.Run(CancellationToken.None);
                    }
                    else
                    {
                        using (var window = new Wizard(job))
                        {
                            Application.Run(window);
                            if (!window.Complete) return job.Pc != null && !job.Pc.Compatible ? 2 : 3;
                            launch = window.Launch;
                        }
                    }
                }
                if (launch) Process.Start(new ProcessStartInfo(job.Exe) { WorkingDirectory = Path.GetDirectoryName(job.Exe) });
                return 0;
            }
            catch (Exception ex)
            {
                if (updating)
                {
                    // Before the Apply signal the desktop owns the error dialog and can release the queue.
                    string phase = installed ? "Restart" : handedOff ? "Installation" : "Setup preflight";
                    string message = installed ? "The update was installed, but Xync could not restart. Check your security alerts before reopening Xync." :
                        ex is AppUpdate.Interrupted ? ex.Message : UpdateDiagnostics.FailureMessage(ex,
                        "Setup could not start the update. Close Xync and check the installation with Repair / update.");
                    UpdateDiagnostics.Log(Install.Existing, phase + " failed (" + ex.GetType().Name +
                        ", 0x" + ex.HResult.ToString("X8") + "). " + message);
                    if (handedOff) UpdateDiagnostics.ShowError(Install.Existing, "Xync Upscale update", message);
                }
                else if (quiet) Console.Error.WriteLine(ex);
                else MessageBox.Show(ex.Message, "Xync Upscale Setup", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
        }
    }
}
