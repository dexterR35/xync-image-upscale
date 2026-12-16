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
        let archive = try Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[1]))
        let fixture = URL(fileURLWithPath: CommandLine.arguments[2], isDirectory: true)
        let version = MacVersion(CommandLine.arguments[3])!
        _ = try MacUpdate.publicKey(Data(contentsOf: fixture.appendingPathComponent("Contents/Resources/update-key.der")))

        precondition(MacVersion("1.10.0")! > MacVersion("1.9.9")!)
        for invalid in ["1.0", "1.0.1.1", "1.2.3-beta", "01.2.3", "1.-1.2", "1.65535.2", "v2.0.0"] {
            precondition(MacVersion(invalid) == nil)
        }
        let rows: [[String:Any]] = ["v9.0.0", "mac-v1.9.9", "mac-v1.10.0", "mac-v1.0.1-beta.1", "mac-v3.0.0"].map { tag in
            ["tag_name": tag, "draft": tag == "mac-v3.0.0", "assets": [
                ["name": MacUpdate.filename, "size": archive.count, "state": "uploaded"],
                ["name": MacUpdate.filename + ".sig", "size": 384, "state": "uploaded"]
            ]]
        }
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
        let release = MacUpdate(version: version, size: archive.count)
        let digest = SHA256.hash(data: archive).map { String(format: "%02x", $0) }.joined()
        let message = ["Xync-Update-v1", "mac-intel", version.description, "Xync-Upscale-Mac-Intel-update.zip",
                       String(archive.count), digest, ""].joined(separator: "\n")
        let signature = SecKeyCreateSignature(signer, .rsaSignatureMessagePKCS1v15SHA256,
                                               Data(message.utf8) as CFData, nil)! as Data
        try release.verify(archive, signature: signature, key: key)
        var wrong = archive
        wrong[0] ^= 1
        reject { try release.verify(wrong, signature: signature, key: key) }
        reject { try release.verify(archive, signature: Data(repeating: 0, count: 384), key: key) }
        let old = MacUpdate(version: MacVersion(version.description == "0.0.0" ? "0.0.1" : "0.0.0")!, size: archive.count)
        reject { try old.verify(archive, signature: signature, key: key) }
        print("PASS Mac release selection, RSA signature, replay and tampering checks")
        fflush(stdout)

        let model = fixture.appendingPathComponent("Contents/Resources/Engine/general.bin")
        let originals = try Data(contentsOf: model)
        try Data([1]).write(to: model)
        reject { _ = try StagedApp.prepare(archive: archive, installed: fixture, version: version) }
        try originals.write(to: model)
        let marker = fixture.appendingPathComponent("old-version-marker")
        try Data([1]).write(to: marker)
        let retry = try StagedApp.prepare(archive: archive, installed: fixture, version: version)
        reject {
            try retry.install { _ in
                precondition(!FileManager.default.fileExists(atPath: marker.path))
                throw UpdateFailure("Simulated launch failure")
            }
        }
        precondition(FileManager.default.fileExists(atPath: marker.path))
        print("PASS incompatible model rejection and rollback after simulated launch failure")
        fflush(stdout)
        let stage = try StagedApp.prepare(archive: archive, installed: fixture, version: version)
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
