import Cocoa
import UniformTypeIdentifiers
@preconcurrency import WebKit

private let smokeTest = CommandLine.arguments.contains("--smoke-test")

@MainActor
private final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    private let files = FileManager.default
    private let dataDirectory = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("Xync Upscale for Mac", isDirectory: true)
    private var logURL: URL { dataDirectory.appendingPathComponent("engine.log") }

    private var window: NSWindow!
    private var web: WKWebView!
    private var server: Process?
    private var serverInput: FileHandle?
    private var port: Int?
    private var loaded = false
    private var failed = false
    private var quitting = false
    private var exitCode: Int32 = 1

    private struct Transfer {
        let handle: WKDownload
        let staging: URL
        let destination: URL
    }
    private var transfers: [ObjectIdentifier: Transfer] = [:]

    func applicationDidFinishLaunching(_ notification: Notification) {
        makeMenu()
        makeWindow()
        do {
            try launch()
        } catch {
            fail(error.localizedDescription)
            return
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 60) { [weak self] in
            guard let self, !self.loaded else { return }
            self.fail("The local workspace did not finish starting within a minute.")
        }
    }

    private func makeMenu() {
        let menu = NSMenu()
        func submenu(_ title: String) -> NSMenu {
            let item = NSMenuItem()
            let group = NSMenu(title: title)
            item.submenu = group
            menu.addItem(item)
            return group
        }
        let app = submenu("Xync Upscale")
        app.addItem(withTitle: "About Xync Upscale", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        app.addItem(.separator())
        app.addItem(withTitle: "Hide Xync Upscale", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        app.addItem(withTitle: "Quit Xync Upscale", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")

        let file = submenu("File")
        file.addItem(withTitle: "Save PNG…", action: #selector(savePNG), keyEquivalent: "s").target = self
        file.addItem(withTitle: "Show History Folder", action: #selector(openHistory), keyEquivalent: "").target = self
        file.addItem(.separator())
        file.addItem(withTitle: "Close", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")

        let edit = submenu("Edit")
        for (title, action, key) in [
            ("Undo", "undo:", "z"), ("Redo", "redo:", "Z"), ("Cut", "cut:", "x"),
            ("Copy", "copy:", "c"), ("Paste", "paste:", "v"), ("Select All", "selectAll:", "a")
        ] {
            edit.addItem(withTitle: title, action: NSSelectorFromString(action), keyEquivalent: key)
        }

        let view = submenu("View")
        view.addItem(withTitle: "Reload Workspace", action: #selector(reload), keyEquivalent: "r").target = self
        view.addItem(withTitle: "Show Engine Log", action: #selector(showLog), keyEquivalent: "").target = self
        let windows = submenu("Window")
        windows.addItem(withTitle: "Minimize", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        windows.addItem(withTitle: "Zoom", action: #selector(NSWindow.performZoom(_:)), keyEquivalent: "")
        NSApp.windowsMenu = windows
        NSApp.mainMenu = menu
    }

    @objc private func showLog() {
        NSWorkspace.shared.activateFileViewerSelecting([logURL])
    }

    @objc private func openHistory() {
        NSWorkspace.shared.open(dataDirectory.appendingPathComponent("output", isDirectory: true))
    }

    @objc private func reload() {
        if loaded { web.reload() }
    }

    @objc private func savePNG() {
        guard loaded else { NSSound.beep(); return }
        web.evaluateJavaScript("""
        (() => {
          const link = document.querySelector('#download[href]');
          if (!link || link.hidden || link.closest('[hidden]')) return false;
          link.click();
          return true;
        })()
        """) { result, _ in
            if (result as? Bool) != true { NSSound.beep() }
        }
    }

    private func makeWindow() {
        let screen = NSScreen.main?.visibleFrame.size ?? NSSize(width: 1280, height: 800)
        let size = NSSize(width: min(1440, screen.width), height: min(900, screen.height - 32))
        window = NSWindow(contentRect: NSRect(origin: .zero, size: size),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "Xync Upscale"
        window.contentMinSize = NSSize(width: 940, height: 630)
        window.appearance = NSAppearance(named: .darkAqua)
        window.backgroundColor = NSColor(calibratedWhite: 0.045, alpha: 1)
        window.isReleasedWhenClosed = false
        window.center()
        if !smokeTest { window.setFrameAutosaveName("XyncWorkspace") }

        let settings = WKWebViewConfiguration()
        // The loopback port and session cookie belong exclusively to this launch.
        settings.websiteDataStore = .nonPersistent()
        settings.preferences.javaScriptCanOpenWindowsAutomatically = false
        if smokeTest {
            let script = """
            window.xyncTestErrors = [];
            window.addEventListener('error', e => window.xyncTestErrors.push(String(e.message)));
            window.addEventListener('unhandledrejection', e => window.xyncTestErrors.push(String(e.reason)));
            """
            settings.userContentController.addUserScript(WKUserScript(
                source: script, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        }
        let container = window.contentView!
        web = WKWebView(frame: container.bounds, configuration: settings)
        web.autoresizingMask = [.width, .height]
        web.navigationDelegate = self
        web.uiDelegate = self
        // Keep the web view attached so its document can load underneath the splash.
        container.addSubview(web)
        let splash = NSView(frame: container.bounds)
        splash.wantsLayer = true
        splash.layer?.backgroundColor = window.backgroundColor.cgColor
        splash.autoresizingMask = [.width, .height]
        let title = NSTextField(labelWithString: "Xync Upscale")
        title.font = .systemFont(ofSize: 26, weight: .semibold)
        let subtitle = NSTextField(labelWithString: "Starting your local image workspace…")
        subtitle.textColor = .secondaryLabelColor
        let stack = NSStackView(views: [title, subtitle])
        stack.orientation = .vertical
        stack.alignment = .centerX
        stack.translatesAutoresizingMaskIntoConstraints = false
        splash.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.centerXAnchor.constraint(equalTo: splash.centerXAnchor),
            stack.centerYAnchor.constraint(equalTo: splash.centerYAnchor)
        ])
        container.addSubview(splash)
        if !smokeTest {
            window.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
        }
    }

    private func launch() throws {
        try files.createDirectory(at: dataDirectory, withIntermediateDirectories: true)
        if !files.fileExists(atPath: logURL.path) { files.createFile(atPath: logURL.path, contents: nil) }
        let log = try FileHandle(forWritingTo: logURL)
        try log.truncate(atOffset: 0)
        let process = Process()
        let input = Pipe()
        let output = Pipe()
        let folder = Bundle.main.resourceURL!.appendingPathComponent("Engine", isDirectory: true)
        process.executableURL = folder.appendingPathComponent("XyncEngine")
        process.currentDirectoryURL = folder
        process.standardInput = input
        process.standardOutput = output
        process.standardError = log
        process.terminationHandler = { [weak self] _ in
            DispatchQueue.main.async {
                guard let self else { return }
                if self.quitting { NSApp.reply(toApplicationShouldTerminate: true) }
                else { self.fail("The local image engine closed unexpectedly. Check the engine log for details.") }
            }
        }
        try process.run()
        server = process
        serverInput = input.fileHandleForWriting
        // The child binds the port itself. Its first stdout line is a one-use bootstrap URL.
        let reader = output.fileHandleForReading
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            var data = Data()
            while data.count < 4096 && !data.contains(10) {
                let chunk = reader.availableData
                if chunk.isEmpty { break }
                data.append(chunk)
            }
            let firstLine = String(decoding: data.prefix(4096).prefix(while: { $0 != 10 }), as: UTF8.self)
                .trimmingCharacters(in: .whitespacesAndNewlines)
            DispatchQueue.main.async { self?.connect(firstLine) }
            // Prevent accidental later stdout writes from filling the pipe.
            while !reader.availableData.isEmpty {}
        }
    }

    private func connect(_ line: String) {
        guard !quitting && !failed else { return }
        if line.hasPrefix("ERROR ") { fail(String(line.dropFirst(6))); return }
        guard line.range(of: #"^http://127\.0\.0\.1:[0-9]{1,5}/start/[A-Za-z0-9_-]+$"#, options: .regularExpression) != nil,
              let url = URL(string: line), let value = url.port, (1...65535).contains(value) else {
            fail("The local engine could not initialize its session.")
            return
        }
        port = value
        web.load(URLRequest(url: url))
    }

    private func local(_ url: URL?) -> Bool {
        guard let url, let port else { return false }
        return url.scheme == "http" && url.host == "127.0.0.1" && url.port == port &&
            url.user == nil && url.password == nil
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard local(action.request.url) else { decisionHandler(.cancel); return }
        if action.shouldPerformDownload {
            decisionHandler(action.request.url?.path.hasPrefix("/library/") == true ? .download : .cancel)
        } else {
            decisionHandler(action.targetFrame?.isMainFrame == true ? .allow : .cancel)
        }
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        guard local(response.response.url), let reply = response.response as? HTTPURLResponse else {
            decisionHandler(.cancel)
            return
        }
        if reply.url?.path.hasPrefix("/library/") == true,
           reply.value(forHTTPHeaderField: "Content-Disposition")?.lowercased().hasPrefix("attachment") == true {
            decisionHandler(.download)
        } else if reply.statusCode >= 400 {
            decisionHandler(.cancel)
            fail("The local workspace returned HTTP \(reply.statusCode).")
        } else {
            decisionHandler(.allow)
        }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard local(webView.url), webView.url?.path == "/", !failed, !quitting else { return }
        webView.evaluateJavaScript("""
        (() => {
          const errors = [...(window.xyncTestErrors || [])];
          for (const id of ['image-queue', 'media-file', 'run']) {
            if (!document.getElementById(id)) errors.push('Missing #' + id);
          }
          if (typeof window.UI?.imageQueue?.refresh !== 'function') errors.push('Queue unavailable');
          return errors.join(', ');
        })()
        """) { [weak self] result, error in
            guard let self, !self.quitting, !self.failed else { return }
            guard let report = result as? String, report.isEmpty else {
                self.fail("Workspace check failed. \(error?.localizedDescription ?? String(describing: result))")
                return
            }
            self.loaded = true
            self.window.contentView?.subviews.filter { $0 !== webView }.forEach { $0.removeFromSuperview() }
            self.window.makeFirstResponder(webView)
            if smokeTest {
                print("PASS Xync WebKit workspace and image queue loaded")
                fflush(stdout)
                self.exitCode = 0
                NSApp.terminate(self)
            }
        }
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        navigationFailed(error)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        navigationFailed(error)
    }

    private func navigationFailed(_ error: Error) {
        let ns = error as NSError
        // WebKit can cancel a navigation to transfer it to a WKDownload.
        if ns.code == NSURLErrorCancelled || (ns.domain == "WebKitErrorDomain" && ns.code == 102) { return }
        fail(error.localizedDescription)
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        if loaded && !quitting { webView.reload() }
        else { fail("WebKit stopped while starting the workspace.") }
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        guard frame.isMainFrame, local(webView.url) else { completionHandler(nil); return }
        let panel = NSOpenPanel()
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.allowedContentTypes = ["png", "jpg", "webp", "bmp", "avif"].compactMap { UTType(filenameExtension: $0) }
        panel.beginSheetModal(for: window) { answer in completionHandler(answer == .OK ? panel.urls : nil) }
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = self
    }

    func download(_ download: WKDownload, willPerformHTTPRedirection response: HTTPURLResponse,
                  newRequest request: URLRequest, decisionHandler: @escaping (WKDownload.RedirectPolicy) -> Void) {
        decisionHandler(local(request.url) ? .allow : .cancel)
    }

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse,
                  suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
        guard local(response.url), response.url?.path.hasPrefix("/library/") == true,
              (response as? HTTPURLResponse)?.statusCode == 200 else {
            completionHandler(nil)
            showSaveError("The PNG could not be opened. Check the saved result in History.")
            return
        }
        let panel = NSSavePanel()
        panel.allowedContentTypes = [.png]
        panel.canCreateDirectories = true
        panel.nameFieldStringValue = (suggestedFilename as NSString).lastPathComponent
        panel.beginSheetModal(for: window) { [weak self] answer in
            guard let self, answer == .OK, let url = panel.url else { completionHandler(nil); return }
            // WKDownload requires a nonexistent destination, even after the user confirms Replace.
            let temp = self.files.temporaryDirectory.appendingPathComponent("Xync-\(UUID().uuidString).png")
            self.transfers[ObjectIdentifier(download)] = Transfer(handle: download, staging: temp, destination: url)
            completionHandler(temp)
        }
    }

    func downloadDidFinish(_ download: WKDownload) {
        guard let file = transfers.removeValue(forKey: ObjectIdentifier(download)) else { return }
        defer { try? files.removeItem(at: file.staging) }
        do {
            let data = try Data(contentsOf: file.staging, options: .mappedIfSafe)
            try data.write(to: file.destination, options: .atomic)
        } catch {
            showSaveError(error.localizedDescription)
        }
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        guard let file = transfers.removeValue(forKey: ObjectIdentifier(download)) else { return }
        try? files.removeItem(at: file.staging)
        showSaveError(error.localizedDescription)
    }

    private func showSaveError(_ reason: String) {
        if quitting || smokeTest { return }
        let alert = NSAlert()
        alert.messageText = "Could not save the PNG"
        alert.informativeText = reason
        alert.beginSheetModal(for: window, completionHandler: nil)
    }

    private func fail(_ message: String) {
        guard !failed, !quitting else { return }
        failed = true
        if smokeTest {
            FileHandle.standardError.write(Data("FAIL \(message)\n".utf8))
        } else {
            let alert = NSAlert()
            alert.messageText = "Xync Upscale could not open the workspace"
            alert.informativeText = message
            alert.addButton(withTitle: "Quit")
            alert.addButton(withTitle: "Show Log and Quit")
            if alert.runModal() == .alertSecondButtonReturn { showLog() }
        }
        NSApp.terminate(self)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if quitting { return .terminateLater }
        quitting = true
        try? serverInput?.close()
        guard let child = server, child.isRunning else { return .terminateNow }
        DispatchQueue.main.asyncAfter(deadline: .now() + 3) {
            if child.isRunning { child.terminate() }
        }
        return .terminateLater
    }

    func applicationWillTerminate(_ notification: Notification) {
        for file in transfers.values { try? files.removeItem(at: file.staging) }
        if smokeTest { exit(exitCode) }
    }
}

@main
private struct XyncMac {
    @MainActor static func main() {
        let app = NSApplication.shared
        let delegate = AppDelegate()
        app.delegate = delegate
        app.setActivationPolicy(smokeTest ? .accessory : .regular)
        withExtendedLifetime(delegate) { app.run() }
    }
}
