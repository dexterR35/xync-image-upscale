using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace Xync
{
    internal sealed class Wizard : Form
    {
        readonly Install job;
        readonly Color muted = Color.FromArgb(179, 177, 197);
        readonly Color accent = Color.FromArgb(182, 157, 255);
        readonly Color surface = Color.FromArgb(34, 33, 45);
        readonly Panel options, activity;
        readonly Label gpu, cpu, status, space, folder, phase, detail;
        readonly Button primary, secondary, browse, logs;
        readonly CheckBox desktop, video, updates;
        readonly ProgressBar bar;
        readonly TextBox output;
        CancellationTokenSource running;
        internal bool Complete, Launch;

        T Place<T>(Control parent, T item, int x, int y, int width, int height) where T : Control
        {
            item.SetBounds(x, y, width, height);
            parent.Controls.Add(item);
            return item;
        }

        Label Copy(Control parent, string value, int x, int y, int w, int h, Color color, float size, bool bold = false)
        {
            return Place(parent, new Label { Text = value, UseMnemonic = false, TextAlign = ContentAlignment.MiddleLeft,
                Font = new Font(bold ? "Segoe UI Semibold" : "Segoe UI", size), ForeColor = color, AutoEllipsis = true },
                x, y, w, h);
        }

        Button ActionButton(Control parent, string text, int x, int y, int w, bool main = false)
        {
            var button = Place(parent, new Button { Text = text, FlatStyle = FlatStyle.Flat, Cursor = Cursors.Hand,
                BackColor = main ? Color.FromArgb(112, 67, 219) : surface, ForeColor = Color.White,
                Font = new Font("Segoe UI Semibold", 10) }, x, y, w, 38);
            button.FlatAppearance.BorderSize = 0;
            return button;
        }

        CheckBox Option(string text, int y, bool value)
        {
            var box = Place(options, new CheckBox { Text = "  " + text, Checked = value,
                Cursor = Cursors.Hand }, 0, y, 560, 26);
            box.CheckedChanged += delegate { UpdateSpace(); };
            return box;
        }

        void ShowPrivacyPolicy(object sender, LinkLabelLinkClickedEventArgs args)
        {
            // Read the exact policy in this installer before any files have been installed.
            using (var stream = typeof(Wizard).Assembly.GetManifestResourceStream("payload"))
            using (var zip = new ZipArchive(stream, ZipArchiveMode.Read))
            using (var reader = new StreamReader(zip.GetEntry("docs/PRIVACY.md").Open()))
            using (var dialog = new Form { Text = "Xync Upscale privacy policy", Font = Font,
                StartPosition = FormStartPosition.CenterParent, ClientSize = new Size(600, 440), Padding = new Padding(12) })
            {
                var text = new RichTextBox { Dock = DockStyle.Fill, ReadOnly = true, DetectUrls = false,
                    Text = reader.ReadToEnd(), BorderStyle = BorderStyle.None, BackColor = dialog.BackColor };
                var close = new Button { Dock = DockStyle.Bottom, Text = "Close", Height = 36, DialogResult = DialogResult.OK };
                dialog.Controls.Add(text);
                dialog.Controls.Add(close);
                dialog.AcceptButton = dialog.CancelButton = close;
                dialog.ShowDialog(this);
            }
        }

        internal Wizard(Install install)
        {
            job = install;
            SuspendLayout();
            AutoScaleMode = AutoScaleMode.Dpi;
            AutoScaleDimensions = new SizeF(96, 96);
            Font = new Font("Segoe UI", 10);
            ForeColor = Color.FromArgb(244, 241, 252);
            BackColor = Color.FromArgb(18, 17, 25);
            Text = "Xync Upscale Setup";
            Icon = Icon.ExtractAssociatedIcon(typeof(Wizard).Assembly.Location);
            StartPosition = FormStartPosition.CenterScreen;
            FormBorderStyle = FormBorderStyle.FixedSingle;
            MaximizeBox = false;
            ClientSize = new Size(636, 616);
            AutoScroll = true;

            Place(this, new PictureBox { Image = Icon.ToBitmap(),
                SizeMode = PictureBoxSizeMode.Zoom }, 30, 25, 48, 48);
            Copy(this, "Xync Upscale", 91, 18, 320, 38, ForeColor, 20, true);
            Copy(this, "Windows x64   /   " + Install.ApplicationVersion, 93, 55, 300, 22, muted, 9);
            status = Copy(this, "Checking this PC…", 360, 28, 244, 36, accent, 10, true);
            status.TextAlign = ContentAlignment.MiddleRight;
            var hardware = Place(this, new Panel { BackColor = surface }, 32, 96, 572, 78);
            gpu = Copy(hardware, "Checking the NVIDIA driver and CUDA…", 16, 10, 540, 28, ForeColor, 11, true);
            cpu = Copy(hardware, "", 16, 39, 540, 26, muted, 9);

            options = Place(this, new Panel(), 32, 191, 572, 348);
            Copy(options, "Install location", 0, 0, 380, 26, ForeColor, 11, true);
            folder = Copy(options, "", 0, 30, 466, 36, ForeColor, 9.5f);
            folder.BackColor = surface;
            folder.Padding = new Padding(9, 0, 4, 0);
            browse = ActionButton(options, "Browse", 476, 29, 96);
            browse.Enabled = Install.Existing == null;
            browse.Click += delegate {
                using (var dialog = new FolderBrowserDialog { Description = "Choose a parent folder for Xync Upscale" })
                {
                    if (dialog.ShowDialog(this) != DialogResult.OK) return;
                    job.Root = Path.Combine(dialog.SelectedPath, Install.Name);
                    UpdateSpace();
                }
            };
            space = Copy(options, "", 0, 69, 572, 25, muted, 9);
            Copy(options, "Image tools included", 0, 106, 550, 25, ForeColor, 11, true);
            Copy(options, "Kandinsky BF16, FLUX VAE, BiRefNet, DDColor and YuNet", 0, 133, 572, 23, muted, 10);
            Copy(options, "Optional components", 0, 169, 550, 24, ForeColor, 11, true);
            video = Option("Video tools and RelayVSR 2× and 4× models   ·   10.6 GB", 198, job.Video);
            desktop = Option("Create a desktop shortcut", 225, job.DesktopLink);
            updates = Option("Check GitHub for updates when Xync opens", 252, job.CheckOnStartup);
            var privacy = Place(options, new LinkLabel { Text = "Read the privacy policy", LinkColor = accent,
                ActiveLinkColor = ForeColor, VisitedLinkColor = accent, TextAlign = ContentAlignment.MiddleLeft },
                20, 279, 540, 26);
            privacy.LinkClicked += ShowPrivacyPolicy;
            Copy(options, "Image upscaling requires BF16 support. 12 GB of VRAM is recommended.",
                0, 305, 572, 21, muted, 9);
            Copy(options, "Setup installs Microsoft Visual C++ x64 and Edge WebView2 if missing.",
                0, 326, 572, 21, muted, 9);
            UpdateSpace();

            activity = Place(this, new Panel { Visible = false }, 32, 198, 572, 334);
            phase = Copy(activity, "", 0, 0, 570, 40, ForeColor, 16, true);
            detail = Copy(activity, "", 0, 44, 568, 62, muted, 10);
            bar = Place(activity, new ProgressBar { Style = ProgressBarStyle.Marquee }, 0, 118, 570, 7);
            output = Place(activity, new TextBox { Multiline = true, ReadOnly = true, BackColor = surface,
                ForeColor = muted, BorderStyle = BorderStyle.None, ScrollBars = ScrollBars.Vertical,
                Font = new Font("Consolas", 9) }, 0, 146, 570, 184);

            Place(this, new Panel { BackColor = surface }, 0, 548, 636, 1);
            logs = ActionButton(this, "View log", 32, 563, 106);
            logs.Visible = false;
            logs.Click += delegate { if (File.Exists(job.LogPath)) Process.Start("notepad.exe", "\"" + job.LogPath + "\""); };
            secondary = ActionButton(this, "Cancel", 330, 563, 106);
            secondary.Click += delegate { Close(); };
            primary = ActionButton(this, Install.Existing == null ? "Install" : "Repair / update", 446, 563, 158, true);
            primary.Enabled = false;
            primary.Click += async delegate {
                if (Complete) { Launch = true; Close(); }
                else await StartInstall();
            };
            AcceptButton = primary;
            CancelButton = secondary;
            FormClosing += (s, e) => {
                if (running == null) return;
                e.Cancel = true;
                if (!running.IsCancellationRequested && MessageBox.Show(this,
                    "Stop setup? Run it again in the same folder to resume downloads.", Text,
                    MessageBoxButtons.YesNo, MessageBoxIcon.Question) == DialogResult.Yes && running != null)
                    running.Cancel();
            };
            Shown += async delegate {
                job.Pc = await Task.Run(() => Hardware.Check());
                if (IsDisposed) return;
                var pc = job.Pc;
                gpu.Text = pc.Gpu + (pc.Compatible ? String.Format("   ·   {0:0.#} GB VRAM", pc.VramMiB/1024.0) : "");
                cpu.Text = pc.Cpu + String.Format("   ·   {0:0.#} GB RAM", pc.RamMiB/1024.0);
                if (pc.Compatible)
                {
                    status.Text = "✓  CUDA " + pc.Cuda + "   ·   " + (job.Runtime == "cu126" ? "12.6" : "13.0") + " runtime";
                    if (pc.Capability < 75)
                    {
                        video.Checked = false;
                        video.Enabled = false;
                        video.Text = "  Video tools require a newer GPU";
                    }
                    status.ForeColor = Color.FromArgb(103, 224, 187);
                    primary.Enabled = true;
                    UpdateSpace();
                }
                else
                {
                    status.Text = "CUDA unavailable";
                    ShowResult("Setup cannot continue", pc.Error);
                }
            };
            ResumeLayout();
        }

        void UpdateSpace()
        {
            job.Video = video.Checked;
            job.CheckOnStartup = updates.Checked;
            job.DesktopLink = desktop.Checked;
            folder.Text = job.Root;
            var drive = new DriveInfo(Path.GetPathRoot(job.Root));
            space.Text = String.Format("{0} GB free   ·   Allow {1} GB for a new install   ·   Internet required",
                drive.AvailableFreeSpace >> 30, job.Capacity);
            if (job.Pc != null && (job.Pc.VramMiB < 12000 || job.Pc.RamMiB < 15500))
                space.Text = String.Format("{0} GB free   ·   Allow {1} GB   ·   Start with small images on this PC",
                    drive.AvailableFreeSpace >> 30, job.Capacity);
        }

        void ShowResult(string title, string reason)
        {
            options.Visible = primary.Visible = bar.Visible = output.Visible = false;
            activity.Visible = true;
            phase.Text = title;
            detail.Text = reason;
            secondary.Text = "Close";
        }

        void Step(string message)
        {
            if (message.StartsWith("== "))
            {
                phase.Text = message.Substring(3);
                detail.Text = "";
            }
            else if (message.EndsWith("%")) { status.Text = "Downloading   " + message; return; }
            else detail.Text = message;
            status.Text = "Installing…";
            if (output.TextLength > 24000) output.Clear();
            output.AppendText(message + Environment.NewLine);
        }

        async Task StartInstall()
        {
            options.Visible = primary.Visible = false;
            activity.Visible = bar.Visible = output.Visible = true;
            secondary.Text = "Cancel";
            running = new CancellationTokenSource();
            output.Clear();
            job.Progress = text => BeginInvoke(new Action<string>(Step), text);
            try
            {
                await Task.Run(() => job.Run(running.Token));
                Complete = true;
                status.Text = "Installed";
                ShowResult("Xync Upscale is ready", "Open Xync Upscale from the Windows Start menu. Your images and videos stay on this PC.");
                primary.Text = "Open Xync";
                primary.Visible = true;
            }
            catch (Exception error)
            {
                status.Text = error is OperationCanceledException ? "Stopped" : "Setup incomplete";
                MessageBox.Show(this, error is OperationCanceledException ? "Downloads can resume when you retry." :
                    error.Message, Text, MessageBoxButtons.OK, MessageBoxIcon.Information);
                activity.Visible = false;
                primary.Text = "Retry";
                options.Visible = primary.Visible = true;
            }
            finally
            {
                logs.Visible = File.Exists(job.LogPath);
                running.Dispose();
                running = null;
            }
        }
    }
}
