using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text.RegularExpressions;
using System.Threading;
using Microsoft.Win32;

namespace Xync
{
    internal sealed class Install
    {
        internal const string Name = "Xync Upscale";
        internal const string Key = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\XyncUpscale";
        const string Marker = ".xync-desktop";
        const string PortableMarker = ".xync-portable";
        internal bool Portable, PreferCuda12;
        const string ProductId = "Xync-Upscale-9d173269-fd89-4efb-abe5-75f543990cc8";
        internal static readonly string Existing = Registry.GetValue(@"HKEY_CURRENT_USER\" + Key, "InstallLocation", null) as string;
        internal string Root = Existing ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", Name);
        internal string SourceComfy, SourceRuntime;
        internal bool Video, Int8, Retouch, Deblur, DesktopLink = true;
        internal HardwareReport Pc;
        internal string Runtime { get { return PreferCuda12 ? "cu126" : Pc.Runtime; } }
        internal Action<string> Progress = delegate { };
        internal string Exe { get { return Path.Combine(App, Name + ".exe"); } }
        string App { get { return Path.Combine(Root, "app"); } }
        string Engine { get { return Path.Combine(Root, "ComfyUI_windows_portable"); } }
        internal string LogPath { get { return Path.Combine(Root, "setup.log"); } }
        internal int Capacity { get { return 18 + (Video ? 11 : 0) + (Int8 ? 4 : 0) + (Retouch || Deblur ? 1 : 0); } }
        static readonly string Shell = Path.Combine(Environment.SystemDirectory, @"WindowsPowerShell\v1.0\powershell.exe");
        readonly object outputLock = new object();
        readonly Queue<string> recent = new Queue<string>();
        StreamWriter log;

        bool IsOwned(string path)
        {
            string marker = Path.Combine(path, Portable ? PortableMarker : Marker);
            return File.Exists(marker) && File.ReadAllText(marker) == ProductId;
        }

        void Prepare()
        {
            if (Pc == null || !Pc.Compatible) throw new InvalidOperationException("CUDA preflight failed.");
            if (PreferCuda12 && Pc.Capability >= 100)
                throw new InvalidOperationException("This GPU needs the current CUDA runtime. Omit --cuda12.");
            if (Pc.Capability < 75 && (Video || Int8))
                throw new InvalidOperationException("Select the standard image tools on GTX 10 series. INT8 and video require a newer GPU.");
            Root = Path.GetFullPath(Root).TrimEnd('\\');
            if (Existing != null && !Portable && !Existing.Equals(Root, StringComparison.OrdinalIgnoreCase))
                throw new IOException("Uninstall the existing copy before changing the install location.");
            if (Portable && Existing != null && (Root + "\\").StartsWith(Existing + "\\", StringComparison.OrdinalIgnoreCase))
                throw new IOException("Choose a separate folder for the portable installation.");
            // Embedded Python includes deeply nested torch headers, also during staged extraction.
            if (!String.Equals(Path.GetFileName(Root), Name, StringComparison.OrdinalIgnoreCase) || Root.StartsWith(@"\\") || Root.Length > 70)
                throw new IOException("Choose a local path of 70 characters or fewer ending in " + Name + ".");
            var drive = new DriveInfo(Path.GetPathRoot(Root));
            if (drive.DriveType != DriveType.Fixed || drive.DriveFormat != "NTFS")
                throw new IOException("Choose an internal NTFS drive for the Windows runtime.");
            if (Directory.Exists(Root))
            {
                if ((File.GetAttributes(Root) & FileAttributes.ReparsePoint) != 0 || !IsOwned(Root))
                    throw new IOException("This folder already exists and does not belong to Xync. Choose another location.");
            }
            else
            {
                if (drive.AvailableFreeSpace < ((long)Capacity << 30))
                    throw new IOException("Please choose a drive with at least " + Capacity + " GB free.");
                // A custom install drive can have shared write permissions. Protect the private engine and history.
                var acl = new DirectorySecurity();
                acl.SetAccessRuleProtection(true, false);
                var user = WindowsIdentity.GetCurrent().User;
                foreach (var id in new[] { user, new SecurityIdentifier(WellKnownSidType.LocalSystemSid, null),
                                              new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid, null) })
                    acl.AddAccessRule(new FileSystemAccessRule(id, FileSystemRights.FullControl,
                        InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit, PropagationFlags.None, AccessControlType.Allow));
                Directory.CreateDirectory(Root, acl);
                File.WriteAllText(Path.Combine(Root, Portable ? PortableMarker : Marker), ProductId);
            }
            Directory.CreateDirectory(App);
        }

