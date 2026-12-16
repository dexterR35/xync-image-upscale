import Foundation
import Security
import CryptoKit
import Darwin

struct UpdateFailure: LocalizedError {
    let errorDescription: String?
    init(_ reason: String) { errorDescription = reason }
}

// A Process invokes its termination handler independently of the AppKit main queue.
// Bound both the cooperative exit and any forced cleanup of our own child.
final class ChildExit: Sendable {
    private let ended = DispatchSemaphore(value: 0)

    func signal() { ended.signal() }

    func wait(_ child: Process, seconds: TimeInterval) -> Bool {
        !child.isRunning || ended.wait(timeout: .now() + seconds) == .success || !child.isRunning
    }

    func stop(_ child: Process) -> Bool {
        guard child.isRunning else { return true }
        child.terminate()
        if wait(child, seconds: 2) { return true }
        if child.isRunning && child.processIdentifier > 1 {
            _ = Darwin.kill(child.processIdentifier, SIGKILL)
        }
        return wait(child, seconds: 1)
    }
}

struct MacVersion: Comparable, CustomStringConvertible {
    let description: String
    private let parts: [Int]

    init?(_ text: String) {
        let fields = text.split(separator: ".", omittingEmptySubsequences: false)
        guard fields.count == 3 else { return nil }
        let numbers = fields.compactMap { Int($0) }
        guard numbers.count == 3, numbers.allSatisfy({ (0...65534).contains($0) }),
              numbers.map({ String($0) }).joined(separator: ".") == text else { return nil }
        parts = numbers
        description = text
    }

    static func < (lhs: Self, rhs: Self) -> Bool { lhs.parts.lexicographicallyPrecedes(rhs.parts) }
}

// Never follow an arbitrary asset URL from the API. Only GitHub's HTTPS release CDN is eligible.
private final class GitHubDownload: NSObject, URLSessionDataDelegate, @unchecked Sendable {
    // Each request owns a session with a serial delegate queue. Only the delegate
    // accesses the mutable transfer state until the completion callback resumes.
    private let limit: Int
    private let file: FileHandle?
    private let result: CheckedContinuation<Data, Error>
    private var received = 0
    private var content = Data()
    private var failure: Error?

    private init(limit: Int, file: FileHandle?, result: CheckedContinuation<Data, Error>) {
        self.limit = limit
        self.file = file
        self.result = result
        super.init()
    }

    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        let hosts = ["release-assets.githubusercontent.com", "objects.githubusercontent.com",
                     "github-releases.githubusercontent.com"]
        guard task.originalRequest?.url?.host == "github.com", let url = request.url,
              url.scheme == "https", hosts.contains(url.host ?? ""),
              url.port == nil || url.port == 443, url.user == nil, url.password == nil else {
            completionHandler(nil)
            return
        }
        completionHandler(request)
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask,
                    didReceive response: URLResponse,
                    completionHandler: @escaping (URLSession.ResponseDisposition) -> Void) {
        guard let http = response as? HTTPURLResponse, http.statusCode == 200,
              response.expectedContentLength <= Int64(limit) else {
            failure = UpdateFailure("GitHub could not provide the requested update. Please try again later.")
            completionHandler(.cancel)
            return
        }
        completionHandler(.allow)
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        guard failure == nil else { return }
        do {
            guard data.count <= limit - received else {
                throw UpdateFailure("The update exceeded its size limit.")
            }
            if let file { try file.write(contentsOf: data) }
            else { content.append(data) }
            received += data.count
        } catch {
            failure = error
            dataTask.cancel()
        }
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        session.finishTasksAndInvalidate()
        if let problem = failure ?? error { result.resume(throwing: problem) }
        else { result.resume(returning: content) }
    }

    static func get(_ url: URL, limit: Int, to destination: URL? = nil) async throws -> Data {
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 25
        config.timeoutIntervalForResource = destination == nil ? 90 : 1800
        config.httpShouldSetCookies = false
        config.urlCredentialStorage = nil
        config.urlCache = nil
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData)
        request.setValue("Xync-Upscale-Mac", forHTTPHeaderField: "User-Agent")
        let output = try destination.map { path -> FileHandle in
            try Data().write(to: path, options: .withoutOverwriting)
            return try FileHandle(forWritingTo: path)
        }
        do {
            let data: Data = try await withCheckedThrowingContinuation { result in
                let delegate = GitHubDownload(limit: limit, file: output, result: result)
                let session = URLSession(configuration: config, delegate: delegate, delegateQueue: nil)
                session.dataTask(with: request).resume()
            }
            try output?.close()
            return data
        } catch {
            try? output?.close()
            throw error
        }
    }
}

