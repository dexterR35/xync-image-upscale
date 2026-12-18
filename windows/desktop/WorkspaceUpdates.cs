using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;

namespace Xync
{
    internal sealed partial class WorkspaceWindow
    {
        private Panel updateBar;
        private Label updateStatus;
        private Button updateButton;
        private Version available;
        private bool updateLocked, restartingForUpdate;
        private readonly HashSet<CoreWebView2DownloadOperation> downloads = new HashSet<CoreWebView2DownloadOperation>();

        private void AddUpdateBar()
        {
            updateBar = new Panel { Dock = DockStyle.Bottom, Height = 36, Padding = new Padding(12, 3, 10, 3),
                BackColor = Color.FromArgb(21, 21, 29), Font = new Font("Segoe UI", 9), Visible = false };
            var version = new Label { Dock = DockStyle.Left, Width = 160, Text = "Xync Upscale   " + UpdateProof.Current,
                ForeColor = Color.FromArgb(188, 184, 209), TextAlign = ContentAlignment.MiddleLeft };
            updateStatus = new Label { Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleRight,
                AutoEllipsis = true, Padding = new Padding(0, 0, 12, 0) };
            updateButton = new Button { Dock = DockStyle.Right, Text = "Check for updates", Width = 148,
                FlatStyle = FlatStyle.Flat, Cursor = Cursors.Hand };
            updateButton.FlatAppearance.BorderSize = 0;
            updateButton.Click += delegate
            {
                if (available == null) CheckUpdates(false);
                else InstallUpdate();
            };
            updateBar.Controls.Add(updateStatus);
            updateBar.Controls.Add(version);
            updateBar.Controls.Add(updateButton);
            Controls.Add(updateBar);
        }

        private void ShowUpdateAction()
        {
            updateButton.Text = available == null ? "Check for updates" : "Update now";
            updateButton.BackColor = available == null ? Color.FromArgb(46, 44, 58) : Color.FromArgb(112, 66, 210);
            updateButton.Enabled = true;
        }

        private static string LogUpdateFailure(string phase, Exception error, string fallback)
        {
            string message = UpdateDiagnostics.FailureMessage(error, fallback);
            var native = error as System.ComponentModel.Win32Exception;
            string code = native == null ? "0x" + error.HResult.ToString("X8") : "Win32 " + native.NativeErrorCode;
            UpdateDiagnostics.Log(Program.InstallDir, phase + " failed (" + error.GetType().Name + ", " + code + "). " + message);
            return message;
        }

        private async void CheckUpdates(bool automatic)
        {
            updateBar.Visible = true;
            if (automatic && !UpdateProof.AutomaticChecksEnabled())
            {
                ShowUpdateAction();
                return;
            }
            updateButton.Enabled = false;
            updateStatus.Text = automatic ? "" : "Checking GitHub…";
            try
            {
                UpdateDiagnostics.Log(Program.InstallDir, "Checking GitHub for updates to " + UpdateProof.Current + ".");
                available = await UpdateService.Check(Program.InstallDir, lifetime.Token);
                if (closing) return;
                UpdateDiagnostics.Log(Program.InstallDir, available == null ? "No newer signed update found." :
                    "Update " + available + " is available.");
                updateStatus.Text = available == null ? (automatic ? "" : "You're up to date.") :
                    "Xync Upscale " + available + " is available.";
            }
            catch (Exception ex)
            {
                if (closing) return;
                string message = LogUpdateFailure("Update check", ex, "Could not reach GitHub. Check your connection and try again later.");
                if (!automatic)
                {
                    updateStatus.Text = "Could not check for updates.";
                    UpdateDiagnostics.ShowError(Program.InstallDir, "Check for updates", message);
                }
            }
            finally { if (!IsDisposed) ShowUpdateAction(); }
        }

        private async Task<bool> WorkspaceIdle(int timeoutMs = 3000)
        {
            if (!loaded || downloads.Count != 0) return false;
            var query = view.ExecuteScriptAsync("!document.querySelector('#canvas-progress:not([hidden]), " +
                "#photo-progress:not([hidden]), #export-mode:disabled, " +
                ".xync-models--busy, .queue-job[data-state=running], .queue-job[data-state=queued]')");
            return await Task.WhenAny(query, Task.Delay(timeoutMs)) == query && await query == "true" &&
                   downloads.Count == 0;
        }

