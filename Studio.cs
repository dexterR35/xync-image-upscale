using System;
using System.IO;
using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.WinForms;
using Microsoft.Web.WebView2.Core;

class Studio : Form {
    readonly string root = AppDomain.CurrentDomain.BaseDirectory;
    readonly string instance = Guid.NewGuid().ToString("N");
    readonly WebView2 browser = new WebView2 { Dock = DockStyle.Fill };
    Process worker;
    string url;
    bool updating;

    [STAThread]
    static void Main(string[] args) {
        if (args.Length == 1 && args[0] == "--preflight") {
            Environment.ExitCode = Hardware.Check();
            return;
        }
        bool first;
        using (var mutex = new Mutex(true, @"Local\XyncStudioPreview2", out first)) {
            if (!first) {
                MessageBox.Show("Xync Upscale is already open.");
                return;
            }
            Application.EnableVisualStyles();
            Application.Run(new Studio());
        }
    }

    Studio() {
        Text = "Xync Upscale";
        using (var icon = typeof(Studio).Assembly.GetManifestResourceStream("logo.ico")) Icon = new System.Drawing.Icon(icon);
        Width = 1440;
        Height = 940;
        MinimumSize = new System.Drawing.Size(900, 640);
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = System.Drawing.Color.FromArgb(14,14,18);
        browser.DefaultBackgroundColor = BackColor;
        Controls.Add(browser);
        var splash = new Label { Text = "Xync Upscale\r\n\r\nStarting image tools…", Dock = DockStyle.Fill,
            TextAlign = System.Drawing.ContentAlignment.MiddleCenter, ForeColor = System.Drawing.Color.White,
            Font = new System.Drawing.Font("Segoe UI", 16) };
        // Same place and size as the logo on the page's own startup screen.
        var logo = new System.Drawing.Icon(Icon, 256, 256).ToBitmap();
        splash.Paint += (o, e) => {
            int size = (int)e.Graphics.DpiY;
            e.Graphics.InterpolationMode = System.Drawing.Drawing2D.InterpolationMode.HighQualityBicubic;
            e.Graphics.DrawImage(logo, (splash.Width - size) / 2, splash.Height / 2 - size * 7 / 4, size, size);
        };
        splash.Disposed += (o, e) => logo.Dispose();
        Controls.Add(splash);
        splash.BringToFront();
        browser.NavigationCompleted += (o, e) => { if (!splash.IsDisposed) splash.Dispose(); };
        Shown += Start;
        FormClosing += ConfirmClose;
        FormClosed += Stop;
    }

    async void Start(object sender, EventArgs args) {
        try {
            var port = new TcpListener(IPAddress.Loopback, 0);
            port.Start();
            int number = ((IPEndPoint)port.LocalEndpoint).Port;
            port.Stop();
            url = "http://127.0.0.1:" + number;
            var config = new ProcessStartInfo(Path.Combine(root, @"..\runtime\python.exe"), "-B -u server.py") {
                CreateNoWindow = true, UseShellExecute = false, WorkingDirectory = root,
                RedirectStandardError = true
            };
            config.EnvironmentVariables["XYNC_INSTANCE"] = instance;
            config.EnvironmentVariables["XYNC_PORT"] = number.ToString();
            config.EnvironmentVariables["XYNC_PARENT"] = Process.GetCurrentProcess().Id.ToString();
            config.EnvironmentVariables["TEMP"] = config.EnvironmentVariables["TMP"] = Directory.CreateDirectory(Path.Combine(root, ".runtime", "temp")).FullName;
            worker = Process.Start(config);
            worker.ErrorDataReceived += (o, e) => {
                if (e.Data != null) {
                    try { File.AppendAllText(Path.Combine(root,"desktop.log"), e.Data + Environment.NewLine); }
                    catch (IOException) {}
                }
            };
            worker.BeginErrorReadLine();
            var env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(root, "..", "profile"));
            await browser.EnsureCoreWebView2Async(env);
            browser.CoreWebView2.NavigationStarting += (o, e) => {
                if (!e.Uri.StartsWith(url + "/", StringComparison.Ordinal)) e.Cancel = true;
            };
            browser.CoreWebView2.WebMessageReceived += (o, e) => {
                if (e.Source.StartsWith(url + "/", StringComparison.Ordinal)) Update(e.TryGetWebMessageAsString());
            };
            browser.CoreWebView2.DownloadStarting += (o, e) => {
                using (var dialog = new SaveFileDialog { FileName = Path.GetFileName(e.ResultFilePath) }) {
                    if (dialog.ShowDialog(this) == DialogResult.OK) e.ResultFilePath = dialog.FileName;
                    else e.Cancel = true;
                    e.Handled = true;
                }
            };
            using (var client = new WebClient { Proxy = null }) {
                for (int i = 0; i < 240 && !worker.HasExited; i++) {
                    try {
                        await client.DownloadStringTaskAsync(url + "/status");
                        if (client.ResponseHeaders["X-Xync-Instance"] == instance) {
                            browser.Source = new Uri(url);
                            return;
                        }
                    } catch (WebException) {}
                    await Task.Delay(150);
                }
            }
            throw new Exception("Xync could not start. Check desktop.log in " + root);
        } catch (Exception error) {
            if (!IsDisposed) { MessageBox.Show(error.Message, Text); Close(); }
        }
    }

    // The server has verified the installer. It waits for this window and the server to exit, then reopens Xync.
    void Update(string message) {
        var match = Regex.Match(message ?? "", @"^update (\d+\.\d+\.\d+)$");
        if (!match.Success || updating) return;
        string setup = Path.Combine(root, ".runtime", "update", "Xync-Upscale-Setup-" + match.Groups[1].Value + ".exe");
        try {
            Process.Start(new ProcessStartInfo(setup, "/SILENT /NORESTART /UPDATE=1 /DIR=\"" + Path.GetFullPath(Path.Combine(root, "..")) +
                "\" /APPPID=" + Process.GetCurrentProcess().Id + " /WORKERPID=" + worker.Id) { UseShellExecute = false }).Dispose();
            updating = true;
            Close();
        } catch (Exception error) {
            MessageBox.Show(this, "The update could not start. " + error.Message, Text);
        }
    }

    void ConfirmClose(object sender, FormClosingEventArgs args) {
        if (updating || args.CloseReason != CloseReason.UserClosing) return;
        int active = ActiveJobs();
        if (active == 0) return;
        string jobs = active == 1 ? "1 image is" : active + " images are";
        args.Cancel = MessageBox.Show(this, jobs + " still being processed. Closing Xync Upscale cancels the work.\r\n\r\nClose anyway?",
            Text, MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) != DialogResult.Yes;
    }

    int ActiveJobs() {
        if (url == null || worker == null || worker.HasExited) return 0;
        try {
            var request = WebRequest.Create(url + "/status");
            request.Proxy = null;
            request.Timeout = 1500;
            using (var response = request.GetResponse())
            using (var reader = new StreamReader(response.GetResponseStream())) {
                var match = Regex.Match(reader.ReadToEnd(), "\"active\": (\\d+)");
                return match.Success ? int.Parse(match.Groups[1].Value) : 0;
            }
        } catch (WebException) { return 0; }
    }

    void Stop(object sender, FormClosedEventArgs args) {
        if (worker == null || worker.HasExited) return;
        try {
            var request = WebRequest.Create(url + "/shutdown");
            request.Method = "POST";
            request.Proxy = null;
            request.Timeout = 1500;
            request.ContentLength = 0;
            request.GetResponse().Close();
        } catch (WebException) {}
    }
}