struct MacUpdate {
    #if arch(arm64)
    static let architecture = "arm64"
    static let platform = "mac-arm64"
    static let filename = "Xync-Upscale-Mac-Kandinsky-AppleSilicon-update.zip"
    #elseif arch(x86_64)
    static let architecture = "x86_64"
    static let platform = "mac-intel"
    static let filename = "Xync-Upscale-Mac-Kandinsky-Intel-update.zip"
    #else
    #error("Unsupported Xync Mac architecture")
    #endif
    static let maximum = 600 * 1024 * 1024
    static let repository = "dexterR35/xync-image-upscale"
    let version: MacVersion
    let size: Int

    private struct Release: Decodable {
        struct Asset: Decodable { let name: String; let size: Int; let state: String }
        let tag_name: String
        let draft: Bool
        let assets: [Asset]
    }

    static func select(_ json: Data, current: MacVersion) throws -> Self? {
        let releases = try JSONDecoder().decode([Release].self, from: json)
        var latest: MacUpdate?
        for item in releases where !item.draft && item.tag_name.hasPrefix("mac-v") {
            guard let candidate = MacVersion(String(item.tag_name.dropFirst(5))),
                  candidate > (latest?.version ?? current) else { continue }
            let assets = item.assets.filter { $0.name == filename && $0.state == "uploaded" }
            let signatures = item.assets.filter { $0.name == filename + ".sig" && $0.state == "uploaded" }
            guard assets.count == 1, (1...maximum).contains(assets[0].size),
                  signatures.count == 1, signatures[0].size == 384 else { continue }
            latest = Self(version: candidate, size: assets[0].size)
        }
        return latest
    }

    static func check() async throws -> Self? {
        guard let value = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String,
              let version = MacVersion(value) else { throw UpdateFailure("Could not read the installed version.") }
        let url = URL(string: "https://api.github.com/repos/\(repository)/releases?per_page=100")!
        return try select(try await GitHubDownload.get(url, limit: 8 * 1024 * 1024), current: version)
    }

    private func digest(_ archive: URL) throws -> String {
        let input = try FileHandle(forReadingFrom: archive)
        defer { try? input.close() }
        var hash = SHA256()
        var remaining = size
        while let block = try input.read(upToCount: 1024 * 1024), !block.isEmpty {
            guard block.count <= remaining else { throw UpdateFailure("The update exceeded its size limit.") }
            hash.update(data: block)
            remaining -= block.count
        }
        guard remaining == 0 else { throw UpdateFailure("The update download was incomplete.") }
        return hash.finalize().map { String(format: "%02x", $0) }.joined()
    }

    static func publicKey(_ data: Data) throws -> SecKey {
        let attrs = [kSecAttrKeyType as String: kSecAttrKeyTypeRSA,
                     kSecAttrKeyClass as String: kSecAttrKeyClassPublic]
        guard let key = SecKeyCreateWithData(data as CFData, attrs as CFDictionary, nil),
              SecKeyGetBlockSize(key) == 384 else { throw UpdateFailure("Invalid update verification key.") }
        return key
    }

    func verify(_ archive: URL, signature: Data, key: SecKey) throws {
        guard (1...Self.maximum).contains(size), signature.count == 384 else {
            throw UpdateFailure("Invalid update size or signature length.")
        }
        let hash = try digest(archive)
        let message = "Xync-Update-v1\n\(Self.platform)\n\(version)\n\(Self.filename)\n\(size)\n\(hash)\n"
        guard SecKeyVerifySignature(key, .rsaSignatureMessagePKCS1v15SHA256,
                                    Data(message.utf8) as CFData, signature as CFData, nil) else {
            throw UpdateFailure("Signature verification failed. The downloaded update was rejected.")
        }
    }

