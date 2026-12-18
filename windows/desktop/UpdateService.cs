using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net.Http;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

namespace Xync
{
    internal static class UpdateService
    {
        const string Repo = "dexterR35/xync-image-upscale";
        const string Feed = "https://api.github.com/repos/" + Repo + "/releases?per_page=100";
        const int MaxFeed = 12 * 1024 * 1024;

        sealed class Asset
        {
            public string name { get; set; }
            public string state { get; set; }
            public long size { get; set; }
        }

        sealed class Release
        {
            public string tag_name { get; set; }
            public bool? draft { get; set; }
            public bool? prerelease { get; set; }
            public Asset[] assets { get; set; }

            public bool Ready(string name, int min, int max)
            {
                return assets != null && assets.Any(a => a != null && a.name == name &&
                    a.state == "uploaded" && a.size >= min && a.size <= max);
            }
        }

        internal static Version Find(string json, Version installed)
        {
            var releases = new JavaScriptSerializer { MaxJsonLength = MaxFeed }.Deserialize<Release[]>(json);
            if (releases == null) throw new InvalidDataException("Release list unavailable.");
            Version best = null;
            foreach (var release in releases)
            {
                if (release == null || release.draft != false || release.prerelease != false) continue;
                Version candidate = UpdateProof.ParseTag(release.tag_name);
                if (candidate == null || candidate <= installed || (best != null && candidate <= best)) continue;
                if (release.Ready(UpdateProof.Installer, 1, UpdateProof.MaxBytes) &&
                    release.Ready(UpdateProof.Installer + ".sig", UpdateProof.SignatureBytes, UpdateProof.SignatureBytes))
                    best = candidate;
            }
            return best;
        }

        // Do not trust download URLs supplied by a release. Only GitHub's HTTPS
        // asset redirect may leave github.com, and no credentials are supplied.
        static async Task<byte[]> Get(string url, int maxBytes, string installDir, CancellationToken token)
        {
            using (var timeout = CancellationTokenSource.CreateLinkedTokenSource(token))
            // Legacy .NET Framework executables can default to TLS 1.0 even on
            // modern Windows. Limit this client's requests to GitHub over TLS 1.2.
            using (var client = new HttpClient(new HttpClientHandler {
                AllowAutoRedirect = false, UseCookies = false, SslProtocols = System.Security.Authentication.SslProtocols.Tls12
            }))
            {
                timeout.CancelAfter(TimeSpan.FromSeconds(url == Feed ? 16 : 180));
                client.DefaultRequestHeaders.UserAgent.ParseAdd("XyncUpscale/" + UpdateProof.Current);
                var uri = new Uri(url);
                for (int step = 0; step < 3; step++)
                using (var response = await client.GetAsync(uri, HttpCompletionOption.ResponseHeadersRead,
                    timeout.Token).ConfigureAwait(false))
                {
                    if ((int)response.StatusCode >= 300 && (int)response.StatusCode < 400)
                    {
                        uri = response.Headers.Location;
                        if (url == Feed || uri == null || !uri.IsAbsoluteUri || uri.Scheme != "https" ||
                            !uri.IsDefaultPort || uri.UserInfo != "" ||
                            (uri.Host != "release-assets.githubusercontent.com" && uri.Host != "objects.githubusercontent.com"))
                            throw new InvalidDataException("Unexpected update redirect.");
                        continue;
                    }
                    if (!response.IsSuccessStatusCode)
                        UpdateDiagnostics.Log(installDir, "GitHub returned HTTP " + (int)response.StatusCode + ".");
                    response.EnsureSuccessStatusCode();
                    if (response.Content.Headers.ContentLength > maxBytes)
                        throw new InvalidDataException("Oversized update response.");
                    using (timeout.Token.Register(response.Dispose))
                    using (var input = await response.Content.ReadAsStreamAsync().ConfigureAwait(false))
                    using (var output = new MemoryStream())
                    {
                        byte[] buffer = new byte[65536];
                        int n;
                        while ((n = await input.ReadAsync(buffer, 0, buffer.Length, timeout.Token).ConfigureAwait(false)) > 0)
                        {
                            if (output.Length + n > maxBytes) throw new InvalidDataException("Oversized update response.");
                            output.Write(buffer, 0, n);
                        }
                        return output.ToArray();
                    }
                }
                throw new InvalidDataException("Too many download redirects.");
            }
        }

