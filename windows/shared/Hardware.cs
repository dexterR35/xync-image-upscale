using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using Microsoft.Win32;

namespace Xync
{
    internal sealed class HardwareReport
    {
        public bool Compatible;
        public string Error = "";
        public string Cpu = "Unknown processor";
        public long RamMiB;
        public string Gpu = "No compatible GPU";
        public long VramMiB;
        public string Cuda = "Unavailable";
        public string Runtime = "";
        public int Capability;
        public int DeviceOrdinal = -1;
        public string DeviceId = "";
    }

    // Both setup and the desktop host use the same check. No toolkit, Python,
    // WMI service or external command line utility is required to run it.
    internal static class Hardware
    {
        const string DriverAdvice = "Update your NVIDIA driver and restart Windows. Xync requires CUDA 12.6 or later, or 13.0 or later for Blackwell.";
        const string NoGpu = "No CUDA device is visible. Enable a supported NVIDIA GPU and check its driver.";

        public static HardwareReport Check()
        {
            var report = new HardwareReport();
            try
            {
                var version = new WindowsVersion { Size = Marshal.SizeOf(typeof(WindowsVersion)) };
                SystemInfo system;
                GetNativeSystemInfo(out system);
                if (!Environment.Is64BitProcess || system.Architecture != 9 /* AMD64 */ ||
                    RtlGetVersion(ref version) != 0 || version.Build < 17134)
                {
                    report.Error = "Xync requires x64 Windows 10 version 1803 or later, or x64 Windows 11.";
                    return report;
                }

                var memory = new MemoryStatus { Size = Marshal.SizeOf(typeof(MemoryStatus)) };
                if (GlobalMemoryStatusEx(ref memory))
                    report.RamMiB = memory.PhysicalBytes >> 20;
                try
                {
                    var name = Registry.GetValue(@"HKEY_LOCAL_MACHINE\HARDWARE\DESCRIPTION\System\CentralProcessor\0",
                        "ProcessorNameString", null) as string;
                    if (!String.IsNullOrWhiteSpace(name)) report.Cpu = name.Trim();
                }
                catch (IOException) { }
                catch (UnauthorizedAccessException) { } // CPU name is informational.
                catch (System.Security.SecurityException) { }
                return CheckCuda(report, new CudaDriver());
            }
            catch (Exception ex)
            {
                report.Error = "Could not check this computer. " + ex.Message;
                return report;
            }
        }

        // Select the PyTorch build by the device architecture AND the newest
        // CUDA API supported by the driver. New drivers also run older builds.
        static string SelectRuntime(int sm, int version)
        {
            if (version < 12060) return "";
            if (sm == 60 || sm == 61 || sm == 62 || sm == 70 || sm == 72)
                return "cu126"; // Pascal and Volta kernels were removed in CUDA 13.
            if (sm >= 75 && sm < 100 && sm != 87)
                return version >= 13000 ? "cu130" : "cu126";
            // Windows cu130 supports sm_100 and sm_120 families. Exclude Jetson.
            if (version >= 13000 && ((sm >= 100 && sm < 110 && sm != 101) || (sm >= 120 && sm < 130)))
                return "cu130";
            return "";
        }

        internal static HardwareReport CheckCuda(HardwareReport report, CudaDriver driver)
        {
            try
            {
                int version = driver.Initialize();
                report.Cuda = (version / 1000) + "." + (version % 1000 / 10);
                if (version < 12060)
                {
                    report.Error = "The driver supports CUDA " + report.Cuda + ". " + DriverAdvice;
                    return report;
                }

                int count = driver.Count();
                string problem = NoGpu;
                for (int index = 0; index < count; index++)
                {
                    try
                    {
                        var device = driver.Describe(index);
                        int sm = device.Capability;
                        string runtime = SelectRuntime(sm, version);
                        if (runtime.Length == 0)
                        {
                            problem = version < 13000 && SelectRuntime(sm, 13000) == "cu130"
                                ? device.Name + " requires a newer driver. " + DriverAdvice
                                : device.Name + " has unsupported compute capability " + sm / 10 + "." + sm % 10 +
                                    ". Use a supported NVIDIA GPU from Pascal through Blackwell.";
                            continue;
                        }
                        if (device.MemoryMiB <= 0 || device.MemoryMiB < report.VramMiB ||
                            (device.MemoryMiB == report.VramMiB && sm <= report.Capability)) continue;

                        // A listed GPU can still be prohibited, busy or otherwise unusable.
                        driver.TestContext(device.Handle);
                        report.Gpu = device.Name;
                        report.VramMiB = device.MemoryMiB;
                        report.DeviceOrdinal = index;
                        report.DeviceId = device.Id;
                        report.Runtime = runtime;
                        report.Capability = sm;
                    }
                    catch (InvalidOperationException ex)
                    {
                        problem = "GPU " + index + " could not start. " + ex.Message;
                    }
                }
                report.Compatible = report.DeviceOrdinal >= 0;
                if (!report.Compatible) report.Error = problem;
            }
            catch (DllNotFoundException) { report.Error = "The NVIDIA CUDA driver is missing. " + DriverAdvice; }
            catch (EntryPointNotFoundException) { report.Error = "The NVIDIA driver is incomplete. " + DriverAdvice; }
            catch (BadImageFormatException) { report.Error = "The NVIDIA driver could not be loaded. " + DriverAdvice; }
            catch (InvalidOperationException ex) { report.Error = ex.Message; }
            return report;
        }

