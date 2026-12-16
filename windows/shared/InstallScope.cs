using System;
using System.IO;
using System.Security.Cryptography;
using System.Text;

namespace Xync
{
    internal static class InstallScope
    {
        public static string For(string root, bool portable)
        {
            if (!portable) return @"Local\XyncUpscale.";
            // A portable setup and its desktop share the same lock per installation.
            string folder = Path.GetFullPath(root).TrimEnd('\\').ToUpperInvariant();
            using (var sha = SHA256.Create())
                return @"Local\XyncUpscale." + BitConverter.ToString(sha.ComputeHash(Encoding.UTF8.GetBytes(folder)), 0, 12) + ".";
        }
    }
}
