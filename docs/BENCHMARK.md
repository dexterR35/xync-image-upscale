# Benchmark

Tested on 2026-11-30 with `tests/benchmark.py`: real upscales sent through the app, each result checked for the exact expected size and that it isn't blank, then deleted.

## PC

| | |
|---|---|
| **GPU** | NVIDIA GeForce RTX 5060 Ti, 16 GB (driver 617.42) |
| **CPU** | AMD Ryzen 5 5600, 6 cores |
| **RAM** | 64 GB |
| **OS** | Windows 10 Home |
| **Software** | ComfyUI 0.45.0, Python 3.13, PyTorch 2.14 (CUDA 13.0) |
| **Settings** | App defaults: full BF16 model, reference decode, 1 tile at a time, 25% overlap, Creativity 4 |

## Results: 7 of 7 passed

| # | Test | Image | Input | Output | Run time | Speed | Peak VRAM | File | Result |
|---|---|---|---|---|---|---|---|---|---|
| 1 | Warm-up (loads the model) | Castle illustration | 960 × 960 | 960 × 960 (0.9 MP) | 7.6 s | | 11.7 GB | 2 MB | ✅ |
| 2 | 1× enhance | Castle illustration | 960 × 960 | 960 × 960 (0.9 MP) | 2.2 s | 0.42 MP/s | 12.3 GB | 2 MB | ✅ |
| 3 | 2× upscale | Castle illustration | 960 × 960 | 1920 × 1920 (3.7 MP) | 14.8 s | 0.25 MP/s | 12.2 GB | 6 MB | ✅ |
| 4 | 4× upscale | Red-light portrait | 704 × 1024 | 2816 × 4096 (11.5 MP) | 33.6 s | 0.34 MP/s | 12.4 GB | 11 MB | ✅ |
| 5 | 4× upscale | Full-length portrait | 941 × 1672 | 3764 × 6688 (25.2 MP) | 1 min 13 s | 0.34 MP/s | 12.8 GB | 18 MB | ✅ |
| 6 | 4× upscale | Ballroom scene | 2752 × 1536 | 11008 × 6144 (67.6 MP) | 3 min 6 s | 0.36 MP/s | 11.9 GB | 80 MB | ✅ |
| 7 | **4× maximum** | 3D characters | 5504 × 3072 | **22016 × 12288 (270.5 MP)** | **12 min 29 s** | 0.36 MP/s | 11.8 GB | 157 MB | ✅ |

- **Run time** is from when the job reached the GPU to the finished PNG, taken from the engine's own timestamps. The warm-up includes loading the 8 GB model; later runs reuse it.
- **Speed** for 4× stays at about **0.35 megapixels of output per second** at every size, so time grows evenly with output size.
- **Peak VRAM** is the whole graphics card, including other programs. It stayed under 13 GB even for the 270 MP result, because tiles are processed one at a time.
- Run 2 also waited 53 s in the queue behind another person's upscale; that wait is not part of its run time.

## Estimate your own time

4× output megapixels ÷ 0.35 = seconds. For example, a 1000 × 1000 image at 4× is 16 MP, so about 46 seconds.