    func downloadAndStage() async throws -> StagedApp {
        let key = try Self.publicKey(Data(contentsOf: Bundle.main.resourceURL!.appendingPathComponent("update-key.der")))
        let link = "https://github.com/\(Self.repository)/releases/download/mac-v\(version)/\(Self.filename)"
        let signature = try await GitHubDownload.get(URL(string: link + ".sig")!, limit: 384)
        let stage = try StagedApp.create(installed: Bundle.main.bundleURL)
        do {
            _ = try await GitHubDownload.get(URL(string: link)!, limit: size, to: stage.archive)
            try stage.prepare(release: self, signature: signature, key: key)
            return stage
        } catch {
            stage.discard()
            throw error
        }
    }
}

struct StagedApp {
    let installed: URL
    let directory: URL
    var archive: URL { directory.appendingPathComponent("update.zip") }
    var replacement: URL { directory.appendingPathComponent("Xync Upscale.app", isDirectory: true) }

    private static func run(_ tool: String, _ arguments: [String]) throws {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: tool)
        process.arguments = arguments
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        let exit = ChildExit()
        process.terminationHandler = { _ in exit.signal() }
        try process.run()
        guard exit.wait(process, seconds: 120) else {
            _ = exit.stop(process)
            throw UpdateFailure("Timed out running \(tool) while preparing the update.")
        }
        guard process.terminationStatus == 0 else {
            throw UpdateFailure("The update could not be unpacked or its app signature was invalid.")
        }
    }

    private static func validateTree(_ bundle: URL) throws {
        // Python.framework contains legitimate relative symlinks. No link may escape the new app.
        let root = bundle.standardizedFileURL.path
        let fm = FileManager.default
        guard bundle.resolvingSymlinksInPath().path == root,
              let tree = fm.enumerator(at: bundle, includingPropertiesForKeys: [.isSymbolicLinkKey]) else {
            throw UpdateFailure("The app archive is invalid.")
        }
        for case let file as URL in tree {
            if try file.resourceValues(forKeys: [.isSymbolicLinkKey]).isSymbolicLink == true {
                let link = try fm.destinationOfSymbolicLink(atPath: file.path)
                guard !link.hasPrefix("/"), file.resolvingSymlinksInPath().path.hasPrefix(root + "/") else {
                    throw UpdateFailure("The app archive contains an unsafe link.")
                }
            }
        }
    }

    static func create(installed app: URL) throws -> Self {
        let fm = FileManager.default
        let parent = app.deletingLastPathComponent().resolvingSymlinksInPath()
        let installed = parent.appendingPathComponent(app.lastPathComponent, isDirectory: true)
        guard installed.pathExtension == "app", installed.resolvingSymlinksInPath().path == installed.path,
              !installed.path.contains("/AppTranslocation/"), !installed.path.hasPrefix("/Volumes/"),
              fm.isWritableFile(atPath: parent.path) else {
            throw UpdateFailure("Move Xync to a writable Applications folder, then check for updates again.")
        }
        let stage = Self(installed: installed,
                         directory: parent.appendingPathComponent(".xync-\(UUID().uuidString)", isDirectory: true))
        try fm.createDirectory(at: stage.directory, withIntermediateDirectories: false,
                               attributes: [.posixPermissions: 0o700])
        return stage
    }

    static func validateInfo(_ info: Data, version: MacVersion) throws {
        let plist = try PropertyListSerialization.propertyList(from: info, format: nil) as? [String: Any]
        guard plist?["CFBundleIdentifier"] as? String == "com.xync.upscale.macbeta",
              plist?["CFBundleShortVersionString"] as? String == version.description,
              plist?["CFBundleExecutable"] as? String == "Xync",
              plist?["XyncArchitecture"] as? String == MacUpdate.architecture else {
            throw UpdateFailure("The downloaded Mac app does not match this processor or the requested release.")
        }
    }

    func prepare(release: MacUpdate, signature: Data, key: SecKey) throws {
        try release.verify(archive, signature: signature, key: key)
        try Self.run("/usr/bin/ditto", ["-x", "-k", archive.path, directory.path])
        try FileManager.default.removeItem(at: archive)
        try Self.validateTree(replacement)
        let info = try Data(contentsOf: replacement.appendingPathComponent("Contents/Info.plist"))
        try Self.validateInfo(info, version: release.version)
        try Self.run("/usr/bin/codesign", ["--verify", "--deep", "--strict", replacement.path])
    }

    func discard() {
        // Only a private sibling directory created by this update is eligible for cleanup.
        guard directory.lastPathComponent.hasPrefix(".xync-"),
              directory.deletingLastPathComponent().path == installed.deletingLastPathComponent().path,
              directory.resolvingSymlinksInPath().path == directory.path else { return }
        try? FileManager.default.removeItem(at: directory)
    }

    func exchange() throws {
        // Single filesystem operation. Either the original or the replacement always exists.
        guard renamex_np(installed.path, replacement.path, UInt32(RENAME_SWAP)) == 0 else {
            throw UpdateFailure("macOS could not replace Xync. Check write access to Applications.")
        }
    }

    func install(launch: (URL) throws -> Void) throws {
        do { try exchange() }
        catch { discard(); throw error }
        do {
            try launch(installed)
        } catch {
            let reason = error.localizedDescription
            do { try exchange() }
            catch {
                // Preserve both copies if the filesystem no longer permits the rollback.
                throw UpdateFailure("The new app failed to start. Your previous app is at \(replacement.path).")
            }
            discard()
            throw UpdateFailure("\(reason) The previous version has been restored.")
        }
    }

    static func launchAndConfirm(_ app: URL, checkOnly: Bool = false) throws {
        let child = Process()
        child.executableURL = app.appendingPathComponent("Contents/MacOS/Xync")
        child.arguments = checkOnly ? ["--updated", "--smoke-test"] : ["--updated"]
        child.currentDirectoryURL = app.deletingLastPathComponent()
        let receipt = Pipe()
        child.standardOutput = receipt
        if !checkOnly { child.standardError = FileHandle.nullDevice }
        child.standardInput = FileHandle.nullDevice
        let exit = ChildExit()
        child.terminationHandler = { _ in exit.signal() }
        if checkOnly { FileHandle.standardError.write(Data("Checking updated WebKit workspace and queue…\n".utf8)) }
        try child.run()
        // The new host acknowledges only once WebKit has loaded the live, local queue.
        let handle = receipt.fileHandleForReading
        let end = ProcessInfo.processInfo.systemUptime + 75
        var buffer = Data()
        var failure = "The new app did not confirm startup within 75 seconds."
        while ProcessInfo.processInfo.systemUptime < end {
            var descriptor = pollfd(fd: handle.fileDescriptor, events: Int16(POLLIN), revents: 0)
            if poll(&descriptor, 1, 200) > 0 {
                let data = handle.availableData
                if data.isEmpty {
                    failure = "The new app closed its startup channel before confirming readiness."
                    break
                }
                buffer.append(data)
                if buffer == Data("XYNC_READY\n".utf8) {
                    if checkOnly {
                        FileHandle.standardError.write(Data("Queue and update lock confirmed. Checking shutdown…\n".utf8))
                        guard exit.wait(child, seconds: 12) else {
                            failure = "WebKit confirmed readiness but the test app did not quit within 12 seconds."
                            break
                        }
                        if child.terminationStatus != 0 {
                            throw UpdateFailure("Update smoke test exited with status \(child.terminationStatus).")
                        }
                    }
                    return
                }
                if buffer.count > 1024 || buffer.contains(10) {
                    failure = "Unexpected startup reply from the new app."
                    break
                }
            } else if !child.isRunning {
                failure = "The new app exited with status \(child.terminationStatus) before confirming startup."
                break
            }
        }
        if !exit.stop(child) { failure += " The new app did not confirm termination." }
        throw UpdateFailure(failure)
    }
}
