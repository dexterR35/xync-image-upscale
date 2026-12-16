using System;
using Xync;

static class Probe
{
    static int Main()
    {
        HardwareReport pc = Hardware.Check();
        Console.WriteLine("{0} | {1} MiB RAM | {2} | {3} MiB VRAM | CUDA {4}",
            pc.Cpu, pc.RamMiB, pc.Gpu, pc.VramMiB, pc.Cuda);
        if (pc.Compatible) return 0;
        Console.Error.WriteLine(pc.Error);
        return 2;
    }
}
