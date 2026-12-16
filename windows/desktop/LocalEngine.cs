using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Http;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

namespace Xync
{
    internal sealed class LocalEngine : IDisposable
    {
        private readonly string instance = Guid.NewGuid().ToString("N");
        private readonly ChildJob children = new ChildJob();
        private readonly HttpClient http = new HttpClient(new HttpClientHandler
        {
            UseProxy = false, AllowAutoRedirect = false
        }) { Timeout = TimeSpan.FromSeconds(4) };
        private Process server;
        private bool verified;

        public Uri Address { get { return http.BaseAddress; } }
        public bool Exited { get { return server == null || server.HasExited; } }

        private static TcpListener Listen(int port)
        {
            var socket = new TcpListener(IPAddress.Loopback, port);
            socket.ExclusiveAddressUse = true;
            socket.Start();
            return socket;
        }

        public void Start(HardwareReport gpu)
        {
            string python = Path.Combine(Program.InstallDir, "ComfyUI_windows_portable", "python_embeded", "python.exe");
            string script = Path.Combine(Program.AppDir, "server.py");
            if (!File.Exists(python) || !File.Exists(script))
                throw new FileNotFoundException("The local runtime is incomplete. Run Xync Upscale Setup again.");

            var info = new ProcessStartInfo(python, "-s -u \"" + script + "\"")
            {
                WorkingDirectory = Program.AppDir, UseShellExecute = false, CreateNoWindow = true,
                RedirectStandardError = true, RedirectStandardOutput = true,
                StandardErrorEncoding = Encoding.UTF8, StandardOutputEncoding = Encoding.UTF8
            };
            info.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
            info.EnvironmentVariables["CUDA_VISIBLE_DEVICES"] = gpu.DeviceId;
            info.EnvironmentVariables["XYNC_COMPUTE_CAPABILITY"] = gpu.Capability.ToString();
            info.EnvironmentVariables["UPSCALE_SKIP_BROWSER"] = "1";
            info.EnvironmentVariables["UPSCALE_QUICK_TUNNEL"] = "0";
            info.EnvironmentVariables["XYNC_INSTANCE"] = instance;
            string tools = Path.Combine(Program.AppDir, ".runtime", "bin");
            if (Directory.Exists(tools))
                info.EnvironmentVariables["PATH"] = tools + ";" + info.EnvironmentVariables["PATH"];

            // A stable origin preserves workspace preferences. Fall back if occupied.
            TcpListener web, engine = null;
            try { web = Listen(18012); }
            catch (SocketException) { web = Listen(0); }
            try
            {
                engine = Listen(0);
                http.BaseAddress = new Uri("http://" + web.LocalEndpoint + "/");
                info.EnvironmentVariables["XYNC_PORT"] = Address.Port.ToString();
                info.EnvironmentVariables["XYNC_ENGINE_PORT"] = ((IPEndPoint)engine.LocalEndpoint).Port.ToString();
            }
            finally
            {
                web.Stop();
                if (engine != null) engine.Stop();
            }
            server = Process.Start(info);
            children.Add(server);
            server.ErrorDataReceived += RecordOutput;
            server.OutputDataReceived += RecordOutput;
            server.BeginErrorReadLine();
            server.BeginOutputReadLine();
            Program.Log("Started local server PID " + server.Id + " at " + Address);
        }

        private static void RecordOutput(object sender, DataReceivedEventArgs line)
        {
            if (line.Data != null) Program.Log(line.Data);
        }

        public async Task WaitForStartup(bool requireReady, CancellationToken token)
        {
            var timer = Stopwatch.StartNew();
            string message = "The local server did not start.";
            while (timer.Elapsed < TimeSpan.FromMinutes(4))
            {
                token.ThrowIfCancellationRequested();
                if (Exited) throw new InvalidOperationException("The local server closed unexpectedly. Check desktop.log and comfy.log.");
                try
                {
                    using (var response = await http.GetAsync("status", token))
                    {
                        // Never navigate to or shut down a service that won the port race.
                        if (!response.Headers.Contains("X-Xync-Instance") ||
                            !response.Headers.GetValues("X-Xync-Instance").Contains(instance))
                            throw new InvalidOperationException("Another process took the local port. Restart Xync Upscale.");
                        response.EnsureSuccessStatusCode();
                        verified = true;
                        if (!requireReady) return;
                        var status = new JavaScriptSerializer().Deserialize<EngineStatus>(await response.Content.ReadAsStringAsync());
                        if (status.Ready) return;
                        message = status.Message;
                        if (!message.StartsWith("Starting", StringComparison.Ordinal))
                            throw new InvalidOperationException(message);
                    }
                }
                catch (HttpRequestException) { }
                catch (TaskCanceledException) { token.ThrowIfCancellationRequested(); }
                await Task.Delay(500, token);
            }
            throw new TimeoutException("Timed out waiting for Xync. " + message);
        }

        private sealed class EngineStatus
        {
            public bool Ready { get; set; }
            public string Message { get; set; }
        }

        public async Task<bool> UpdateState(string action, CancellationToken token)
        {
            if (!verified || Exited) return false;
            using (var request = new HttpRequestMessage(action == "status" ? HttpMethod.Get : HttpMethod.Post,
                                                       "update/" + action))
            {
                request.Headers.Add("X-Xync-Instance", instance);
                using (var response = await http.SendAsync(request, token))
                {
                    if (response.StatusCode == HttpStatusCode.Conflict) return false;
                    response.EnsureSuccessStatusCode();
                    var fields = new JavaScriptSerializer().Deserialize<System.Collections.Generic.Dictionary<string, bool>>(
                        await response.Content.ReadAsStringAsync());
                    bool value;
                    string key = action == "status" ? "busy" : action == "prepare" ? "ready" : "released";
                    return fields != null && fields.TryGetValue(key, out value) && value == (action != "status");
                }
            }
        }

        public async Task Stop()
        {
            if (!verified || Exited) return;
            try
            {
                using (await http.PostAsync("shutdown", new ByteArrayContent(new byte[0]))) { }
                if (!await Task.Run(() => server.WaitForExit(6000)))
                    Program.Log("Graceful shutdown timed out. Closing child processes.");
            }
            catch (Exception ex) { Program.Log("Stopping local server: " + ex.Message); }
        }

        public void Dispose()
        {
            children.Dispose();
            http.Dispose();
            if (server != null) server.Dispose();
        }
    }
}
