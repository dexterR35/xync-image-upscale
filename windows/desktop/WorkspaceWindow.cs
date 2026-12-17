using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace Xync
{
    internal sealed partial class WorkspaceWindow : Form
    {
        private readonly LocalEngine engine;
        private readonly WebView2 view = new WebView2();
        private readonly CancellationTokenSource lifetime = new CancellationTokenSource();
        private readonly Label heading = new Label(), detail = new Label();
        private readonly TableLayoutPanel splash = new TableLayoutPanel();
        private readonly Button logs = new Button();
        private bool closing, stopped, loaded;
        public int ExitCode { get; private set; }

        public WorkspaceWindow(LocalEngine localEngine)
        {
            engine = localEngine;
            Text = Program.Title;
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            AutoScaleDimensions = new SizeF(96, 96);
            AutoScaleMode = AutoScaleMode.Dpi;
            StartPosition = FormStartPosition.CenterScreen;
            MinimumSize = new Size(840, 560);
            Size = new Size(1440, 900);
            if (Program.SmokeTest)
            {
                ExitCode = 1;
                ShowInTaskbar = false;
                WindowState = FormWindowState.Minimized;
            }
            else if (Width >= Screen.PrimaryScreen.WorkingArea.Width || Height >= Screen.PrimaryScreen.WorkingArea.Height)
                WindowState = FormWindowState.Maximized;

            BackColor = Color.FromArgb(7, 7, 10);
            ForeColor = Color.FromArgb(242, 240, 247);
            Font = new Font("Segoe UI", 11);
            view.DefaultBackgroundColor = BackColor;
            view.Dock = DockStyle.Fill;
            Controls.Add(view);
            if (!Program.SmokeTest && !File.Exists(Path.Combine(Program.InstallDir, ".xync-portable")))
                AddUpdateBar();

            splash.Dock = DockStyle.Fill;
            splash.ColumnCount = 1;
            splash.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            splash.RowStyles.Add(new RowStyle(SizeType.Percent, 50));
            for (int i = 0; i < 3; i++) splash.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            splash.RowStyles.Add(new RowStyle(SizeType.Percent, 50));
            var mark = new PictureBox { Image = Icon.ToBitmap(), SizeMode = PictureBoxSizeMode.AutoSize,
                Anchor = AnchorStyles.Bottom, Margin = new Padding(12) };
            splash.Controls.Add(mark, 0, 0);
            heading.AutoSize = detail.AutoSize = true;
            heading.Anchor = detail.Anchor = AnchorStyles.None;
            heading.Font = new Font("Segoe UI", 23, FontStyle.Bold);
            heading.Text = Program.Title;
            detail.ForeColor = Color.FromArgb(185, 181, 198);
            detail.MaximumSize = new Size(600, 0);
            detail.TextAlign = ContentAlignment.MiddleCenter;
            detail.Margin = new Padding(14);
            detail.Text = "Checking NVIDIA acceleration…";
            splash.Controls.Add(heading, 0, 1);
            splash.Controls.Add(detail, 0, 2);
            logs.Text = "Open log folder";
            logs.Anchor = AnchorStyles.None;
            logs.AutoSize = true;
            logs.Padding = new Padding(12, 4, 12, 4);
            logs.FlatStyle = FlatStyle.Flat;
            logs.FlatAppearance.BorderSize = 0;
            logs.BackColor = Color.FromArgb(112, 66, 210);
            logs.Visible = false;
            logs.Click += delegate { Process.Start(new ProcessStartInfo(Program.AppDir) { UseShellExecute = true }); };
            splash.Controls.Add(logs, 0, 3);
            Controls.Add(splash);
            splash.BringToFront();
            Shown += OpenWorkspace;
            FormClosing += CloseWorkspace;
        }

        private async void OpenWorkspace(object sender, EventArgs args)
        {
            var token = lifetime.Token;
            try
            {
                var hardware = await Task.Run(() => Hardware.Check());
                token.ThrowIfCancellationRequested();
                if (!hardware.Compatible) throw new InvalidOperationException(hardware.Error);
                detail.Text = "Starting the local engine on " + hardware.Gpu + "…";
                Program.Log(detail.Text);
                engine.Start(hardware);

                var environment = await CoreWebView2Environment.CreateAsync(null, Path.Combine(Program.InstallDir, "profile"));
                token.ThrowIfCancellationRequested();
                await view.EnsureCoreWebView2Async(environment);
                token.ThrowIfCancellationRequested();
                await engine.WaitForStartup(false, token);
                await LoadPage(token);
                token.ThrowIfCancellationRequested();
                loaded = true;
                splash.Visible = false;
                view.Focus();
                if (updateBar != null) CheckUpdates(true);
                Program.Log("Workspace loaded.");
                if (Program.SmokeTest)
                {
                    await engine.WaitForStartup(true, token);
                    Program.Log("PASS: WebView2 workspace and CUDA engine ready.");
                    ExitCode = 0;
                    Close();
                    return;
                }
                while (!engine.Exited) await Task.Delay(1500, token);
                throw new InvalidOperationException("The local server stopped. Restart Xync Upscale.");
            }
            catch (Exception ex)
            {
                if (token.IsCancellationRequested) return;
                Program.Log(ex.ToString());
                ExitCode = 1;
                if (Program.SmokeTest) { Close(); return; }
                heading.Text = "Xync Upscale needs attention";
                detail.Text = ex is WebView2RuntimeNotFoundException
                    ? "The Microsoft Edge WebView2 Runtime is missing. Run Xync Upscale Setup again."
                    : ex.Message;
                logs.Visible = true;
                splash.Visible = true;
                splash.BringToFront();
                loaded = false;
            }
        }

        private async Task LoadPage(CancellationToken token)
        {
            var web = view.CoreWebView2;
            web.Settings.AreDevToolsEnabled = false;
            web.Settings.AreDefaultContextMenusEnabled = false;
            web.Settings.IsStatusBarEnabled = false;
            web.Settings.IsWebMessageEnabled = false;
            web.Settings.AreHostObjectsAllowed = false;
            view.AllowExternalDrop = true;
            web.NavigationStarting += (sender, e) => { if (!InWorkspace(e.Uri)) e.Cancel = true; };
            web.NewWindowRequested += (sender, e) => { e.Handled = true; };
            web.DownloadStarting += SaveExport;
            token.ThrowIfCancellationRequested();
            var initial = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
            EventHandler<CoreWebView2NavigationCompletedEventArgs> ready =
                (sender, e) => initial.TrySetResult(e.IsSuccess);
            web.NavigationCompleted += ready;
            try
            {
                web.Navigate(engine.Address.AbsoluteUri);
                if (await Task.WhenAny(initial.Task, Task.Delay(30000, token)) != initial.Task ||
                    !await initial.Task || await web.ExecuteScriptAsync(
                        "Boolean(window.UI && document.querySelector('#tool-workspace #media-file') && document.querySelector('#run'))") != "true")
                    throw new InvalidOperationException("The workspace could not load. Run Xync Upscale Setup again.");
            }
            finally { if (!token.IsCancellationRequested) web.NavigationCompleted -= ready; }
        }

        private bool InWorkspace(string address)
        {
            Uri uri;
            return Uri.TryCreate(address, UriKind.Absolute, out uri) && uri.Scheme == "http" &&
                   uri.Host == engine.Address.Host && uri.Port == engine.Address.Port && uri.UserInfo == "";
        }

        private void SaveExport(object sender, CoreWebView2DownloadStartingEventArgs e)
        {
            if (closing || updateLocked || !InWorkspace(e.DownloadOperation.Uri)) { e.Cancel = true; return; }
            var download = e.DownloadOperation;
            downloads.Add(download);
            download.StateChanged += delegate
            {
                if (download.State != CoreWebView2DownloadState.InProgress) downloads.Remove(download);
            };
            // WebView2 callbacks must return before we open a modal dialog.
            var pending = e.GetDeferral();
            BeginInvoke(new Action(delegate
            {
                try
                {
                    using (var dialog = new SaveFileDialog { Title = "Save export", RestoreDirectory = true,
                        FileName = Path.GetFileName(e.ResultFilePath), DefaultExt = Path.GetExtension(e.ResultFilePath) })
                    {
                        if (!closing && dialog.ShowDialog(this) == DialogResult.OK) e.ResultFilePath = dialog.FileName;
                        else e.Cancel = true;
                    }
                }
                finally
                {
                    // A cancelled Save dialog may never start a download or fire StateChanged.
                    if (e.Cancel) downloads.Remove(download);
                    pending.Complete();
                }
            }));
        }

        private async void CloseWorkspace(object sender, FormClosingEventArgs e)
        {
            if (stopped || e.CloseReason == CloseReason.WindowsShutDown) return;
            e.Cancel = true;
            if (closing || updateLocked) return;
            closing = true;
            // Let the first WM_CLOSE unwind, even during early startup.
            await Task.Yield();
            if (loaded && !Program.SmokeTest && !restartingForUpdate)
            {
                bool idle = false;
                try
                {
                    // The current page cannot see background video jobs or model downloads
                    // started before switching tools. Ask the same engine gate used by updates.
                    idle = await WorkspaceIdle(1000) && (engine.Exited || await engine.UpdateState("status", lifetime.Token));
                }
                catch (Exception ex) { Program.Log("Closing workspace: " + ex.Message); }
                if (!idle && MessageBox.Show(this, "Close Xync Upscale? Any unfinished work and downloads will be cancelled.",
                    Program.Title, MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) != DialogResult.Yes)
                {
                    closing = false;
                    return;
                }
            }
            lifetime.Cancel();
            Hide();
            await engine.Stop();
            Program.Log("Desktop closed.");
            stopped = true;
            Close();
        }
    }
}
