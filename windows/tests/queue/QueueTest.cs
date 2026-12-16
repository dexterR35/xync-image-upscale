// A private WebView2 origin serves the production pages and scripts. All HTTP
// requests are intercepted in memory. No real app, engine or port is needed.
using System;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

internal sealed class QueueTest : Form
{
    readonly bool live = File.Exists("origin.txt");
    const string MockOrigin = "https://xync.test";
    const string ImageName = "0123456789abcdef0123456789abcdef.png";
    const string Result = "Upscale_00001_.png";
    const string Fixture = "queue-fixture.png";
    readonly WebView2 view = new WebView2 { Dock = DockStyle.Fill };
    readonly JavaScriptSerializer json = new JavaScriptSerializer();
    readonly byte[] source = MakeImage(96, 64, Color.Coral);
    readonly byte[] output = MakeImage(384, 256, Color.CornflowerBlue);
    string owner, id, state, failure;
    int submitted, uploaded, cancelled, restored;
    long created;
    bool passed, offline;

    [STAThread]
    static int Main()
    {
        Application.EnableVisualStyles();
        using (var test = new QueueTest())
        {
            test.ClientSize = new Size(1440, 900);
            test.Opacity = 0;
            test.ShowInTaskbar = false;
            test.Controls.Add(test.view);
            test.Shown += test.Run;
            Application.Run(test);
            return test.passed ? 0 : 1;
        }
    }

    static byte[] MakeImage(int width, int height, Color color)
    {
        using (var image = new Bitmap(width, height))
        using (var graphics = Graphics.FromImage(image))
        using (var stream = new MemoryStream())
        {
            graphics.Clear(color);
            graphics.FillRectangle(Brushes.MidnightBlue, 0, 0, width/3, height/2);
            image.Save(stream, ImageFormat.Png);
            return stream.ToArray();
        }
    }

    CoreWebView2WebResourceResponse Response(byte[] bytes, string type, int status = 200)
    {
        return view.CoreWebView2.Environment.CreateWebResourceResponse(new MemoryStream(bytes),
            status, status == 200 ? "OK" : "Test Failure", "Cache-Control: no-store\r\nContent-Type: " + type);
    }

    CoreWebView2WebResourceResponse Json(object data)
    {
        return Response(Encoding.UTF8.GetBytes(json.Serialize(data)), "application/json");
    }

    static void Check(bool success, string reason)
    {
        if (!success) throw new InvalidOperationException(reason);
    }

    CoreWebView2WebResourceResponse Respond(CoreWebView2WebResourceRequest request)
    {
        var url = new Uri(request.Uri);
        Check(url.GetLeftPart(UriPartial.Authority) == MockOrigin, "Unexpected origin " + url.Host);
        string path = url.AbsolutePath;
        if (path == "/" || path == "/video")
            return Response(File.ReadAllBytes(path == "/" ? "image.html" : "video.html"), "text/html; charset=utf-8");
        if (Regex.IsMatch(path, @"^/assets/[\w-]+\.(js|css)$"))
            return Response(File.ReadAllBytes(Path.Combine(@"..\..\..\..\web", Path.GetFileName(path))),
                path.EndsWith(".js") ? "application/javascript; charset=utf-8" : "text/css");
        if (path == "/favicon.ico") return Response(source, "image/png");
        if (path == "/status") return Json(new { ready = true, message = "Engine ready" });
        if (path == "/models" || path == "/video/models") return Json(new { state = "idle", missing = 0 });
        if (path == "/library" || path == "/video/history") return Json(new { items = new int[0], more = false });
        if (path == "/video/status")
            return Json(new { message = "Engine ready", modes = new { relay2 = true },
                presets = new { relay2 = new { label = "RelayVSR 2×", badge = "2×", detail = "Double the width and height", scale = 2, fps_factor = 1 } } });
        if (path == "/upload" && request.Method == "POST")
        {
            uploaded++;
            return Json(new { image = ImageName });
        }
        if (path.StartsWith("/library/" + Result))
            return Response(path.Contains("/source") ? source : output, "image/png");

        Check(request.Headers.Contains("X-Xync-Client"), "No client header on " + request.Method + " " + path);
        string client = request.Headers.GetHeader("X-Xync-Client");
        Check(Regex.IsMatch(client, "^[a-f0-9]{32}$"), "Missing client identifier on " + path);
        if (owner == null) owner = client;
        Check(client == owner, "Queue client changed after navigation.");
        if (path == "/jobs" && request.Method == "POST")
        {
            using (var reader = new StreamReader(request.Content))
            {
                var job = json.Deserialize<System.Collections.Generic.Dictionary<string, string>>(reader.ReadToEnd());
                Check(job["source_name"] == Fixture && job["image"] == ImageName && job["factor"] == "4",
                    "Submission did not contain the selected source and scale.");
            }
            submitted++;
            created = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
            state = "queued";
            id = Guid.NewGuid().ToString();
            return Json(new { id });
        }
        if (path == "/queue" && request.Method == "GET")
        {
            if (offline) return Response(new byte[0], "text/plain", 503);
            object job = new { id, source_name = Fixture, image = ImageName, factor = "4", created, state,
                ahead = state == "queued" ? 2 : 0, source_size = new[] {96, 64}, checkpoint = "bf16",
                creativity = 4, notes = "", chroma_denoise = false, cancel_requested = false,
                started = state == "queued" ? (long?)null : created, width = 384, height = 256,
                name = state == "complete" ? Result : null, url = state == "complete" ? "/library/" + Result : null };
            return Json(new { jobs = id == null ? new object[0] : new[] { job } });
        }
        if (path == "/queue/" + id + "/thumbnail") return Response(source, "image/png");
        if (path == "/queue/" + id + "/source")
        {
            restored++;
            return Response(source, "image/png");
        }
        if (path == "/jobs/" + id + "/cancel" && request.Method == "POST")
        {
            cancelled++;
            state = "cancelled";
            return Json(new { cancelling = true });
        }
        if (path == "/queue/" + id && request.Method == "DELETE")
        {
            Check(state == "cancelled" || state == "complete", "Dismissed an active job.");
            id = null;
            return Json(new { dismissed = true });
        }
        throw new InvalidOperationException("Unexpected API call " + request.Method + " " + path);
    }

