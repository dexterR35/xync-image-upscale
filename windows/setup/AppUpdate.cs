using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using Microsoft.Win32;

namespace Xync
{
    // Only the running, registered desktop may request this path. It never
    // executes install.ps1, imports a runtime or provisions optional models.
    internal static class AppUpdate
    {
        internal static void Run(string root, int parentId, Action handoff)
        {
            if (String.IsNullOrEmpty(root) ||
                !String.Equals(Path.GetFileName(root), "Xync Upscale", StringComparison.OrdinalIgnoreCase) ||
                File.ReadAllText(Path.Combine(root, ".xync-desktop")) != UpdateProof.ProductId ||
                !File.Exists(Path.Combine(root, "ComfyUI_windows_portable", "python_embeded", "python.exe")))
                throw new IOException("The installation is incomplete. Run Xync Upscale Setup to repair it.");

            string installer = Assembly.GetExecutingAssembly().Location;
            string folder = Path.GetDirectoryName(installer);
            string staging = UpdateProof.StagingRoot(root);
            if (!String.Equals(Path.GetDirectoryName(folder), staging, StringComparison.OrdinalIgnoreCase) ||
                Path.GetFileName(installer) != UpdateProof.Installer)
                throw new InvalidDataException("This update must be started by Xync Upscale.");
            UpdateProof.CheckDirectory(folder);
            string signal = UpdateProof.Signal(folder);
            string exe = Path.Combine(root, "app", "Xync Upscale.exe");
            using (var desktop = Process.GetProcessById(parentId))
            using (var ready = EventWaitHandle.OpenExisting(signal + "Ready"))
            using (var apply = EventWaitHandle.OpenExisting(signal + "Apply"))
            using (UpdateProof.OpenVerified(installer, installer + ".sig", UpdateProof.Current))
            using (var key = Registry.CurrentUser.OpenSubKey(UpdateProof.InstallKey, true))
            using (var data = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload"))
            using (var zip = new ZipArchive(data, ZipArchiveMode.Read))
            {
                if (key == null || !String.Equals(desktop.MainModule.FileName, exe, StringComparison.OrdinalIgnoreCase) ||
                    new Version(AssemblyName.GetAssemblyName(exe).Version.ToString(3)) >= UpdateProof.Current ||
                    zip.GetEntry("Xync Upscale.exe") == null || zip.GetEntry("server.py") == null)
                    throw new InvalidDataException("Xync could not verify the installed version or package.");
                UpdateDiagnostics.Log(root, "Setup verified the update signature and version. Waiting for the desktop.");
                ready.Set();
                if (!apply.WaitOne(30000)) throw new IOException("The desktop cancelled the update.");
                handoff();
                if (!desktop.WaitForExit(60000))
                    throw new IOException("The desktop did not exit. Your installed files are unchanged.");

                Mutex active;
                if (Mutex.TryOpenExisting(InstallScope.For(root, false) + "Desktop", out active))
                {
                    active.Dispose();
                    throw new IOException("Xync is running. Please close it and try again.");
                }
                Apply(root, folder, zip, delegate
                {
                    if (AssemblyName.GetAssemblyName(exe).Version.ToString(3) != UpdateProof.Current.ToString())
                        throw new InvalidDataException("Installed application version mismatch.");
                    // DisplayIcon, shortcuts, profile and UninstallString all keep their original paths.
                    key.SetValue("DisplayVersion", UpdateProof.Current.ToString(3));
                });
            }
        }

        internal sealed class Interrupted : IOException
        {
            internal Interrupted(string message, Exception cause) : base(message, cause) { }
        }

        static string Hash(Stream stream)
        {
            using (var sha = SHA256.Create())
                return BitConverter.ToString(sha.ComputeHash(stream)).Replace("-", "");
        }

        static string Fingerprint(string path)
        {
            try
            {
                UpdateProof.CheckDirectory(path);
                using (var input = File.OpenRead(path)) return Hash(input);
            }
            catch (FileNotFoundException) { return null; }
        }

        sealed class Replacement
        {
            internal string Name, Target, New, Backup, Expected, Original;
            internal bool Installed;

            internal void Verify(string path)
            {
                string actual = Fingerprint(path);
                if (actual == null) throw new FileNotFoundException("Missing package file.");
                if (actual != Expected) throw new InvalidDataException("SHA-256 mismatch.");
            }

            internal void Install()
            {
                if (Original != null)
                {
                    UpdateProof.CheckDirectory(Target);
                    File.Replace(New, Target, Backup);
                }
                else File.Move(New, Target);
                Installed = true;
            }

            internal void Undo()
            {
                string current = Fingerprint(Target);
                if (current == Original) return;
                if (Original == null)
                {
                    // A failed Move may have encountered a file we don't own.
                    if (Installed && current == Expected) File.Delete(Target);
                    return;
                }
                if (Fingerprint(Backup) != Original)
                    throw new IOException("The backup is missing or has changed.");
                if (current == null) File.Move(Backup, Target);
                else File.Replace(Backup, Target, null);
            }
        }

        static string Destination(string app, string name)
        {
            string[] parts = name.Split('/', '\\');
            if (parts.Any(p => p.Length == 0 || p.StartsWith(".") || p.EndsWith(".") || p.Trim() != p ||
                               p.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0) ||
                (parts.Length > 1 && !new[] { "web", "windows", "workflows", "comfy_nodes", "docs" }.Contains(parts[0])))
                throw new InvalidDataException("Unsafe application update path.");
            string folder = app;
            for (int i = 0; i < parts.Length - 1; i++)
            {
                folder = Path.Combine(folder, parts[i]);
                Directory.CreateDirectory(folder);
                UpdateProof.CheckDirectory(folder);
            }
            return Path.Combine(folder, parts[parts.Length - 1]);
        }

        internal static void Apply(string root, string folder, ZipArchive zip, Action commit
#if UPDATE_TESTS
            , Action<string> staged = null, Action replaced = null
#endif
        )
        {
            string app = Path.Combine(root, "app");
            UpdateProof.CheckDirectory(app);
            string stage = Path.Combine(folder, "stage-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(stage);
            UpdateProof.CheckDirectory(stage);
            var targets = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            var files = new List<Replacement>();
            int attempted = 0;
            string phase = "Extracting", name = "";
            try
            {
                // Hash the trusted payload, independently of whatever survives on disk.
                foreach (var entry in zip.Entries.OrderBy(e => e.FullName == "Xync Upscale.exe"))
                {
                    name = "";
                    string path = Destination(app, entry.FullName);
                    name = entry.FullName;
                    if (!targets.Add(path)) throw new InvalidDataException("Duplicate package file.");
                    string id = Path.Combine(stage, files.Count.ToString());
                    var file = new Replacement { Name = name, Target = path, New = id + ".new", Backup = id + ".bak" };
                    files.Add(file);
                    using (var input = entry.Open()) file.Expected = Hash(input);
                    UpdateDiagnostics.Log(root, Path.GetFileName(file.New) + " = " + name + " (" + entry.Length +
                        " bytes, SHA-256 " + file.Expected + ")");
                    entry.ExtractToFile(file.New, false);
                }
                name = "package.txt";
                byte[] listing = Encoding.UTF8.GetBytes(String.Concat(zip.Entries.Select(e => e.FullName + Environment.NewLine)));
                var manifest = new Replacement { Name = name, Target = Path.Combine(root, name),
                    New = Path.Combine(stage, "package.new"), Backup = Path.Combine(stage, "package.bak") };
                files.Add(manifest);
                using (var data = new MemoryStream(listing)) manifest.Expected = Hash(data);
                File.WriteAllBytes(manifest.New, listing);
#if UPDATE_TESTS
                if (staged != null) staged(stage);
#endif
                phase = "Checking staged files";
                foreach (var file in files)
                {
                    name = file.Name;
                    file.Verify(file.New);
                    file.Original = Fingerprint(file.Target);
                }

                UpdateDiagnostics.Log(root, "All staged files verified. Installing the application.");
                phase = "Replacing";
                foreach (var file in files)
                {
                    name = file.Name;
                    // Include the current file even if Replace fails partway through.
                    attempted++;
                    file.Install();
                }
#if UPDATE_TESTS
                if (replaced != null) replaced();
#endif
                phase = "Checking installed files";
                foreach (var file in files)
                {
                    name = file.Name;
                    file.Verify(file.Target);
                }
                name = "";
                phase = "Registering the update";
                commit();
                UpdateDiagnostics.Log(root, "Verified and installed Xync Upscale " + UpdateProof.Current + ".");
            }
            catch (Exception failed)
            {
                string context = phase + (name.Length > 0 ? " (" + name + ")" : "");
                string reason = failed is FileNotFoundException || failed is DirectoryNotFoundException ?
                    "A required file is missing. Check security alerts and quarantine history, or contact your administrator." :
                    failed is InvalidDataException ? "A package file failed validation. Check security alerts and contact support." :
                    UpdateDiagnostics.FailureMessage(failed, "Setup could not complete this step. Check security alerts and folder permissions.");
                UpdateDiagnostics.Log(root, context + " failed (" + failed.GetType().Name + ", 0x" +
                    failed.HResult.ToString("X8") + "). " + reason);
                for (int i = attempted - 1; i >= 0; i--)
                {
                    try { files[i].Undo(); }
                    catch (Exception error)
                    {
                        UpdateDiagnostics.Log(root, "Rollback failed for " + files[i].Name + " (" +
                            error.GetType().Name + ", 0x" + error.HResult.ToString("X8") + ").");
                    }
                }
                bool restored = true;
                // Confirm every old file or absence, including targets not reached by the install loop.
                if (attempted > 0) foreach (var file in files)
                {
                    try { if (Fingerprint(file.Target) == file.Original) continue; }
                    catch (Exception) { }
                    restored = false;
                    UpdateDiagnostics.Log(root, "Could not verify previous file state for " + file.Name + ".");
                }
                string result = attempted == 0 ? "Setup did not replace any installed files." :
                    restored ? "The previous application files were restored and verified." :
                    "Recovery is incomplete. Keep the remaining backups and use Repair / update in Setup.";
                UpdateDiagnostics.Log(root, result);
                if (restored) Clean(files, stage);
                else UpdateDiagnostics.Log(root, "Recovery folder under app\\.install\\updates: " +
                    Path.GetFileName(folder) + "\\" + Path.GetFileName(stage));
                throw new Interrupted(context + " failed.\r\n" + reason + "\r\n\r\n" + result, failed);
            }
            Clean(files, stage);
            RetireLegacyScripts(root);
        }

        // Only after a successful update or repair. Match the exact 1.0.1–1.0.4 scripts
        // (LF or CRLF). Leave local modifications, model downloads and history alone.
        internal static void RetireLegacyScripts(string root)
        {
            Retire(root, "deblur.py", "70857d468d95fb9b94e8e4d2941bde0ca1cf1a34c1e9a5075ede8c2696bc18ec",
                "fd6973faa98547ddea8c2f9355e840218b2b18d4fe011b1db782691515bdcee6");
            Retire(root, "rsfnet.py", "aca29232cadd3022faccbedbf0eacfb215368100a446b6ca0eb5ecdc8994d142",
                "59a1b555141370b1ddb937d666dd2313fc0f500d37905b0847144dcc5f5f5d03");
            Retire(root, "comfy_nodes/xync_deblur/__init__.py", "a5fc2a0091066dc317123fc28fdd0684b17351323a832dd8e6f300c9d25a36c5",
                "287fefddfa08d2dfaa15c9c846cb8ff052f74e178f2f22e92228d7850b41ad45");
        }

        static void Retire(string root, string name, string lf, string crlf)
        {
            try
            {
                string path = Path.Combine(root, "app");
                foreach (string part in name.Split('/'))
                {
                    if (!Directory.Exists(path)) return;
                    UpdateProof.CheckDirectory(path);
                    path = Path.Combine(path, part);
                }
                string hash = Fingerprint(path);
                if (hash == null) return;
                if (hash.Equals(lf, StringComparison.OrdinalIgnoreCase) || hash.Equals(crlf, StringComparison.OrdinalIgnoreCase))
                    File.Delete(path);
                else UpdateDiagnostics.Log(root, "Preserved modified legacy script " + name + ".");
            }
            catch (Exception) { UpdateDiagnostics.Log(root, "Could not remove inactive legacy script " + name + "."); }
        }

        static void Clean(List<Replacement> files, string stage)
        {
            try
            {
                foreach (var file in files) { File.Delete(file.New); File.Delete(file.Backup); }
                Directory.Delete(stage, false);
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }
    }
}