        private async void InstallUpdate()
        {
            if (closing || !loaded || updateLocked) return;
            updateButton.Enabled = false;
            string file = null;
            string failure = null;
            bool attempted = false;
            const string busy = "Finish your current jobs and downloads before updating.";
            const string queue = "Could not check the queue. Restart Xync after your jobs finish and try again.";
            string phase = "Queue check", advice = queue;
            var token = lifetime.Token;
            try
            {
                UpdateDiagnostics.Log(Program.InstallDir, "Checking workspace and queue for update to " + available + ".");
                if (!await WorkspaceIdle() || !await engine.UpdateState("status", token))
                {
                    UpdateDiagnostics.Log(Program.InstallDir, "Update deferred. Workspace or queue is not ready.");
                    if (!closing) updateStatus.Text = busy;
                    return;
                }
                if (closing || MessageBox.Show(this, "Install Xync Upscale " + available + " and restart?\n\n" +
                    "Your models, settings and History will stay in place. Save any unsaved edits before continuing.",
                    "Update Xync Upscale", MessageBoxButtons.YesNo, MessageBoxIcon.Information,
                    MessageBoxDefaultButton.Button2) != DialogResult.Yes)
                {
                    UpdateDiagnostics.Log(Program.InstallDir, "Update cancelled.");
                    return;
                }

                phase = "Download and verification";
                advice = "Could not download or save the update. Check your connection and available disk space, then try again.";
                updateStatus.Text = "Downloading and verifying the signed update…";
                file = await UpdateService.Download(available, Program.InstallDir, token);
                if (closing) return;
                updateLocked = true;
                view.Enabled = false;
                phase = "Queue reservation";
                advice = queue;
                UpdateDiagnostics.Log(Program.InstallDir, "Update saved. Checking the workspace and reserving the queue.");
                updateStatus.Text = "Checking the queue before restarting…";
                if (!await WorkspaceIdle())
                {
                    UpdateDiagnostics.Log(Program.InstallDir, "Update deferred. Workspace is busy.");
                    updateStatus.Text = busy;
                    return;
                }
                attempted = true;
                if (!await engine.UpdateState("prepare", token))
                {
                    UpdateDiagnostics.Log(Program.InstallDir, "Update deferred. Queue is not ready.");
                    updateStatus.Text = busy;
                    return;
                }
                phase = "Setup handoff";
                advice = "Setup could not start the update. Close other Xync installers and try again. If this continues, run Repair / update in Xync Upscale Setup.";
                updateStatus.Text = "Restarting Xync Upscale…";
                await Task.Run(() => UpdateService.Launch(file, available, Program.InstallDir, token));
                restartingForUpdate = true;
                updateLocked = false;
                UpdateDiagnostics.Log(Program.InstallDir, "Setup is ready. Closing Xync for the update.");
                Close();
            }
            catch (Exception ex)
            {
                if (closing) return;
                failure = LogUpdateFailure(phase, ex, advice);
                updateStatus.Text = "Could not apply the update. See update.log for details.";
            }
            finally { if (!restartingForUpdate) RestoreSession(attempted, file, failure); }
        }

        private async void RestoreSession(bool attempted, string file, string failure)
        {
            if (attempted && !closing)
            {
                try
                {
                    if (!await engine.UpdateState("release", CancellationToken.None))
                        throw new IOException("Engine did not confirm the update lock was released.");
                    UpdateDiagnostics.Log(Program.InstallDir, "Queue released.");
                }
                catch (Exception ex)
                {
                    string message = LogUpdateFailure("Queue release", ex, "Please restart Xync to reconnect to the queue.");
                    if (!closing) updateStatus.Text = message;
                    failure = failure == null ? message : failure + "\n\n" + message;
                }
            }
            if (!closing) { view.Enabled = true; ShowUpdateAction(); }
            updateLocked = false;
            UpdateService.Discard(file);
            if (!closing && failure != null) UpdateDiagnostics.ShowError(Program.InstallDir, "Update Xync Upscale", failure);
        }
    }
}
