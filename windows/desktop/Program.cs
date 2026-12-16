using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;

namespace Xync
{
    internal static class Program
    {
        internal const string Title = "Xync Upscale";
        internal static readonly string AppDir = AppDomain.CurrentDomain.BaseDirectory;
        internal static readonly string InstallDir = new DirectoryInfo(AppDir).Parent.FullName;
        private static readonly string LogPath = Path.Combine(AppDir, "desktop.log");
        private static readonly object LogLock = new object();
        internal static bool SmokeTest { get; private set; }

        [STAThread]
        private static int Main(string[] args)
        {
            SmokeTest = Array.IndexOf(args, "--smoke-test") >= 0;
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.SetUnhandledExceptionMode(UnhandledExceptionMode.ThrowException);
            try
            {
                bool first;
                string scope = InstallScope.For(InstallDir, File.Exists(Path.Combine(InstallDir, ".xync-portable")));
                using (var app = new Mutex(true, scope + "Desktop", out first))
                {
                    if (!first)
                    {
                        if (SmokeTest) return 2;
                        if (!ActivateWindow()) ShowError("Xync Upscale is already starting.");
                        return 0;
                    }
                    Mutex setup;
                    if (Mutex.TryOpenExisting(scope + "Install", out setup))
                    {
                        setup.Dispose();
                        ShowError("Please wait for Xync Upscale Setup to finish.");
                        return 3;
                    }
                    File.WriteAllText(LogPath, "");
                    Log(SmokeTest ? "Starting desktop smoke test." : "Starting Xync Upscale.");
                    using (var engine = new LocalEngine())
                    using (var window = new WorkspaceWindow(engine))
                    {
                        Application.Run(window);
                        return window.ExitCode;
                    }
                }
            }
            catch (Exception ex)
            {
                Log(ex.ToString());
                ShowError(ex.Message + "\n\nRun Xync Upscale Setup again to repair the application.");
                return 1;
            }
        }

        internal static void Log(string message)
        {
            lock (LogLock)
            {
                try { File.AppendAllText(LogPath, DateTime.Now.ToString("s") + "  " + message + Environment.NewLine); }
                catch (IOException) { }
                catch (UnauthorizedAccessException) { }
            }
        }

        private static void ShowError(string reason)
        {
            if (!SmokeTest) MessageBox.Show(reason, Title, MessageBoxButtons.OK, MessageBoxIcon.Error);
        }

        private static bool ActivateWindow()
        {
            using (var self = Process.GetCurrentProcess())
            foreach (var other in Process.GetProcessesByName(self.ProcessName))
            using (other)
            {
                if (other.Id == self.Id || other.SessionId != self.SessionId) continue;
                var handle = other.MainWindowHandle;
                if (handle == IntPtr.Zero || other.MainWindowTitle != Title) continue;
                if (IsIconic(handle)) ShowWindowAsync(handle, 9); // SW_RESTORE
                SetForegroundWindow(handle);
                return true;
            }
            return false;
        }

        [DllImport("user32.dll")] private static extern bool SetForegroundWindow(IntPtr window);
        [DllImport("user32.dll")] private static extern bool IsIconic(IntPtr window);
        [DllImport("user32.dll")] private static extern bool ShowWindowAsync(IntPtr window, int command);
    }
}
