using System;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Web.Script.Serialization;

namespace Xync
{
    internal static class UpdateTests
    {
        static void Expect(bool ok, string description)
        {
            if (!ok) throw new Exception("FAIL " + description);
            Console.WriteLine("PASS " + description);
        }

        static object Release(string tag, bool draft = false, bool beta = false, bool signed = true)
        {
            return new
            {
                tag_name = tag, draft = draft, prerelease = beta,
                assets = new[] {
                    new { name = UpdateProof.Installer, state = "uploaded", size = 123456 },
                    new { name = signed ? UpdateProof.Installer + ".sig" : "missing", state = "uploaded", size = 384 }
                }
            };
        }

        static void FeedTests()
        {
            var json = new JavaScriptSerializer();
            string releases = json.Serialize(new[] {
                Release("v1.9.9"), Release("mac-v9.0.0"), Release("v1.10.2"),
                Release("v1.10.1"), Release("v3.0.0", draft:true), Release("v4.0.0", beta:true),
                Release("v2.0.0", signed:false), Release("v2.0.0-beta.1")
            });
            var current = new Version(1,10,2);
            Expect(UpdateService.Find(releases, new Version(1,9,9)) == current, "highest numeric stable Windows version with both assets");
            Expect(UpdateService.Find(releases, current) == null, "skip current and older versions");
            Expect(UpdateService.Find(releases, new Version(6,0,0)) == null, "never downgrade");
            foreach (string invalid in new[] { "v1.01.0", "v65535.0.0", "1.2.3", "v1.2.3.4", "v1.2.3\n", "v1.0.0/foo", "v0.0.-1" })
                Expect(UpdateProof.ParseTag(invalid) == null, "reject malformed version " + invalid.Trim());
        }

        static void CryptoTests()
        {
            using (var actual = UpdateProof.PublicKey())
                Expect(actual.KeySize == 3072, "pinned public key");
            var ephemeral = new CspParameters(24) { Flags = CspProviderFlags.CreateEphemeralKey };
            using (var privateKey = new RSACryptoServiceProvider(3072, ephemeral))
            {
                var version = new Version(1,10,1);
                var input = Encoding.UTF8.GetBytes("abc");
                var statement = UpdateProof.Statement(version, input);
                Expect(Encoding.UTF8.GetString(statement) ==
                    "Xync-Update-v1\nwindows-x64\n1.10.1\nXync-Upscale-Setup-x64.exe\n3\n" +
                    "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad\n", "canonical signature payload");
                var signature = privateKey.SignData(statement, HashAlgorithmName.SHA256, RSASignaturePadding.Pkcs1);
                using (var verifier = RSA.Create())
                {
                    verifier.FromXmlString(privateKey.ToXmlString(false));
                    UpdateProof.Verify(version, input, signature, verifier);
                    Expect(true, "valid signed update");
                    Reject(() => UpdateProof.Verify(new Version(1,10,2), input, signature, verifier), "version substitution");
                    using (var actual = UpdateProof.PublicKey())
                        Reject(() => UpdateProof.Verify(version, input, signature, actual), "untrusted signer");
                    input[0]++;
                    Reject(() => UpdateProof.Verify(version, input, signature, verifier), "modified executable");
                    input[0]--;
                    signature[0]++;
                    Reject(() => UpdateProof.Verify(version, input, signature, verifier), "modified signature");
                }
            }
        }

        static void Reject(Action operation, string description)
        {
            try { operation(); }
            catch (InvalidDataException) { Expect(true, "reject " + description); return; }
            throw new Exception("Expected rejection: " + description);
        }

        static void Replace(string root, string staging, Action commit, params string[] paths)
        {
            Simulate(root, staging, commit, paths);
        }

        static void Simulate(string root, string staging, Action commit, string[] paths,
            Action<string> staged = null, Action replaced = null)
        {
            using (var data = new MemoryStream())
            {
                using (var output = new ZipArchive(data, ZipArchiveMode.Create, true))
                    foreach (string name in paths)
                        using (var writer = new StreamWriter(output.CreateEntry(name).Open())) writer.Write("new");
                using (var zip = new ZipArchive(data, ZipArchiveMode.Read)) AppUpdate.Apply(root, staging, zip, commit, staged, replaced);
            }
        }

