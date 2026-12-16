// Compile with shared/Hardware.cs and /platform:x64. The default tests do not
// require NVIDIA hardware. Pass --live to also exercise the installed driver.
using System;

namespace Xync
{
    static class HardwareTests
    {
        sealed class StubDriver : Hardware.CudaDriver
        {
            public int Version = 13000;
            public Exception Failure;
            public Hardware.Device[] Devices = new Hardware.Device[0];
            public int Busy = -1;
            public int ContextChecks;

            public override int Initialize()
            {
                if (Failure != null) throw Failure;
                return Version;
            }

            public override int Count() { return Devices.Length; }
            public override Hardware.Device Describe(int index) { return Devices[index]; }
            public override void TestContext(int device)
            {
                ContextChecks++;
                if (Busy == device) throw new InvalidOperationException("GPU busy.");
            }
        }

        static Hardware.Device Card(int handle, int capability, long memoryMiB)
        {
            return new Hardware.Device { Handle = handle, Name = "Card " + handle,
                Id = "GPU-" + handle, Capability = capability, MemoryMiB = memoryMiB };
        }

        static void Assert(bool condition, string name)
        {
            if (!condition) throw new Exception("FAIL " + name);
            Console.WriteLine("PASS " + name);
        }

        static void ExpectRejection(StubDriver driver, string name)
        {
            var report = Hardware.CheckCuda(new HardwareReport(), driver);
            Assert(!report.Compatible && report.DeviceOrdinal == -1 && report.DeviceId == "" &&
                report.Runtime == "" && report.Capability == 0 &&
                !String.IsNullOrWhiteSpace(report.Error), name);
        }

        static void ExpectRuntime(string name, int capability, long memoryMiB, int version, string runtime)
        {
            var device = Card(0, capability, memoryMiB);
            device.Name = name;
            var driver = new StubDriver { Version = version, Devices = new[] { device } };
            var report = Hardware.CheckCuda(new HardwareReport(), driver);
            Assert(report.Compatible && report.Gpu == name && report.Capability == capability &&
                report.Runtime == runtime && driver.ContextChecks == 1 && report.Error == "",
                name + " with driver API " + report.Cuda + " selects " + runtime);
        }