        internal sealed class Device
        {
            public int Handle, Capability;
            public long MemoryMiB;
            public string Name, Id;
        }

        internal class CudaDriver
        {
            const string Library = "nvcuda.dll";
            [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
            [DllImport(Library)] static extern int cuInit(uint flags);
            [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
            [DllImport(Library)] static extern int cuDriverGetVersion(out int version);
            [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
            [DllImport(Library)] static extern int cuDeviceGetCount(out int count);
            [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
            [DllImport(Library)] static extern int cuDeviceGet(out int device, int index);
            [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
            [DllImport(Library, ExactSpelling = true)] static extern int cuDeviceGetName(StringBuilder name, int length, int device);
            [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
            [DllImport(Library)] static extern int cuDeviceGetUuid_v2([Out] byte[] uuid, int device);
            [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
            [DllImport(Library)] static extern int cuDeviceGetUuid([Out] byte[] uuid, int device);
            [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
            [DllImport(Library)] static extern int cuDeviceTotalMem_v2(out UIntPtr bytes, int device);
            [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
            [DllImport(Library)] static extern int cuDeviceGetAttribute(out int value, int attribute, int device);
            [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
            [DllImport(Library)] static extern int cuDevicePrimaryCtxRetain(out IntPtr context, int device);
            [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
            [DllImport(Library)] static extern int cuDevicePrimaryCtxRelease_v2(int device);

            static void RequireSuccess(int status)
            {
                if (status == 0) return;
                if (status == 100) throw new InvalidOperationException(NoGpu);
                var advice = status == 2 || status == 46
                    ? "Close other GPU applications and try again." : DriverAdvice;
                throw new InvalidOperationException("CUDA error " + status + ". " + advice);
            }

            public virtual int Initialize()
            {
                int version;
                RequireSuccess(cuInit(0));
                RequireSuccess(cuDriverGetVersion(out version));
                return version;
            }

            public virtual int Count()
            {
                int count;
                RequireSuccess(cuDeviceGetCount(out count));
                return count;
            }

            public virtual Device Describe(int index)
            {
                int device, major, minor;
                UIntPtr bytes;
                var name = new StringBuilder(256);
                var uuid = new byte[16];
                RequireSuccess(cuDeviceGet(out device, index));
                RequireSuccess(cuDeviceGetName(name, name.Capacity, device));
                RequireSuccess(cuDeviceGetAttribute(out major, 75, device)); // COMPUTE_CAPABILITY_MAJOR
                RequireSuccess(cuDeviceGetAttribute(out minor, 76, device)); // COMPUTE_CAPABILITY_MINOR
                RequireSuccess(cuDeviceTotalMem_v2(out bytes, device));
                try { RequireSuccess(cuDeviceGetUuid_v2(uuid, device)); }
                catch (EntryPointNotFoundException) { RequireSuccess(cuDeviceGetUuid(uuid, device)); }
                // CUDA_VISIBLE_DEVICES accepts GPU UUIDs regardless of enumeration order.
                var id = BitConverter.ToString(uuid).Replace("-", "").ToLowerInvariant();
                return new Device
                {
                    Handle = device, Name = name.ToString(), Capability = major * 10 + minor,
                    MemoryMiB = (long)(bytes.ToUInt64() >> 20),
                    Id = "GPU-" + Guid.ParseExact(id, "N").ToString("D")
                };
            }

            public virtual void TestContext(int device)
            {
                IntPtr context;
                RequireSuccess(cuDevicePrimaryCtxRetain(out context, device));
                RequireSuccess(cuDevicePrimaryCtxRelease_v2(device));
            }
        }

        // Only the leading fields are read. Sizes include the trailing fields of
        // OSVERSIONINFOW, SYSTEM_INFO (x64) and MEMORYSTATUSEX respectively.
        [StructLayout(LayoutKind.Sequential, Size = 284)]
        struct WindowsVersion { public int Size, Major, Minor, Build; }
        [StructLayout(LayoutKind.Sequential, Size = 48)]
        struct SystemInfo { public ushort Architecture; }
        [StructLayout(LayoutKind.Sequential, Size = 64)]
        struct MemoryStatus { public int Size, Load; public long PhysicalBytes; }
        [DllImport("ntdll.dll")] static extern int RtlGetVersion(ref WindowsVersion version);
        [DllImport("kernel32.dll")] static extern void GetNativeSystemInfo(out SystemInfo info);
        [DllImport("kernel32.dll")] static extern bool GlobalMemoryStatusEx(ref MemoryStatus memory);
    }
}
