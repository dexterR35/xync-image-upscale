import Foundation
import Security
import CryptoKit

@main
struct UpdateTests {
    static func reject(_ action: () throws -> Void) {
        do { try action() } catch { return }
        fatalError("Expected operation to be rejected")
    }

    static func main() {
        do { try runChecks() }
        catch {
            FileHandle.standardError.write(Data("FAIL Mac update test \(error.localizedDescription)\n".utf8))
            exit(1)
        }
    }

    static func runChecks() throws {
        let archive = URL(fileURLWithPath: CommandLine.arguments[1])
        let bytes = try Data(contentsOf: archive, options: .alwaysMapped)
        let fixture = URL(fileURLWithPath: CommandLine.arguments[2], isDirectory: true)
        let version = MacVersion(CommandLine.arguments[3])!
        _ = try MacUpdate.publicKey(Data(contentsOf: fixture.appendingPathComponent("Contents/Resources/update-key.der")))

        #if arch(arm64)
        let platform = "mac-arm64", otherPlatform = "mac-intel", otherArch = "x86_64"
        let filename = "Xync-Upscale-Mac-Kandinsky-AppleSilicon-update.zip"
        let otherFile = "Xync-Upscale-Mac-Kandinsky-Intel-update.zip"
        #else
        let platform = "mac-intel", otherPlatform = "mac-arm64", otherArch = "arm64"
        let filename = "Xync-Upscale-Mac-Kandinsky-Intel-update.zip"
        let otherFile = "Xync-Upscale-Mac-Kandinsky-AppleSilicon-update.zip"
        #endif
        precondition(archive.lastPathComponent == filename && MacUpdate.filename == filename)
        precondition(MacUpdate.maximum == 600 * 1024 * 1024)
        let info = try Data(contentsOf: fixture.appendingPathComponent("Contents/Info.plist"))
        try StagedApp.validateInfo(info, version: version)
        var fields = try PropertyListSerialization.propertyList(from: info, format: nil) as! [String: Any]
        fields["XyncArchitecture"] = otherArch
        let wrongInfo = try PropertyListSerialization.data(fromPropertyList: fields, format: .binary, options: 0)
        reject { try StagedApp.validateInfo(wrongInfo, version: version) }

        precondition(MacVersion("1.10.0")! > MacVersion("1.9.9")!)
        for invalid in ["1.0", "1.0.1.1", "1.2.3-beta", "01.2.3", "1.-1.2", "1.65535.2", "v2.0.0"] {
            precondition(MacVersion(invalid) == nil)
        }
        func row(_ tag: String, _ name: String, _ size: Int) -> [String: Any] {
            ["tag_name": tag, "draft": tag == "mac-v3.0.0", "assets": [
                ["name": name, "size": size, "state": "uploaded"],
                ["name": name + ".sig", "size": 384, "state": "uploaded"]
            ]]
        }
        var rows = ["v9.0.0", "mac-v1.9.9", "mac-v1.10.0", "mac-v1.0.1-beta.1", "mac-v3.0.0"]
            .map { row($0, filename, bytes.count) }
        rows.append(row("mac-v4.0.0", otherFile, bytes.count))
        rows.append(row("mac-v5.0.0", filename, MacUpdate.maximum + 1))
        let json = try JSONSerialization.data(withJSONObject: rows)
        let selected = try MacUpdate.select(json, current: MacVersion("1.8.0")!)
        precondition(selected?.version == MacVersion("1.10.0"))
        let upToDate = try MacUpdate.select(json, current: MacVersion("1.10.0")!)
        precondition(upToDate == nil)

        // The build never needs the release private key. Use a throwaway key for this fixture.
        let attrs: [String:Any] = [kSecAttrKeyType as String: kSecAttrKeyTypeRSA,
                                   kSecAttrKeySizeInBits as String: 3072]
        let signer = SecKeyCreateRandomKey(attrs as CFDictionary, nil)!
        let publicData = SecKeyCopyExternalRepresentation(SecKeyCopyPublicKey(signer)!, nil)! as Data
        let key = try MacUpdate.publicKey(publicData)
        let release = MacUpdate(version: version, size: bytes.count)
        let digest = SHA256.hash(data: bytes).map { String(format: "%02x", $0) }.joined()
        func sign(_ target: String, _ hash: String) -> Data {
            let message = ["Xync-Update-v1", target, version.description, filename,
                           String(bytes.count), hash, ""].joined(separator: "\n")
            return SecKeyCreateSignature(signer, .rsaSignatureMessagePKCS1v15SHA256,
                                         Data(message.utf8) as CFData, nil)! as Data
        }
        let signature = sign(platform, digest)
        try release.verify(archive, signature: signature, key: key)
        reject { try release.verify(archive, signature: sign(otherPlatform, digest), key: key) }
        reject { try release.verify(archive, signature: sign(platform, String(repeating: "0", count: 64)), key: key) }
        reject { try release.verify(archive, signature: Data(repeating: 0, count: 384), key: key) }
        let old = MacUpdate(version: MacVersion(version.description == "0.0.0" ? "0.0.1" : "0.0.0")!, size: bytes.count)
        reject { try old.verify(archive, signature: signature, key: key) }
        for size in [bytes.count - 1, bytes.count + 1] {
            let wrongSize = MacUpdate(version: version, size: size)
            reject { try wrongSize.verify(archive, signature: signature, key: key) }
        }
        print("PASS Mac release selection, architecture, RSA signature, replay and tampering checks")
        fflush(stdout)

        func stageUpdate() throws -> StagedApp {
            let stage = try StagedApp.create(installed: fixture)
            do {
                try FileManager.default.copyItem(at: archive, to: stage.archive)
                try stage.prepare(release: release, signature: signature, key: key)
                return stage
            } catch {
                stage.discard()
                throw error
            }
        }
        // Model storage lives outside the app. A failed or successful swap must leave it untouched.
        let models = fixture.deletingLastPathComponent().appendingPathComponent("models-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: models, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: models) }
        let model = models.appendingPathComponent("ae.safetensors")
        let originals = Data(UUID().uuidString.utf8)
        try originals.write(to: model, options: .withoutOverwriting)
        let marker = fixture.appendingPathComponent("old-version-marker")
        try Data([1]).write(to: marker)
        let retry = try stageUpdate()
        reject {
            try retry.install { _ in
                precondition(!FileManager.default.fileExists(atPath: marker.path))
                throw UpdateFailure("Simulated launch failure")
            }
        }
        precondition(FileManager.default.fileExists(atPath: marker.path))
        let afterRollback = try Data(contentsOf: model)
        precondition(afterRollback == originals)
        print("PASS preserved external weights and rollback after simulated launch failure")
        fflush(stdout)
        let stage = try stageUpdate()
        try stage.install { app in
            precondition(!FileManager.default.fileExists(atPath: marker.path))
            print("Launching the updated app and checking the WebKit queue")
            fflush(stdout)
            try StagedApp.launchAndConfirm(app, checkOnly: true)
        }
        stage.discard()
        let actual = try Data(contentsOf: model)
        precondition(actual == originals)
        print("PASS Mac local model reuse, rollback, atomic replacement, WebKit relaunch and queue lock")
    }
}
