using System;
using System.IO;
using System.Text;
using System.Runtime.InteropServices;
using Microsoft.Web.WebView2.Core;

internal static class Hardware {
    [DllImport("nvcuda.dll")] static extern int cuInit(uint flags);
    [DllImport("nvcuda.dll")] static extern int cuDeviceGet(out int device, int index);
    [DllImport("nvcuda.dll")] static extern int cuDeviceComputeCapability(out int major, out int minor, int device);
    [DllImport("nvcuda.dll")] static extern int cuDeviceGetName(StringBuilder name, int length, int device);
    [DllImport("nvcuda.dll")] static extern int cuDeviceTotalMem_v2(out ulong bytes, int device);
    [DllImport("nvcuda.dll")] static extern int cuDriverGetVersion(out int version);
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode)] static extern IntPtr LoadLibrary(string path);
    [DllImport("kernel32.dll")] static extern bool FreeLibrary(IntPtr module);

    internal static int Check() {
        var report = new StringBuilder();
        bool passed = true;
        try {
            int device, major, minor, driver;
            ulong memory;
            var name = new StringBuilder(160);
            if (cuInit(0) != 0 || cuDeviceGet(out device,0) != 0 ||
                cuDeviceGetName(name,name.Capacity,device) != 0 ||
                cuDeviceComputeCapability(out major,out minor,device) != 0 ||
                cuDeviceTotalMem_v2(out memory,device) != 0 || cuDriverGetVersion(out driver) != 0)
                throw new Exception("Check your NVIDIA driver and restart Windows.");
            report.AppendFormat("{0}    /    {1:0.0} GB VRAM\r\n",name,memory/1073741824.0);
            report.AppendFormat("Compute capability {0}.{1}    /    CUDA driver {2}.{3}\r\n",major,minor,driver/1000,(driver%1000)/10);
            if (major < 8) throw new Exception("An NVIDIA GPU with native BF16 support is required.");
            if (driver < 13000) throw new Exception("Update the NVIDIA driver for CUDA 13 support.");
        } catch (Exception ex) {
            passed = false;
            report.AppendLine(ex is DllNotFoundException ? "No NVIDIA driver found. Install the NVIDIA graphics driver." : ex.Message);
        }
        try {
            report.AppendLine("\r\nMicrosoft Edge WebView2    /    " + CoreWebView2Environment.GetAvailableBrowserVersionString());
        } catch {
            passed = false;
            report.AppendLine("Install Microsoft Edge WebView2 Runtime.");
        }
        foreach (var lib in new[] {"msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll"}) {
            IntPtr module = LoadLibrary(Path.Combine(Environment.SystemDirectory, lib));
            if (module == IntPtr.Zero) {
                passed = false;
                report.AppendLine("Install Microsoft Visual C++ Redistributable x64. Missing " + lib);
                break;
            }
            FreeLibrary(module);
            if (lib == "vcruntime140_1.dll") report.AppendLine("Microsoft Visual C++ x64    /    Ready");
        }
        File.WriteAllText(Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"system-check.txt"),report.ToString(),Encoding.ASCII);
        return passed ? 0 : 1;
    }
}

