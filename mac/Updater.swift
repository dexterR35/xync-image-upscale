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
private final class GitHubDownload: NSObject, URLSessionTaskDelegate {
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

    static func get(_ url: URL, limit: Int) async throws -> Data {
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 25
        config.timeoutIntervalForResource = 180
        config.httpShouldSetCookies = false
        config.urlCredentialStorage = nil
        let client = URLSession(configuration: config, delegate: GitHubDownload(), delegateQueue: nil)
        defer { client.invalidateAndCancel() }
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData)
        request.setValue("Xync-Upscale-Mac", forHTTPHeaderField: "User-Agent")
        let (bytes, response) = try await client.bytes(for: request)
        guard let http = response as? HTTPURLResponse, http.statusCode == 200,
              response.expectedContentLength <= Int64(limit) else {
            throw UpdateFailure("GitHub could not provide the requested update. Please try again later.")
        }
        var content = Data()
        content.reserveCapacity(min(limit, Int(max(0, response.expectedContentLength))))
        for try await byte in bytes {
            guard content.count < limit else { throw UpdateFailure("The update exceeded its size limit.") }
            content.append(byte)
        }
        return content
    }
}

struct MacUpdate {
    static let filename = "Xync-Upscale-Mac-Intel-update.zip"
    static let maximum = 100 * 1024 * 1024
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

    static func digest(_ data: Data) -> String {
        SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }

    static func publicKey(_ data: Data) throws -> SecKey {
        let attrs = [kSecAttrKeyType as String: kSecAttrKeyTypeRSA,
                     kSecAttrKeyClass as String: kSecAttrKeyClassPublic]
        guard let key = SecKeyCreateWithData(data as CFData, attrs as CFDictionary, nil),
              SecKeyGetBlockSize(key) == 384 else { throw UpdateFailure("Invalid update verification key.") }
        return key
    }

    func verify(_ data: Data, signature: Data, key: SecKey) throws {
        let message = "Xync-Update-v1\nmac-intel\n\(version)\n\(Self.filename)\n\(size)\n\(Self.digest(data))\n"
        guard data.count == size, signature.count == 384,
              SecKeyVerifySignature(key, .rsaSignatureMessagePKCS1v15SHA256,
                                    Data(message.utf8) as CFData, signature as CFData, nil) else {
            throw UpdateFailure("Signature verification failed. The downloaded update was rejected.")
        }
    }

    func downloadAndStage() async throws -> StagedApp {
        let key = try Self.publicKey(Data(contentsOf: Bundle.main.resourceURL!.appendingPathComponent("update-key.der")))
        let link = "https://github.com/\(Self.repository)/releases/download/mac-v\(version)/\(Self.filename)"
        let signature = try await GitHubDownload.get(URL(string: link + ".sig")!, limit: 384)
        let data = try await GitHubDownload.get(URL(string: link)!, limit: size)
        try verify(data, signature: signature, key: key)
        return try StagedApp.prepare(archive: data, installed: Bundle.main.bundleURL, version: version)
    }
}

struct StagedApp {
    let installed: URL
    let directory: URL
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

    static func prepare(archive: Data, installed app: URL, version: MacVersion) throws -> Self {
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
        do {
            let zip = stage.directory.appendingPathComponent("verified.zip")
            try archive.write(to: zip, options: .withoutOverwriting)
            try run("/usr/bin/ditto", ["-x", "-k", zip.path, stage.directory.path])
            try fm.removeItem(at: zip)
            try validateTree(stage.replacement)
            let info = try Data(contentsOf: stage.replacement.appendingPathComponent("Contents/Info.plist"))
            let plist = try PropertyListSerialization.propertyList(from: info, format: nil) as? [String: Any]
            guard plist?["CFBundleIdentifier"] as? String == "com.xync.upscale.macbeta",
                  plist?["CFBundleShortVersionString"] as? String == version.description,
                  plist?["CFBundleExecutable"] as? String == "Xync" else {
                throw UpdateFailure("The downloaded Mac app does not match the requested release.")
            }

            let model = "Contents/Resources/Engine/general.bin"
            let from = installed.appendingPathComponent(model)
            let to = stage.replacement.appendingPathComponent(model)
            let expected = try String(contentsOf: stage.replacement.appendingPathComponent(model + ".sha256"),
                                      encoding: .utf8).trimmingCharacters(in: .whitespacesAndNewlines)
            guard !fm.fileExists(atPath: to.path), to.deletingLastPathComponent().resolvingSymlinksInPath().path == to.deletingLastPathComponent().path,
                  from.resolvingSymlinksInPath().path == from.path,
                  try from.resourceValues(forKeys: [.isRegularFileKey]).isRegularFile == true,
                  try MacUpdate.digest(Data(contentsOf: from)) == expected else {
                throw UpdateFailure("The installed model is missing or incompatible. Use the full Mac disk image.")
            }
            try fm.copyItem(at: from, to: to)
            try run("/usr/bin/codesign", ["--verify", "--deep", "--strict", stage.replacement.path])
            return stage
        } catch {
            stage.discard()
            throw error
        }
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
