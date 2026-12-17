import Cocoa
import UniformTypeIdentifiers
@preconcurrency import WebKit

private let smokeTest = CommandLine.arguments.contains("--smoke-test")
private let afterUpdate = CommandLine.arguments.contains("--updated")

@MainActor
private final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    private let files = FileManager.default
    private let dataDirectory = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("Xync Upscale for Mac", isDirectory: true)
    private var logURL: URL { dataDirectory.appendingPathComponent("engine.log") }

    private var window: NSWindow!
    private var web: WKWebView!
    private var server: Process?
    private var serverInput: FileHandle?
    private let serverExit = ChildExit()
    private var port: Int?
    private var loaded = false
    private var failed = false
    private var quitting = false
    private var exitCode: Int32 = 1
    private var checking = false
    private var manualCheck = false
    private var updating = false
    private var updatesItem: NSMenuItem!
    private var previousApp: StagedApp?
    private var awaitingConfirmation = afterUpdate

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
        updatesItem = app.addItem(withTitle: "Check for Updates…", action: #selector(checkForUpdates), keyEquivalent: "")
        updatesItem.target = self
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
        if loaded && !updating { web.reload() }
    }

    @objc private func savePNG() {
        guard loaded && !updating else { NSSound.beep(); return }
        web.evaluateJavaScript("""
        (() => {
          const link = document.querySelector('#download[href]');
          if (!link || link.hidden || link.closest('[hidden]')) return false;
          // A new render or preview can temporarily leave the previous PNG in the link.
          if (document.querySelector('#canvas-progress:not([hidden])')) return false;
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
        window.delegate = self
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
        if !smokeTest && !afterUpdate {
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
        process.terminationHandler = { [weak self, serverExit] _ in
            serverExit.signal()
            DispatchQueue.main.async {
                guard let self, !self.quitting else { return }
                self.fail("The local image engine closed unexpectedly. Check the engine log for details.")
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
            decisionHandler(!updating && action.request.url?.path.hasPrefix("/library/") == true ? .download : .cancel)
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
          const errors = window.xyncTestErrors || [];
          for (const id of ['image-queue', 'media-file', 'run']) {
            if (!document.getElementById(id)) errors.push('Missing #' + id);
          }
          if (typeof window.UI?.imageQueue?.refresh !== 'function') errors.push('Queue unavailable');
          if (window.xyncTestErrors) {
            for (const id of ['creativity', 'protect', 'chroma-denoise', 'upscale-deblur', 'models-slot', 'history-toggle']) {
              if (!document.getElementById(id)) errors.push('Missing #' + id);
            }
            const slider = document.getElementById('creativity');
            const buttons = [...document.querySelectorAll('.quality-presets button[data-creativity]')];
            if (buttons.length !== 3) errors.push('Expected three creativity presets');
            for (const [value, label] of [['2', 'Faithful'], ['6', 'Texture'], ['4', 'Balanced']]) {
              const button = buttons.find(item => item.dataset.creativity === value);
              if (!button || !button.textContent.includes(label)) {
                errors.push('Missing preset ' + label);
                continue;
              }
              button.click();
              if (slider?.value !== value || button.getAttribute('aria-pressed') !== 'true') {
                errors.push('Preset failed ' + label);
              }
            }
          }
          return errors.join(', ');
        })()
        """) { [weak self] result, error in
            guard let self, !self.quitting, !self.failed else { return }
            guard let report = result as? String, report.isEmpty else {
                self.fail("Workspace check failed. \(error?.localizedDescription ?? String(describing: result))")
                return
            }
            let initial = !self.loaded
            self.loaded = true
            self.window.contentView?.subviews.filter { $0 !== webView }.forEach { $0.removeFromSuperview() }
            self.window.makeFirstResponder(webView)
            if initial && afterUpdate {
                self.confirmReplacement()
            } else if smokeTest {
                print("PASS Xync WebKit workspace and image queue loaded")
                fflush(stdout)
                self.exitCode = 0
                NSApp.terminate(self)
            } else if initial {
                self.startCheck()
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
        guard frame.isMainFrame, !updating, local(webView.url) else { completionHandler(nil); return }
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
        guard !updating, local(response.url), response.url?.path.hasPrefix("/library/") == true,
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
        if smokeTest || awaitingConfirmation {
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
    func windowShouldClose(_ sender: NSWindow) -> Bool { !updating }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if updating { return .terminateCancel }
        if quitting { return .terminateNow }
        quitting = true
        // AppKit can run its termination loop inside the update's main-actor task.
        // An asynchronous reply on that same queue cannot run until the task returns.
        try? serverInput?.close()
        if let child = server, !serverExit.wait(child, seconds: 3) {
            FileHandle.standardError.write(Data("XyncEngine did not exit after stdin closed. Requesting shutdown.\n".utf8))
            if !serverExit.stop(child) {
                FileHandle.standardError.write(Data("XyncEngine did not confirm shutdown.\n".utf8))
                exitCode = 1
            }
        }
        return .terminateNow
    }

    func applicationWillTerminate(_ notification: Notification) {
        previousApp?.discard()
        for file in transfers.values { try? files.removeItem(at: file.staging) }
        if smokeTest { exit(exitCode) }
    }
}

extension AppDelegate {
    @objc fileprivate func checkForUpdates() {
        guard loaded && !updating else { NSSound.beep(); return }
        manualCheck = true
        if !checking { startCheck() }
    }

    fileprivate func startCheck() {
        checking = true
        updatesItem.title = "Checking for Updates…"
        Task {
            defer {
                checking = false
                manualCheck = false
                updatesItem.title = "Check for Updates…"
            }
            do {
                let available = try await MacUpdate.check()
                guard !quitting && !failed else { return }
                window.subtitle = available.map { "Version \($0.version) available · Check for Updates…" } ?? ""
                guard manualCheck else { return }
                guard let update = available else {
                    let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""
                    notify("Xync is up to date", "Version \(version) is installed.")
                    return
                }
                let alert = NSAlert()
                alert.messageText = "Xync \(update.version) is available"
                let size = ByteCountFormatter.string(fromByteCount: Int64(update.size), countStyle: .file)
                alert.informativeText = "Download \(size) and restart Xync? Your models and History stay on this Mac. Finish any jobs and save unsaved selections first."
                alert.addButton(withTitle: "Update Now")
                alert.addButton(withTitle: "Later")
                if alert.runModal() == .alertFirstButtonReturn { await install(update) }
            } catch {
                if manualCheck { notify("Could not check for updates", error.localizedDescription) }
            }
        }
    }

    private func notify(_ title: String, _ detail: String) {
        guard !quitting else { return }
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = detail
        alert.runModal()
    }

    // Keep requests in the workspace so WebKit supplies its private, HTTP-only session cookie.
    // Explicit strings distinguish a busy queue from HTTP failures and bridge conversion errors.
    private func updateRequest(_ operation: String) async throws -> Bool {
        guard local(web.url), web.url?.path == "/" else {
            throw UpdateFailure("The local workspace is unavailable for \(operation).")
        }
        let script = """
            try {
                const queue = operation === 'queue';
                const url = queue ? '/queue' : '/update/' + operation;
                const headers = window.UI?.imageQueue?.headers;
                if (!/^[a-f0-9]{32}$/.test(headers?.['X-Xync-Client'])) return 'invalid queue key';
                const response = await window.fetch(url, {
                    method: queue ? 'GET' : 'POST',
                    headers, cache: 'no-store', credentials: 'same-origin',
                    signal: AbortSignal.timeout(10000)
                });
                if (operation === 'prepare' && response.status === 409) return 'busy';
                if (!response.ok) return 'HTTP ' + response.status;
                const state = await response.json();
                if (queue && Array.isArray(state.jobs)) return 'ok';
                if (operation === 'prepare' && state.ready === true) return 'ok';
                if (operation === 'release' && state.released === true) return 'ok';
                return 'invalid JSON response shape';
            } catch (error) {
                return 'WebKit ' + error.name + ' ' + error.message;
            }
            """
        // Xcode 16 can select the void overload with a default nil completion handler,
        // even at a try/await call site. Always request the result explicitly.
        let status: String = try await withCheckedThrowingContinuation { reply in
            web.callAsyncJavaScript(script, arguments: ["operation": operation], in: nil, in: .page,
                                    completionHandler: { result in
                switch result {
                case .success(let value):
                    if let text = value as? String {
                        reply.resume(returning: text)
                    } else {
                        reply.resume(throwing: UpdateFailure("WebKit returned no status for \(operation)."))
                    }
                case .failure(let error):
                    reply.resume(throwing: error)
                }
            })
        }
        if status == "busy" { return false }
        guard status == "ok" else { throw UpdateFailure("Local \(operation) check failed (\(status)).") }
        return true
    }

    private func install(_ update: MacUpdate) async {
        guard transfers.isEmpty, window.attachedSheet == nil, !web.isLoading else {
            notify("Xync is busy", "Finish the current operation before updating.")
            return
        }
        updating = true
        let oldTitle = window.subtitle
        window.subtitle = "Downloading and verifying the Mac update…"
        updatesItem.title = "Updating Xync…"
        let panel = NSPanel(contentRect: NSRect(x: 0, y: 0, width: 410, height: 97),
                            styleMask: [.titled], backing: .buffered, defer: false)
        let title = NSTextField(labelWithString: "Downloading and verifying the Mac update…")
        title.frame = NSRect(x: 24, y: 55, width: 366, height: 18)
        let bar = NSProgressIndicator(frame: NSRect(x: 24, y: 20, width: 362, height: 18))
        bar.isIndeterminate = true
        panel.contentView?.addSubview(title)
        panel.contentView?.addSubview(bar)
        window.beginSheet(panel, completionHandler: nil)
        bar.startAnimation(self)
        var stage: StagedApp?
        var attemptedLock = false
        do {
            let prepared = try await update.downloadAndStage()
            stage = prepared
            title.stringValue = "Checking the queue…"
            attemptedLock = true
            guard try await updateRequest("prepare"), transfers.isEmpty, !failed else {
                throw UpdateFailure("Wait for the queue, uploads and exports to finish, then choose Check for Updates again.")
            }
            title.stringValue = "Installing and checking the new version…"
            stage = nil  // install() handles rollback, including a failed swap.
            try await Task.detached {
                try prepared.install { try StagedApp.launchAndConfirm($0) }
            }.value
            previousApp = prepared
            updating = false
            window.endSheet(panel)
            NSApp.terminate(self)
        } catch {
            stage?.discard()
            var message = error.localizedDescription
            if attemptedLock {
                let unlocked = try? await updateRequest("release")
                if unlocked != true { message += " Reopen Xync to resume submissions." }
            }
            updating = false
            window.endSheet(panel)
            window.subtitle = oldTitle
            notify("Xync could not update", message)
            if failed { NSApp.terminate(self) }
        }
    }

    fileprivate func confirmReplacement() {
        Task {
            do {
                _ = try await updateRequest("queue")
                if smokeTest {
                    guard try await updateRequest("prepare"), try await updateRequest("release") else {
                        throw UpdateFailure("The queue did not honor the update lock.")
                    }
                }
                awaitingConfirmation = false
                print("XYNC_READY")
                fflush(stdout)
                if smokeTest {
                    exitCode = 0
                    NSApp.terminate(self)
                } else {
                    window.makeKeyAndOrderFront(nil)
                    NSApp.activate(ignoringOtherApps: true)
                }
            } catch {
                fail(error.localizedDescription)
            }
        }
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