        static void Main(string[] args)
        {
            ExpectRejection(new StubDriver { Failure = new DllNotFoundException() }, "missing driver");
            ExpectRejection(new StubDriver { Failure = new BadImageFormatException() }, "invalid driver");
            ExpectRejection(new StubDriver { Failure = new EntryPointNotFoundException() }, "incomplete driver");
            ExpectRejection(new StubDriver { Failure = new InvalidOperationException("cuInit failed.") }, "initialization failed");
            ExpectRejection(new StubDriver(), "zero visible cards");

            ExpectRuntime("Tesla P100", 60, 16384, 12060, "cu126");
            ExpectRuntime("GTX 1080", 61, 8192, 12060, "cu126");
            ExpectRuntime("GTX 1080 Ti", 61, 11264, 13000, "cu126");
            ExpectRuntime("Pascal SM 6.2", 62, 8192, 13000, "cu126");
            ExpectRuntime("Tesla V100", 70, 32768, 13000, "cu126");
            ExpectRuntime("Volta SM 7.2", 72, 16384, 12060, "cu126");
            ExpectRuntime("RTX 2080 Ti", 75, 11264, 12060, "cu126");
            ExpectRuntime("RTX 2060", 75, 6144, 13000, "cu130");
            ExpectRuntime("RTX 3060", 86, 12288, 12090, "cu126");
            ExpectRuntime("RTX 3080 Ti", 86, 12287, 13050, "cu130");
            ExpectRuntime("RTX 4060 Ti", 89, 16384, 12060, "cu126");
            ExpectRuntime("RTX 4090", 89, 24576, 13000, "cu130");
            ExpectRuntime("H100", 90, 81920, 12080, "cu126");
            ExpectRuntime("B200", 100, 184320, 13000, "cu130");
            ExpectRuntime("RTX 5060 Ti", 120, 8192, 13000, "cu130");
            ExpectRuntime("RTX 5060 Ti", 120, 16384, 13050, "cu130");
            ExpectRuntime("RTX 5090", 120, 32768, 13000, "cu130");

            var driver = new StubDriver { Devices = new[] { Card(1, 61, 8192) }, Version = 12050 };
            ExpectRejection(driver, "driver API too old");
            driver.Version = 12090;
            driver.Devices = new[] { Card(1, 120, 16384), Card(2, 100, 184320) };
            ExpectRejection(driver, "Blackwell requires CUDA 13");
            driver.Version = 13000;
            driver.Devices = new[] { Card(1, 52, 8192), Card(2, 130, 32768) };
            ExpectRejection(driver, "unsupported compute architectures");
            Assert(driver.ContextChecks == 0, "no context created for incompatible devices");
            driver.Devices = new[] { Card(1, 86, 12288) };
            driver.Busy = 1;
            ExpectRejection(driver, "cannot acquire context");

            driver.Devices = new[] { Card(1, 86, 12288), Card(2, 75, 4096) };
            var result = Hardware.CheckCuda(new HardwareReport(), driver);
            Assert(result.Compatible && result.DeviceOrdinal == 1 && result.DeviceId == "GPU-2" &&
                result.VramMiB == 4096 && result.Error == "", "usable card despite low VRAM and busy primary");
            driver.Busy = -1;
            driver.Devices = new[] { Card(1, 86, 12288), Card(2, 120, 16384), Card(3, 52, 32768) };
            result = Hardware.CheckCuda(new HardwareReport(), driver);
            Assert(result.Compatible && result.DeviceId == "GPU-2" && result.Cuda == "13.0" &&
                result.Runtime == "cu130" && result.Capability == 120,
                "prefer the compatible card with the most memory");
            driver.Devices = new[] { Card(1, 86, 8192), Card(2, 61, 11264) };
            result = Hardware.CheckCuda(new HardwareReport(), driver);
            Assert(result.DeviceId == "GPU-2" && result.Runtime == "cu126" && result.Capability == 61,
                "selected runtime follows the highest VRAM card");
            driver.Devices = new[] { Card(1, 61, 8192), Card(2, 120, 8192) };
            result = Hardware.CheckCuda(new HardwareReport(), driver);
            Assert(result.DeviceId == "GPU-2" && result.Runtime == "cu130",
                "prefer the more recent architecture for equal VRAM");
            driver.Version = 12090;
            driver.Devices = new[] { Card(1, 120, 32768), Card(2, 89, 16384) };
            result = Hardware.CheckCuda(new HardwareReport(), driver);
            Assert(result.DeviceId == "GPU-2" && result.Runtime == "cu126",
                "skip Blackwell on CUDA 12 and find a compatible GPU");

            if (args.Length != 1) return;
            if (args[0] == "--hidden")
            {
                // This is a separate process. Never change the user's persistent environment.
                Environment.SetEnvironmentVariable("CUDA_VISIBLE_DEVICES", "-1");
                var hidden = Hardware.Check();
                Assert(!hidden.Compatible && hidden.Error.Length > 0, "real probe with all GPUs masked");
            }
            else if (args[0] == "--live")
            {
                var pc = Hardware.Check();
                Console.WriteLine("{0}, RAM {1} MiB, {2}, VRAM {3} MiB, CUDA {4}, sm_{5}, {6}. {7}",
                    pc.Cpu, pc.RamMiB, pc.Gpu, pc.VramMiB, pc.Cuda, pc.Capability, pc.Runtime, pc.Error);
                Assert(pc.Compatible && pc.DeviceOrdinal >= 0 && pc.DeviceId.StartsWith("GPU-") &&
                    pc.VramMiB > 0 && pc.Capability >= 60 && (pc.Runtime == "cu126" || pc.Runtime == "cu130"),
                    "real CUDA driver and context");
            }
        }
    }
}