        static void ExpectRestored(string root, string reason)
        {
            string app = Path.Combine(root, "app");
            Expect(File.ReadAllText(Path.Combine(root, "package.txt")) == "old" &&
                   File.ReadAllText(Path.Combine(app, "Xync Upscale.exe")) == "old" &&
                   File.ReadAllText(Path.Combine(app, "server.py")) == "old" &&
                   !File.Exists(Path.Combine(app, "web/queue.js")), "full rollback after " + reason);
        }

        static void InstallTests(string payload)
        {
            string root = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "fixture-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(root);
            try
            {
                string app = Path.Combine(root, "app");
                string staging = UpdateProof.StagingRoot(root);
                string[] preserved = { "app/input/photo.png", "app/output/result.png", "profile/Preferences",
                    "app/analytics.jsonl", "app/.runtime/bin/ffmpeg.exe", "app/.runtime/preview-libs/pyvips.dll",
                    "app/.runtime/models/photo.onnx", "ComfyUI_windows_portable/ComfyUI/models/model.safetensors",
                    "ComfyUI_windows_portable/python_embeded/python.exe" };
                foreach (string file in preserved.Concat(new[] { "app/Xync Upscale.exe", "app/server.py", "package.txt" }))
                {
                    string path = Path.Combine(root, file);
                    Directory.CreateDirectory(Path.GetDirectoryName(path));
                    File.WriteAllText(path, "old");
                }
                string[] names = { "Xync Upscale.exe", "server.py", "web/queue.js" };
                string log = Path.Combine(root, "update.log");
                string exe = Path.Combine(app, "Xync Upscale.exe");
                foreach (bool remove in new[] { true, false })
                {
                    Action<string> interrupt = delegate(string path) {
                        if (remove) File.Delete(path);
                        else File.WriteAllText(path, "bad"); // same size, different bytes
                    };
                    try
                    {
                        Simulate(root, staging, () => { throw new Exception("Committed invalid bytes"); },
                            names, stage => interrupt(Path.Combine(stage, "2.new")));
                        throw new Exception("Accepted damaged staging");
                    }
                    catch (AppUpdate.Interrupted ex)
                    {
                        Expect(ex.Message.Contains("Xync Upscale.exe") && ex.Message.Contains("did not replace") &&
                            ex.Message.Contains(remove ? "missing" : "validation"), "diagnose staged file " + (remove ? "loss" : "corruption"));
                    }
                    ExpectRestored(root, "staging failure");
                    try
                    {
                        Simulate(root, staging, () => { throw new Exception("Committed invalid bytes"); },
                            names, null, () => interrupt(exe));
                        throw new Exception("Accepted damaged installation");
                    }
                    catch (AppUpdate.Interrupted ex)
                    {
                        Expect(ex.Message.Contains("Checking installed files") && ex.Message.Contains("restored and verified"),
                            "verify rollback after installed file " + (remove ? "loss" : "corruption"));
                    }
                    ExpectRestored(root, "installed file verification");
                }
                string text = File.ReadAllText(log);
                Expect(text.Contains("2.new = Xync Upscale.exe (3 bytes, SHA-256") && !text.Contains(root),
                    "log maps staging ID to original file and hash without private paths");
                Expect(UpdateDiagnostics.FailureMessage(new System.ComponentModel.Win32Exception(225), "").Contains("security") &&
                    UpdateDiagnostics.FailureMessage(new UnauthorizedAccessException("private"), "").Contains("denied") &&
                    UpdateDiagnostics.FailureMessage(new Exception("secret"), "fallback") == "fallback", "safe error guidance");
                using (File.Open(log, FileMode.Open, FileAccess.Read, FileShare.None))
                {
                    try { Replace(root, staging, () => { throw new IOException("Registration failed"); }, names); }
                    catch (AppUpdate.Interrupted) { }
                }
                ExpectRestored(root, "an error with the log locked");
                File.WriteAllText(log, new String('x', 524288));
                UpdateDiagnostics.Log(root, "Fresh log");
                Expect(new FileInfo(log).Length < 100, "bound log size");
                // Simulate an executable still held by another process. The
                // application code and new web asset have already been written.
                using (File.Open(Path.Combine(app, "Xync Upscale.exe"), FileMode.Open, FileAccess.Read, FileShare.Read))
                {
                    try
                    {
                        Replace(root, staging, delegate { }, names);
                        throw new Exception("Replaced a locked executable");
                    }
                    catch (IOException) { }
                }
                ExpectRestored(root, "a locked executable");
                try
                {
                    Replace(root, staging, () => { throw new IOException("Registration failed"); }, names);
                    throw new Exception("Did not report transaction error");
                }
                catch (IOException) { }
                ExpectRestored(root, "a registration error");
                foreach (var path in new[] { "../unrelated", "web/../../outside", "input/photo.png", "output/result.png", ".runtime/models/photo.onnx" })
                {
                    try { Replace(root, staging, delegate { }, path); throw new Exception("Unexpected package path accepted"); }
                    catch (IOException) { }
                }
                File.WriteAllText(Path.Combine(app, "deblur.py"), "local edits");
                Replace(root, staging, delegate { }, names);
                Expect(File.ReadAllText(Path.Combine(app, "deblur.py")) == "local edits", "preserve locally modified scripts");
                Expect(names.All(path => File.ReadAllText(Path.Combine(app, path)) == "new"), "app-only install");
                if (payload != null)
                {
                    using (var zip = ZipFile.OpenRead(payload))
                    {
                        AppUpdate.Apply(root, staging, zip, delegate { });
                        var installed = File.ReadAllLines(Path.Combine(root, "package.txt"));
                        Expect(installed.SequenceEqual(zip.Entries.Select(e => e.FullName)) &&
                            installed.All(p => File.Exists(Path.Combine(app, p))), "complete application package and manifest");
                        string[] scripts = { "WebView.ps1", "Uninstall.ps1", "install.ps1", "install-hash.ps1", "install-avif.ps1" };
                        Expect(scripts.All(installed.Contains), "repair and uninstall scripts retained");
                        Expect(new[] { "LICENSE", "SOURCE.txt", "docs/MODEL-LICENSES.md", "docs/THIRD-PARTY-NOTICES.md",
                            "docs/PRIVACY.md", "docs/CODE-SIGNING.md", "comfy_nodes/xync_chroma/__init__.py" }.All(installed.Contains)
                            && !installed.Any(p => p.Contains("deblur") || p.Contains("rsfnet")), "license notices and supported modules only");
                        Expect(AssemblyName.GetAssemblyName(Path.Combine(app, "Xync Upscale.exe")).Version.ToString(3) ==
                            UpdateProof.Current.ToString(), "desktop executable matches the tested version");
                    }
                }
                Expect(preserved.All(path => File.ReadAllText(Path.Combine(root, path)) == "old"), "models, runtime, media and preferences preserved");
                Expect(!Directory.EnumerateFileSystemEntries(staging).Any(), "transaction cleanup");
                File.WriteAllText(exe, "previous");
                File.WriteAllText(Path.Combine(app, "server.py"), "previous");
                string stagePath = null;
                try
                {
                    Simulate(root, staging, () => {
                        File.Delete(Path.Combine(stagePath, "2.bak"));
                        File.WriteAllText(Path.Combine(stagePath, "0.bak"), "tampered");
                        throw new IOException("Cannot register");
                    }, names, dir => stagePath = dir);
                    throw new Exception("Ignored missing backup");
                }
                catch (AppUpdate.Interrupted ex)
                {
                    Expect(ex.Message.Contains("Recovery is incomplete") && !ex.Message.Contains("restored") &&
                        File.ReadAllText(exe) == "new" && File.ReadAllText(Path.Combine(app, "server.py")) == "new" &&
                        File.Exists(Path.Combine(stagePath, "0.bak")), "never delete the installed EXE or claim recovery with invalid backups");
                }
            }
            finally
            {
                // Only the fresh, uniquely named test fixture next to this test executable.
                if (new DirectoryInfo(root).Parent.FullName.TrimEnd('\\') == AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\') &&
                    Path.GetFileName(root).StartsWith("fixture-")) Directory.Delete(root, true);
            }
        }

        public static void Main(string[] args)
        {
            if (args.Length == 4 && args[0] == "--verify")
            {
                var version = UpdateProof.ParseTag("v" + args[1]);
                if (version == null) throw new ArgumentException("Expected version X.Y.Z");
                using (UpdateProof.OpenVerified(args[2], args[3], version)) Expect(true, "release signature and version");
                return;
            }
            if (args.Length == 2 && args[0] == "--payload") { InstallTests(args[1]); return; }
            if (args.Length != 0) throw new ArgumentException("Unknown test option");
            FeedTests();
            CryptoTests();
            InstallTests(null);
        }
    }
}