    void Intercept(object sender, CoreWebView2WebResourceRequestedEventArgs e)
    {
        try { e.Response = Respond(e.Request); }
        catch (Exception ex)
        {
            failure = failure ?? ex.ToString();
            e.Response = Response(new byte[0], "text/plain", 500);
        }
    }

    async Task WaitFor(string label, string expression, int seconds = 15)
    {
        var timer = Stopwatch.StartNew();
        while (timer.Elapsed < TimeSpan.FromSeconds(seconds))
        {
            Check(failure == null, failure);
            string ok = await view.ExecuteScriptAsync("(() => {const q=s=>document.querySelector(s)," +
                "visible=s=>!!q(s)?.getClientRects().length; return Boolean(" + expression + ")})()");
            if (ok == "true") { Console.WriteLine("PASS " + label); return; }
            await Task.Delay(100);
        }
        throw new TimeoutException(label + " • " + await view.ExecuteScriptAsync("document.body.innerText"));
    }

    async Task Navigate(string path, Action action)
    {
        var done = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        EventHandler<CoreWebView2NavigationCompletedEventArgs> callback = (s, e) => done.TrySetResult(e.IsSuccess);
        view.CoreWebView2.NavigationCompleted += callback;
        try
        {
            action();
            Check(await Task.WhenAny(done.Task, Task.Delay(15000)) == done.Task && await done.Task &&
                view.Source.AbsolutePath == path, "Navigation failed for " + path);
        }
        finally { view.CoreWebView2.NavigationCompleted -= callback; }
    }

    Task SwitchTo(string path)
    {
        return Navigate(path, () => { view.ExecuteScriptAsync("document.querySelector('.top-actions a[href=\"" +
            path + "\"]').click()"); });
    }