        void Message(string line)
        {
            if (String.IsNullOrWhiteSpace(line)) return;
            lock (outputLock)
            {
                string text = line.Trim();
                if (text.StartsWith("#") || Regex.IsMatch(text, @"^[-= ]+>|^\d+(\.\d+)?%$"))
                {
                    var match = Regex.Match(text, @"\d+(\.\d+)?%$");
                    if (match.Success) Progress(match.Value);
                    return;
                }
                log.WriteLine("{0:T}  {1}", DateTime.Now, text);
                if (recent.Count == 5) recent.Dequeue();
                recent.Enqueue(text);
                Progress(text);
            }
        }

        static string Quote(string path)
        {
            if (path.IndexOf('"') >= 0) throw new ArgumentException("Invalid path.");
            return "\"" + path.TrimEnd('\\') + "\"";
        }

        void RunScript(string script, string args, CancellationToken token)
        {
            token.ThrowIfCancellationRequested();
            string command = "-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File " + Quote(Path.Combine(App, script)) + args;
            var start = new ProcessStartInfo(Shell, command)
            {
                WorkingDirectory = App, CreateNoWindow = true, UseShellExecute = false,
                RedirectStandardOutput = true, RedirectStandardError = true
            };
            start.EnvironmentVariables["CUDA_VISIBLE_DEVICES"] = Pc.DeviceId;
            start.EnvironmentVariables["XYNC_CUDA_BUILD"] = Runtime;
            start.EnvironmentVariables["XYNC_GPU_NAME"] = Pc.Gpu;
            start.EnvironmentVariables["PSModulePath"] = Path.Combine(Path.GetDirectoryName(Shell), "Modules");
            start.EnvironmentVariables["XYNC_CUDA_VERIFIED"] = "1";
            using (var job = new ChildJob())
            using (var child = new Process { StartInfo = start })
            {
                child.OutputDataReceived += (s, e) => Message(e.Data);
                child.ErrorDataReceived += (s, e) => Message(e.Data);
                child.Start();
                job.Add(child);
                child.BeginOutputReadLine();
                child.BeginErrorReadLine();
                using (token.Register(job.Dispose)) child.WaitForExit();
                token.ThrowIfCancellationRequested();
                if (child.ExitCode != 0)
                    throw new IOException("Setup stopped during " + script + ".\n" + String.Join("\n", recent));
            }
        }

        void Provision(CancellationToken token)
        {
            Message("== Checking Windows components");
            RunScript("WebView.ps1", "", token);
            string args = " -Desktop -ComfyDir " + Quote(Engine);
            if (SourceComfy != null) args += " -SourceComfyDir " + Quote(SourceComfy);
            if (SourceRuntime != null) args += " -SourceRuntimeDir " + Quote(SourceRuntime);
            if (Video) args += " -IncludeVideo";
            if (Retouch) args += " -IncludeRSFNet";
            if (Deblur) args += " -IncludeDeMoE";
            args += Int8 ? " -IncludeInt8" : " -SkipInt8";
            RunScript("install.ps1", args, token);
            if (!File.Exists(Path.Combine(Engine, @"python_embeded\python.exe")) || !File.Exists(Exe))
                throw new IOException("Runtime verification failed.");
        }