        internal static async Task<Version> Check(string installDir, CancellationToken token)
        {
            byte[] json = await Get(Feed, MaxFeed, installDir, token).ConfigureAwait(false);
            return Find(Encoding.UTF8.GetString(json), UpdateProof.Current);
        }

        internal static async Task<string> Download(Version candidate, string installDir, CancellationToken token)
        {
            if (candidate <= UpdateProof.Current || UpdateProof.ParseTag("v" + candidate) == null)
                throw new InvalidDataException("The update must be newer than the running app.");
            string url = "https://github.com/" + Repo + "/releases/download/v" + candidate + "/" + UpdateProof.Installer;
            UpdateDiagnostics.Log(installDir, "Downloading the signature for " + candidate + ".");
            var sig = await Get(url + ".sig", UpdateProof.SignatureBytes, installDir, token).ConfigureAwait(false);
            UpdateDiagnostics.Log(installDir, "Downloading the installer.");
            var bytes = await Get(url, UpdateProof.MaxBytes, installDir, token).ConfigureAwait(false);
            token.ThrowIfCancellationRequested();
            UpdateDiagnostics.Log(installDir, "Verifying the installer signature (" + bytes.Length + " bytes).");
            using (var key = UpdateProof.PublicKey()) UpdateProof.Verify(candidate, bytes, sig, key);
            UpdateDiagnostics.Log(installDir, "Signature verified. Saving the update files.");
            string staging = UpdateProof.StagingRoot(installDir);
            string directory = Directory.CreateDirectory(Path.Combine(staging, Guid.NewGuid().ToString("N"))).FullName;
            UpdateProof.CheckDirectory(directory);
            string file = Path.Combine(directory, UpdateProof.Installer);
            try
            {
                using (var output = File.Open(file, FileMode.CreateNew, FileAccess.Write)) output.Write(bytes, 0, bytes.Length);
                using (var output = File.Open(file + ".sig", FileMode.CreateNew, FileAccess.Write)) output.Write(sig, 0, sig.Length);
                return file;
            }
            catch { Discard(file); throw; }
        }

        internal static void Discard(string file)
        {
            if (file == null) return;
            try
            {
                File.Delete(file);
                File.Delete(file + ".sig");
                Directory.Delete(Path.GetDirectoryName(file), false);
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }

        // The installer preflights its inputs and grabs the install mutex before
        // the app exits. A failed handoff must leave the app and queue usable.
        internal static void Launch(string file, Version candidate, string installDir, CancellationToken token)
        {
            UpdateDiagnostics.Log(installDir, "Rechecking the saved installer signature and version.");
            string signal = UpdateProof.Signal(Path.GetDirectoryName(file));
            using (var ready = new EventWaitHandle(false, EventResetMode.AutoReset, signal + "Ready"))
            using (var go = new EventWaitHandle(false, EventResetMode.AutoReset, signal + "Apply"))
            using (UpdateProof.OpenVerified(file, file + ".sig", candidate))
            using (var self = Process.GetCurrentProcess())
            {
                var info = new ProcessStartInfo(file, "--app-update=" + self.Id)
                    { UseShellExecute = false, WorkingDirectory = Environment.SystemDirectory };
                token.ThrowIfCancellationRequested();
                UpdateDiagnostics.Log(installDir, "Installer verified. Starting Xync Upscale Setup.");
                using (var setup = Process.Start(info))
                {
                    UpdateDiagnostics.Log(installDir, "Waiting for Setup to finish its checks.");
                    for (int i = 0; i < 150 && !setup.HasExited; i++)
                    {
                        token.ThrowIfCancellationRequested();
                        if (!ready.WaitOne(200)) continue;
                        token.ThrowIfCancellationRequested();
                        go.Set();
                        return;
                    }
                    if (setup.HasExited)
                    {
                        UpdateDiagnostics.Log(installDir, "Setup exited before it was ready. Exit code " + setup.ExitCode + ".");
                        throw new InvalidOperationException("Setup exited before it was ready.");
                    }
                }
                UpdateDiagnostics.Log(installDir, "Setup did not signal readiness within 30 seconds.");
                throw new TimeoutException("Setup did not finish its checks.");
            }
        }
    }
}
