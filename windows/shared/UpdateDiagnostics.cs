using System;
using System.ComponentModel;
using System.Drawing;
using System.IO;
using System.Text;
using System.Windows.Forms;

namespace Xync
{
    internal static class UpdateDiagnostics
    {
        const int Limit = 512 * 1024;

        static string LogPath(string root)
        {
            if (String.IsNullOrEmpty(root) || !Directory.Exists(root)) return null;
            UpdateProof.CheckDirectory(root);
            string file = Path.Combine(root, "update.log");
            if (File.Exists(file)) UpdateProof.CheckDirectory(file);
            return file;
        }

        // A locked log, a read-only folder or a full disk must never prevent recovery.
        internal static void Log(string root, string message)
        {
            try
            {
                string file = LogPath(root);
                if (file == null) return;
                using (var stream = File.Open(file, FileMode.OpenOrCreate, FileAccess.Write, FileShare.Read))
                {
                    if (stream.Length >= Limit) stream.SetLength(0);
                    stream.Seek(0, SeekOrigin.End);
                    using (var writer = new StreamWriter(stream, new UTF8Encoding(false)))
                        writer.WriteLine("{0:u}  {1}", DateTime.UtcNow, message.Replace('\r', ' ').Replace('\n', ' '));
                }
            }
            catch (Exception) { } // Best effort, including when setup is already handling an error.
        }

        // HTTP and filesystem exceptions can contain signed URLs or local paths.
        // Keep both the dialog and the log independent of exception messages.
        internal static string FailureMessage(Exception error, string fallback)
        {
            var native = error as Win32Exception;
            int code = native != null ? native.NativeErrorCode : error is IOException ? error.HResult & 0xffff : 0;
            if (code == 225 || code == 226)
                return "Windows security software blocked the update. Check your security alerts and contact support.";
            if (code == 577 || code == 1260)
                return "Windows blocked the installer. Check your application control policy with your administrator.";
            if (code == 5 || error is UnauthorizedAccessException)
                return "Windows denied access to the update. Check your installation folder permissions and security alerts.";
            if (code == 112 || code == 39)
                return "There is not enough disk space for the update. Free some space and try again.";
            if (code == 32 || code == 33)
                return "An update file is in use. Close any other Xync installers and try again.";
            if (code == 2 || code == 3)
                return "An update file or folder is missing. Check security alerts and contact your administrator.";
            if (error is InvalidDataException || error is System.Security.Cryptography.CryptographicException)
                return "Xync could not verify the update. Try again later. If this continues, contact support.";
            return fallback;
        }

        internal static void ShowError(string root, string title, string message)
        {
            // Display a plain-text snapshot. Never run a shell or open a file association.
            string log = null;
            try
            {
                string file = LogPath(root);
                if (file != null && File.Exists(file) && new FileInfo(file).Length <= Limit + 4096)
                    log = File.ReadAllText(file);
            }
            catch (Exception) { }
            using (var dialog = new Form { Text = title, StartPosition = FormStartPosition.CenterScreen,
                MinimizeBox = false, MaximizeBox = false, FormBorderStyle = FormBorderStyle.FixedDialog,
                ClientSize = new Size(540, 204), Font = SystemFonts.MessageBoxFont, AutoScaleMode = AutoScaleMode.Font })
            {
                var copy = new TextBox { ReadOnly = true, Multiline = true, BorderStyle = BorderStyle.None,
                    ScrollBars = ScrollBars.Vertical, Location = new Point(18, 18), Size = new Size(504, 128),
                    Text = message + (String.IsNullOrEmpty(log) ? "\r\n\r\nUpdate log unavailable." : "") };
                var view = new Button { Text = "View update log", Location = new Point(18, 156),
                    Size = new Size(148, 32), Enabled = !String.IsNullOrEmpty(log) };
                var close = new Button { Text = "Close", DialogResult = DialogResult.OK,
                    Location = new Point(420, 156), Size = new Size(100, 32) };
                bool showingLog = false;
                view.Click += delegate {
                    showingLog = !showingLog;
                    copy.Text = showingLog ? log : message;
                    copy.SelectionStart = showingLog ? copy.TextLength : 0;
                    copy.Focus();
                    copy.ScrollToCaret();
                    view.Text = showingLog ? "Back to error" : "View update log";
                    dialog.Text = showingLog ? Path.Combine(root, "update.log") : title;
                };
                dialog.Controls.AddRange(new Control[] { close, view, copy });
                dialog.AcceptButton = dialog.CancelButton = close;
                dialog.ShowDialog();
            }
        }
    }
}
