using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Threading;
using Microsoft.Win32;

namespace Xync
{
    // Only the running, registered desktop may request this path. It never
    // executes install.ps1, imports a runtime or provisions optional models.
    internal static class AppUpdate
    {
        internal static void Run(string root, int parentId)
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
                ready.Set();
                if (!apply.WaitOne(30000) || !desktop.WaitForExit(60000))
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

        sealed class Replacement
        {
            internal string Target, New, Backup;

            internal void Install()
            {
                if (File.Exists(Target))
                {
                    UpdateProof.CheckDirectory(Target);
                    File.Replace(New, Target, Backup);
                }
                else File.Move(New, Target);
            }

            internal void Undo()
            {
                if (File.Exists(Backup)) File.Replace(Backup, Target, null);
                else File.Delete(Target);
            }
        }

        static string Destination(string app, string name)
        {
            string[] parts = name.Split('/', '\\');
            if (parts.Any(p => p.Length == 0 || p.StartsWith(".") || p.EndsWith(".") || p.Trim() != p ||
                               p.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0) ||
                (parts.Length > 1 && !new[] { "web", "windows", "workflows", "comfy_nodes" }.Contains(parts[0])))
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

        internal static void Apply(string root, string folder, ZipArchive zip, Action commit)
        {
            string app = Path.Combine(root, "app");
            UpdateProof.CheckDirectory(app);
            string stage = Path.Combine(folder, "stage-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(stage);
            UpdateProof.CheckDirectory(stage);
            var targets = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            var files = new List<Replacement>();
            int applied = 0;
            try
            {
                // All writes are on the same volume. Stage the complete payload
                // before changing any installed file. The EXE and manifest go last.
                foreach (var entry in zip.Entries.OrderBy(e => e.FullName == "Xync Upscale.exe"))
                {
                    string path = Destination(app, entry.FullName);
                    if (!targets.Add(path)) throw new InvalidDataException("Duplicate package file.");
                    string id = Path.Combine(stage, files.Count.ToString());
                    var replacement = new Replacement { Target = path, New = id + ".new", Backup = id + ".bak" };
                    files.Add(replacement);
                    entry.ExtractToFile(replacement.New, false);
                }
                var manifest = new Replacement { Target = Path.Combine(root, "package.txt"),
                    New = Path.Combine(stage, "package.new"), Backup = Path.Combine(stage, "package.bak") };
                files.Add(manifest);
                File.WriteAllLines(manifest.New, zip.Entries.Select(e => e.FullName));

                foreach (var file in files)
                {
                    file.Install();
                    applied++;
                }
                commit();
            }
            catch (Exception failed)
            {
                var errors = new List<Exception> { failed };
                for (int i = applied - 1; i >= 0; i--)
                {
                    try { files[i].Undo(); }
                    catch (Exception rollback) { errors.Add(rollback); }
                }
                if (errors.Count != 1)
                    throw new AggregateException("Update interrupted. Please run Repair / update. Backups are in " + stage, errors);
                Clean(files, stage);
                throw new IOException("The previous version was restored. " + failed.Message, failed);
            }
            Clean(files, stage);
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
