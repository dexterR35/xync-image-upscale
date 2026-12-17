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

        private async void CheckUpdates(bool automatic)
        {
            updateBar.Visible = true;
            updateButton.Enabled = false;
            updateStatus.Text = automatic ? "" : "Checking GitHub…";
            try
            {
                available = await UpdateService.Check(lifetime.Token);
                if (closing) return;
                updateStatus.Text = available == null ? (automatic ? "" : "You're up to date.") :
                    "Xync Upscale " + available + " is available.";
            }
            catch (Exception ex)
            {
                if (closing) return;
                Program.Log("Update check: " + ex.Message);
                updateStatus.Text = automatic ? "" : "Could not check for updates. Check your connection and try again.";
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
            bool attempted = false;
            const string busy = "Finish your current jobs and downloads before updating.";
            var token = lifetime.Token;
            try
            {
                if (!await WorkspaceIdle() || !await engine.UpdateState("status", token))
                {
                    if (!closing) updateStatus.Text = busy;
                    return;
                }
                if (closing || MessageBox.Show(this, "Install Xync Upscale " + available + " and restart?\n\n" +
                    "Your models, settings and History will stay in place. Save any unsaved edits before continuing.",
                    "Update Xync Upscale", MessageBoxButtons.YesNo, MessageBoxIcon.Information,
                    MessageBoxDefaultButton.Button2) != DialogResult.Yes) return;

                updateStatus.Text = "Downloading and verifying the signed update…";
                file = await UpdateService.Download(available, Program.InstallDir, token);
                if (closing) return;
                updateLocked = true;
                view.Enabled = false;
                updateStatus.Text = "Checking the queue before restarting…";
                if (!await WorkspaceIdle())
                {
                    updateStatus.Text = busy;
                    return;
                }
                attempted = true;
                if (!await engine.UpdateState("prepare", token))
                {
                    updateStatus.Text = busy;
                    return;
                }
                updateStatus.Text = "Restarting Xync Upscale…";
                await Task.Run(() => UpdateService.Launch(file, available, token));
                restartingForUpdate = true;
                updateLocked = false;
                Close();
            }
            catch (Exception ex)
            {
                if (closing) return;
                Program.Log("Installing update: " + ex.Message);
                updateStatus.Text = ex is InvalidDataException ? ex.Message : "Could not apply the update. Try again or check desktop.log.";
            }
            finally { if (!restartingForUpdate) RestoreSession(attempted, file); }
        }

        private async void RestoreSession(bool attempted, string file)
        {
            if (attempted && !closing)
            {
                try
                {
                    if (!await engine.UpdateState("release", CancellationToken.None))
                        throw new IOException("Engine did not confirm the update lock was released.");
                }
                catch (Exception ex)
                {
                    Program.Log("Releasing update lock: " + ex.Message);
                    if (!closing) updateStatus.Text = "Please restart Xync to reconnect to the queue.";
                }
            }
            if (!closing) { view.Enabled = true; ShowUpdateAction(); }
            updateLocked = false;
            UpdateService.Discard(file);
        }
    }
}
