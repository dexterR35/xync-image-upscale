using System;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using Microsoft.Win32;

namespace Xync
{
    internal static class UpdateProof
    {
        internal const string Installer = "Xync-Upscale-Setup-x64.exe";
        internal const string InstallKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\XyncUpscale";
        internal const string AutomaticCheckValue = "CheckForUpdatesOnStartup";
        internal const string ProductId = "Xync-Upscale-9d173269-fd89-4efb-abe5-75f543990cc8";
        internal const int MaxBytes = 40 * 1024 * 1024, SignatureBytes = 384;
        internal static readonly Version Current = new Version(Assembly.GetExecutingAssembly().GetName().Version.ToString(3));

        internal static bool AutomaticChecksEnabled()
        {
            // Older installations have no setting. If reading it fails, leave checks manual.
            try
            {
                using (var key = Registry.CurrentUser.OpenSubKey(InstallKey))
                    return key == null || Object.Equals(key.GetValue(AutomaticCheckValue, 1), 1);
            }
            catch (IOException) { return false; }
            catch (UnauthorizedAccessException) { return false; }
            catch (System.Security.SecurityException) { return false; }
        }

        internal static Version ParseTag(string tag)
        {
            Version version;
            if (tag == null || !Regex.IsMatch(tag, @"\Av[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}\z") ||
                !Version.TryParse(tag.Substring(1), out version) || tag != "v" + version ||
                version.Major > 65534 || version.Minor > 65534 || version.Build > 65534) return null;
            return version;
        }

        internal static byte[] Statement(Version version, byte[] bytes)
        {
            using (var sha = SHA256.Create())
            {
                string hash = BitConverter.ToString(sha.ComputeHash(bytes)).Replace("-", "").ToLowerInvariant();
                return Encoding.UTF8.GetBytes("Xync-Update-v1\nwindows-x64\n" + version + "\n" +
                    Installer + "\n" + bytes.Length.ToString(CultureInfo.InvariantCulture) + "\n" + hash + "\n");
            }
        }

        internal static RSA PublicKey()
        {
            using (var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("update-key.xml"))
            {
                if (stream == null) throw new InvalidDataException("This build has no update verification key.");
                using (var reader = new StreamReader(stream))
                {
                    var key = RSA.Create();
                    key.FromXmlString(reader.ReadToEnd());
                    return key;
                }
            }
        }

        internal static void Verify(Version version, byte[] bytes, byte[] signature, RSA key)
        {
            if (key.KeySize != 3072 || bytes.Length == 0 || bytes.Length > MaxBytes ||
                signature.Length != SignatureBytes ||
                !key.VerifyData(Statement(version, bytes), signature, HashAlgorithmName.SHA256, RSASignaturePadding.Pkcs1))
                throw new InvalidDataException("The update signature is invalid. No changes were made.");
        }

        // Hold the executable read-only from verification through Process.Start().
        internal static FileStream OpenVerified(string file, string signature, Version version)
        {
            var stream = File.Open(file, FileMode.Open, FileAccess.Read, FileShare.Read);
            try
            {
                if (stream.Length > MaxBytes || new FileInfo(signature).Length != SignatureBytes)
                    throw new InvalidDataException("Incorrect update file size.");
                using (var reader = new BinaryReader(stream, Encoding.UTF8, true))
                using (var key = PublicKey())
                    Verify(version, reader.ReadBytes((int)stream.Length), File.ReadAllBytes(signature), key);
                if (AssemblyName.GetAssemblyName(file).Version.ToString(3) != version.ToString())
                    throw new InvalidDataException("The installer version does not match the release.");
                return stream;
            }
            catch { stream.Dispose(); throw; }
        }

        internal static void CheckDirectory(string directory)
        {
            if ((File.GetAttributes(directory) & FileAttributes.ReparsePoint) != 0)
                throw new IOException("Cannot update a linked installation directory.");
        }

        internal static string StagingRoot(string root)
        {
            CheckDirectory(root);
            string path = root;
            foreach (string part in new[] { "app", ".install", "updates" })
            {
                path = Path.Combine(path, part);
                Directory.CreateDirectory(path);
                CheckDirectory(path);
            }
            return path;
        }

        internal static string Signal(string folder)
        {
            Guid id;
            if (!Guid.TryParseExact(Path.GetFileName(folder), "N", out id))
                throw new InvalidDataException("Unexpected update folder.");
            return @"Local\XyncUpscale.Update." + id.ToString("N") + ".";
        }
    }
}