    async Task Submit(bool switchImmediately = false)
    {
        await view.ExecuteScriptAsync(@"(() => {
            const files = new DataTransfer(), input = document.getElementById('media-file');
            const bytes = Uint8Array.from(atob('" + Convert.ToBase64String(source) + @"'), c => c.charCodeAt(0));
            files.items.add(new File([bytes], '" + Fixture + @"', {type:'image/png'}));
            input.files = files.files;
            input.dispatchEvent(new Event('change', {bubbles:true}));
            document.querySelector('input[name=factor][value=""4""]').click();
        })()");
        await WaitFor("fixture selected", "q('#original').naturalWidth===96 && !q('#run').disabled", live ? 180 : 15);
        if (switchImmediately)
        {
            // Both clicks occur in the same event-loop turn, before the upload can resolve.
            await Navigate("/video", () => { view.ExecuteScriptAsync(
                "document.getElementById('run').click(); document.querySelector('.top-actions a[href=\"/video\"]').click()"); });
            return;
        }
        await view.ExecuteScriptAsync("document.getElementById('run').click()");
        if (live) await WaitFor("queue received the new render", "visible('.queue-job') && q('.queue-job img').naturalWidth>0");
        else await WaitFor("queue position and thumbnail",
            "visible('.queue-job[data-state=queued]') && q('.queue-job img').naturalWidth>0 && q('#render-stage').textContent.includes('2')");
    }

    async Task AssertRecovered()
    {
        await WaitFor("running image, name, 4x scale and cancel control restored",
            "visible('.queue-job[data-state=running]') && visible('#canvas-progress') && visible('#cancel-run')" +
            " && q('#original').naturalWidth===96 && q('#original').naturalHeight===64" +
            " && q('#file-name').textContent==='" + Fixture + "' && q('input[name=factor]:checked').value==='4'" +
            " && q('#render-stage').textContent.includes('4')");
    }

    async Task Screenshot(string name)
    {
        using (var stream = File.Create(name + ".png"))
            await view.CoreWebView2.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png, stream);
    }

    async void Run(object sender, EventArgs args)
    {
        try
        {
            Console.WriteLine("Starting the isolated WebView2 test host.");
            var env = await CoreWebView2Environment.CreateAsync(null, Path.GetFullPath("profile"));
            await view.EnsureCoreWebView2Async(env);
            var browser = view.CoreWebView2;
            Console.WriteLine("WebView2 ready");
            string origin = live ? File.ReadAllText("origin.txt") : MockOrigin;
            if (!live)
            {
                browser.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All);
                browser.WebResourceRequested += Intercept;
            }
            else Check(Regex.IsMatch(origin, @"^http://127\.0\.0\.1:\d+$"), "Invalid test origin.");
            browser.NavigationStarting += (s, e) => { if (!e.Uri.StartsWith(origin + "/")) e.Cancel = true; };
            await browser.AddScriptToExecuteOnDocumentCreatedAsync(@"
                addEventListener('error', e => chrome.webview.postMessage(e.message));
                addEventListener('unhandledrejection', e => chrome.webview.postMessage(String(e.reason)));");
            browser.WebMessageReceived += (s,e) => failure = failure ?? e.WebMessageAsJson;
            await Navigate("/", () => browser.Navigate(origin + "/"));
            await Submit();
            await SwitchTo("/video");
            await WaitFor("queue remains visible in video workspace",
                "visible('.queue-job') && q('.queue-job img').naturalWidth>0 && q('.queue-job').textContent.includes('" + Fixture + "')");
            state = "running";
            await WaitFor("video page tracks running job", "visible('.queue-job[data-state=running]')");
            await Screenshot("video");
            await SwitchTo("/");
            await AssertRecovered();
            await Navigate("/", browser.Reload);
            await AssertRecovered();
            await Screenshot("restored");
            if (!live)
            {
                foreach (string tool in new[] { "deblur", "background" })
                {
                    await view.ExecuteScriptAsync("document.getElementById('tool-" + tool + "').click()");
                    await WaitFor(tool + " keeps queue and source", "q('#tool-" + tool + "').getAttribute('aria-selected')==='true'" +
                        " && visible('.queue-job[data-state=running]') && q('#original').naturalWidth===96 && !visible('#canvas-progress')");
                    await view.ExecuteScriptAsync("document.getElementById('tool-upscale').click()");
                    await AssertRecovered();
                }
                Check(submitted == 1 && uploaded == 1 && restored >= 2, "Navigation re-submitted or lost the job.");
            }
            state = "complete";
            await WaitFor("result ready for comparison and download", "!visible('#canvas-progress') && visible('#result')" +
                " && q('#result').naturalWidth===384 && q('#result').naturalHeight===256 && !q('#download').hidden" +
                " && q('#download').href.includes('/library/Upscale_') && document.querySelectorAll('.queue-job').length===1",
                live ? 300 : 15);
            await Screenshot("complete");
            if (live) { passed = true; return; }
            await view.ExecuteScriptAsync("document.querySelector('.queue-dismiss').click()");
            await WaitFor("dismiss removes queue entry only", "!visible('.queue-job') && visible('#result')");
            await Submit(true);
            await WaitFor("navigation during submission preserves new job", "visible('.queue-job[data-state=queued]')");
            await Navigate("/", () => { view.ExecuteScriptAsync("document.querySelector('.queue-open').click()"); });
            await WaitFor("selecting a job reopens original", "visible('#queue-new') && q('#original').naturalWidth===96");
            // Provide a synthetic file without invoking the native file chooser.
            await view.ExecuteScriptAsync(@"(() => {
                const originalClick = HTMLInputElement.prototype.click;
                HTMLInputElement.prototype.click = function() {
                    if (this.type!=='file') return originalClick.call(this);
                    const bytes = Uint8Array.from(atob('" + Convert.ToBase64String(source) + @"'), c => c.charCodeAt(0));
                    const files = new DataTransfer();
                    files.items.add(new File([bytes], 'second.png', {type:'image/png'}));
                    this.files = files.files;
                    this.dispatchEvent(new Event('change'));
                };
                try { document.getElementById('queue-new').click(); }
                finally { HTMLInputElement.prototype.click = originalClick; }
            })()");
            await WaitFor("new selection keeps active queue visible",
                "q('#file-name').textContent==='second.png' && visible('.queue-job[data-state=queued]') && !q('#run').disabled");
            await Navigate("/", browser.Reload);
            await WaitFor("cancel available after reload", "visible('#cancel-run') && !q('#cancel-run').disabled");
            offline = true;
            await WaitFor("polling failure preserves source and queue", "q('#queue-notice').textContent && visible('.queue-job') && q('#original').naturalWidth===96");
            offline = false;
            await WaitFor("queue reconnects", "!q('#queue-notice').textContent && visible('#cancel-run')");
            await view.ExecuteScriptAsync("document.getElementById('cancel-run').click()");
            await WaitFor("cancel clears progress", "!visible('#canvas-progress') && !q('#run').disabled");
            Check(cancelled == 1 && submitted == 2 && uploaded == 2, "Unexpected total submissions, uploads or cancellations.");
            Check(failure == null, failure);
            passed = true;
        }
        catch (Exception ex) { Console.Error.WriteLine(ex); }
        finally { Close(); }
    }
}
