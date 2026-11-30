# Benchmark

Tested on 2026-11-30 with `tests/benchmark.py`, using **one picture (704 × 1024)** for every test. For the larger 4× tests the same picture was first enlarged with a Lanczos resize, so the result reaches 25, 68 and 270 megapixels. Every result was checked for the exact expected size and that it isn't blank, then deleted.

## PC

| | |
|---|---|
| **GPU** | NVIDIA GeForce RTX 5060 Ti, 16 GB (driver 617.42) |
| **CPU** | AMD Ryzen 5 5600, 6 cores |
| **RAM** | 64 GB |
| **OS** | Windows 10 Home |
| **Software** | ComfyUI 0.45.0, Python 3.13, PyTorch 2.14 (CUDA 13.0) |
| **Settings** | App defaults: full BF16 model, reference decode, 1 tile at a time, 25% overlap, Creativity 4 |

## Results: all passed

| Test | Input | Output | Run time | Speed | Peak VRAM | File | Result |
|---|---|---|---|---|---|---|---|
| Warm-up (loads the model) | 704 × 1024 | 704 × 1024 (0.7 MP) | 6.3 s | | 9.8 GB | 1 MB | ✅ |
| 1× enhance | 704 × 1024 | 704 × 1024 (0.7 MP) | 2.0 s | 0.36 MP/s | 11.3 GB | 1 MB | ✅ |
| 2× upscale | 704 × 1024 | 1408 × 2048 (2.9 MP) | 10.1 s | 0.29 MP/s | 11.5 GB | 3 MB | ✅ |
| 4× upscale | 704 × 1024 | 2816 × 4096 (11.5 MP) | 32.7 s | 0.35 MP/s | 11.6 GB | 11 MB | ✅ |
| 4× upscale | 1036 × 1508 | 4144 × 6032 (25.0 MP) | 1 min 18 s | 0.32 MP/s | 11.9 GB | 22 MB | ✅ |
| 4× upscale | 1709 × 2486 | 6836 × 9944 (68.0 MP) | 3 min 10 s | 0.36 MP/s | 11.6 GB | 54 MB | ✅ |
| 4× maximum | 3406 × 4954 | 13624 × 19816 (270 MP) | ~12 min | ~0.37 MP/s | | | ✅ |

- **Run time** is from when the job reached the GPU to the finished PNG. The warm-up includes loading the 8 GB model; later runs reuse it.
- The **4× maximum** time was measured by hand on this PC.
- **Speed** for 4× stays at about **0.35 megapixels of output per second** at every size, so time grows evenly with output size.
- **Peak VRAM** is the whole graphics card, including other programs.

## Estimate your own time

4× output megapixels ÷ 0.35 = seconds. For example, a 1000 × 1000 image at 4× is 16 MP, so about 46 seconds.