        internal void Run(CancellationToken token)
        {
            recent.Clear();
            Mutex active;
            if (Mutex.TryOpenExisting(InstallScope.For(Root, Portable) + "Desktop", out active))
            {
                active.Dispose();
                throw new InvalidOperationException("Close Xync Upscale before running setup.");
            }
            Prepare();
            using (log = new StreamWriter(LogPath, true) { AutoFlush = true })
            using (var data = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload"))
            using (var zip = new ZipArchive(data, ZipArchiveMode.Read))
            {
                Message("== Installing Xync Upscale");
                Message(Pc.Gpu + " / SM " + Pc.Capability + " / CUDA driver " + Pc.Cuda + " / runtime " + Runtime);
                var saved = new Dictionary<string, byte[]>();
                try
                {
                    foreach (var entry in zip.Entries)
                    {
                        token.ThrowIfCancellationRequested();
                        string dest = Path.GetFullPath(Path.Combine(App, entry.FullName));
                        if (!dest.StartsWith(App + "\\", StringComparison.OrdinalIgnoreCase))
                            throw new InvalidDataException("Invalid package path.");
                        Directory.CreateDirectory(Path.GetDirectoryName(dest));
                        saved.Add(dest, File.Exists(dest) ? File.ReadAllBytes(dest) : null);
                        entry.ExtractToFile(dest, true);
                    }
                    Provision(token);
                    token.ThrowIfCancellationRequested();
                    if (!Portable)
                    {
                        Message("== Adding Windows shortcuts");
                        Register(zip.Entries.Select(e => e.FullName));
                    }
                }
                catch (Exception ex)
                {
                    // Roll back only packaged files. Keep verified weights and partial downloads for retry.
                    Message(ex.Message);
                    foreach (var file in saved)
                    {
                        if (file.Value == null) File.Delete(file.Key);
                        else File.WriteAllBytes(file.Key, file.Value);
                    }
                    throw;
                }
                Message("== Xync Upscale is ready");
            }
        }

        void Shortcut(Environment.SpecialFolder folder, List<string> created)
        {
            string path = Path.Combine(Environment.GetFolderPath(folder), Name + ".lnk");
            dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell", true));
            dynamic link = shell.CreateShortcut(path);
            if (File.Exists(path))
            {
                if (!String.Equals(link.TargetPath, Exe, StringComparison.OrdinalIgnoreCase))
                    throw new IOException("A different shortcut already uses " + path);
                return;
            }
            link.TargetPath = Exe;
            link.WorkingDirectory = App;
            link.IconLocation = Exe + ",0";
            link.Description = Name;
            link.Save();
            created.Add(path);
        }

        void Register(IEnumerable<string> files)
        {
            var created = new List<string>();
            try
            {
                Shortcut(Environment.SpecialFolder.Programs, created);
                if (DesktopLink) Shortcut(Environment.SpecialFolder.DesktopDirectory, created);
                File.WriteAllLines(Path.Combine(Root, "package.txt"), files);
                RegisterWindows();
            }
            catch
            {
                foreach (string link in created) File.Delete(link);
                if (Existing == null) Registry.CurrentUser.DeleteSubKey(Key, false);
                throw;
            }
        }

        void RegisterWindows()
        {
            using (var key = Registry.CurrentUser.CreateSubKey(Key))
            {
                key.SetValue("DisplayName", Name);
                key.SetValue("Publisher", "Xync");
                key.SetValue("DisplayVersion", ApplicationVersion);
                key.SetValue("DisplayIcon", Exe);
                key.SetValue("InstallLocation", Root);
                key.SetValue("NoModify", 1);
                key.SetValue("NoRepair", 1);
                key.SetValue("UninstallString", Quote(Shell) +
                    " -NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File " + Quote(Path.Combine(App, "Uninstall.ps1")));
            }
        }

        internal static string ApplicationVersion
        {
            get { return Assembly.GetExecutingAssembly().GetName().Version.ToString(3); }
        }
    }
}
