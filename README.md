<div align="center">

# ✖️ Xync-image-upscale

**Local AI image upscaler for design teams, powered by Kandinsky ImageSR 2.0.**
Upscale 1×, 2× or 4×, compare before and after, remove backgrounds, all on your own NVIDIA GPU. Nothing leaves your PC.

![Kandinsky ImageSR 2.0](https://img.shields.io/badge/model-Kandinsky%20ImageSR%202.0-8b5cf6?style=flat-square)
![ComfyUI](https://img.shields.io/badge/engine-ComfyUI%20Portable-1f1f2e?style=flat-square)
![BiRefNet](https://img.shields.io/badge/background%20removal-BiRefNet-6d4bd1?style=flat-square)
![Python](https://img.shields.io/badge/python-3.13-3776ab?style=flat-square&logo=python&logoColor=white)
![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-0078d4?style=flat-square&logo=windows&logoColor=white)
![NVIDIA](https://img.shields.io/badge/NVIDIA-12%20GB%2B%20VRAM-76b900?style=flat-square&logo=nvidia&logoColor=white)
![Offline](https://img.shields.io/badge/runs-100%25%20local-2ea043?style=flat-square)

![Before and after: ballroom scene upscaled 4x](docs/screenshots/compare-ballroom.jpg)

</div>

---

## 📑 Contents

- [Features](#-features)
- [Screenshots](#%EF%B8%8F-screenshots)
- [Requirements](#-requirements)
- [Install](#-install)
- [Start and stop](#%EF%B8%8F-start-and-stop)
- [ComfyUI setup](#-comfyui-setup)
- [Using the app](#%EF%B8%8F-using-the-app)
- [Quality settings](#%EF%B8%8F-quality-settings)
- [Analytics](#-analytics)
- [Testing and benchmark](#-testing-and-benchmark)
- [Project structure](#%EF%B8%8F-project-structure)
- [Troubleshooting](#%EF%B8%8F-troubleshooting)
- [Credits and licenses](#-credits-and-licenses)

---

## ✨ Features

| | |
|---|---|
| 🔍 **1× / 2× / 4× upscaling** | Kandinsky ImageSR 2.0, full BF16 model, best-quality settings locked in |
| 🎚️ **Creativity control** | Faithful, Balanced or Texture presets, or a 0–8 slider |
| 🛡️ **Protect details** | Paint a mask over faces, text or logos to keep them faithful |
| ✂️ **Remove background** | One click after an upscale (BiRefNet), with a Keep / Removed toggle |
| ↔️ **Before / after compare** | Drag the divider, zoom to 1:1, or use the magnifier loupe |
| 🧱 **Live generation view** | The image builds tile by tile, with progress, elapsed time and Cancel |
| 👥 **Team-ready queue** | Simultaneous jobs queue on one GPU; each person sees their place in line |
| 🗂️ **History** | Infinite scroll, lazy thumbnails, reopen any result, delete with Yes / No |
| 📊 **Analytics** | Jobs, success rate, speed per scale and GPU time, stored only on this PC |
| ⏯️ **Start / Stop / Restart** | Double-click scripts, plus a Stop button in the app |

---

## 🖼️ Screenshots

| Portraits, 4× | Illustration, 4× |
|---|---|
| ![Portrait before and after](docs/screenshots/compare-portraits.jpg) | ![Illustration before and after](docs/screenshots/compare-illustration.jpg) |
| **Original side, zoomed (before)** | **Red-light portrait compare** |
| ![Ballroom close-up before upscaling](docs/screenshots/ballroom-before-closeup.jpg) | ![Red portrait before and after](docs/screenshots/compare-red-portrait.jpg) |

---

## 💻 Requirements

| | Minimum | Recommended |
|---|---|---|
| **OS** | Windows 10 (1803+) | Windows 11 |
| **GPU** | NVIDIA, 12 GB VRAM (e.g. RTX 3080 Ti) | NVIDIA, 16–24 GB (RTX 4080 / 4090 / 5060 Ti 16 GB+) |
| **RAM** | 16 GB | 32–64 GB for 4× of large images |
| **Disk** | ~18 GB for the first install | plus space for results (a 4× result is 20–200 MB) |
| **Driver** | A current NVIDIA driver | |

> [!NOTE]
> On 12 GB cards, keep one tile at a time (the default). The installer offers a smaller INT8 model as a fallback.

---

## 📦 Install

1. Copy this folder to the PC (for example `D:\llm\upscale`).
2. Double-click **`Install.bat`**.
3. When it finishes, double-click **`Start Server.bat`**.

The installer sets up everything beside this folder and skips anything already present. Every model is checked against its published SHA-256 hash, and interrupted downloads resume when you run it again.

| Item | Size | Installed to |
|---|---|---|
| ComfyUI Portable (NVIDIA) | ~2 GB download, ~6 GB installed | `..\ComfyUI_windows_portable_nvidia\ComfyUI_windows_portable` |
| Kandinsky ImageSR 2.0 nodes | small | `ComfyUI\custom_nodes\ComfyUI-Kandinsky-ImageSR2` |
| `kandinsky-imagesr-2.0-bf16.safetensors` | 7.96 GB | `ComfyUI\models\diffusion_models` |
| `ae.safetensors` (FLUX.1 VAE) | 0.34 GB | `ComfyUI\models\vae` |
| `birefnet.safetensors` (background removal) | 0.44 GB | `ComfyUI\models\background_removal` |
| `kandinsky-imagesr-2.0-int8-convrot.safetensors` *(optional)* | 4.03 GB | `ComfyUI\models\diffusion_models` |

```powershell
.\Install.bat -IncludeInt8    # also get the INT8 model without asking
.\Install.bat -SkipInt8       # never get the INT8 model
.\Install.bat -Verify         # re-check the hashes of models already present
.\Install.bat -ComfyDir D:\path\to\ComfyUI_windows_portable
```

---

## ⏯️ Start and stop

| Double-click | What it does |
|---|---|
| ▶️ **`Start Server.bat`** | Starts in the background (no console window) and opens http://127.0.0.1:8012 |
| ⏹️ **`Stop Server.bat`** | Stops the app and its ComfyUI engine cleanly |
| 🔄 **`Restart Server.bat`** | Stop, then start. Use it after updating the app |

The header's ⏻ button also stops the server (from this PC only). Logs go to `server.log`, `server.err.log` and `comfy.log`. From PowerShell: `.\server.ps1 start|stop|restart|status`.

---

## 🧩 ComfyUI setup

The app drives a private ComfyUI instance on port **8191**, started and stopped for you, with only the Kandinsky node pack enabled. You never need to open ComfyUI, but you can reuse the same pipeline there.

### Manual setup (if you don't use `Install.bat`)

1. Download [ComfyUI Portable for NVIDIA](https://github.com/comfyanonymous/ComfyUI/releases) and extract it next to this folder.
2. Install the [Kandinsky ImageSR 2.0 nodes](https://github.com/NidAll/ComfyUI-Kandinsky-ImageSR2) into `ComfyUI/custom_nodes/ComfyUI-Kandinsky-ImageSR2` (needs `comfy-kitchen` 0.2.36+, which ships with current ComfyUI).
3. Put the models in place:

```text
ComfyUI_windows_portable/ComfyUI/models/
├── diffusion_models/
│   └── kandinsky-imagesr-2.0-bf16.safetensors   ← huggingface.co/NidAll/Kandinsky-ImageSR-2.0-ComfyUI
├── vae/
│   └── ae.safetensors                            ← huggingface.co/Comfy-Org/Lumina_Image_2.0_Repackaged
└── background_removal/
    └── birefnet.safetensors                      ← huggingface.co/Comfy-Org/BiRefNet
```

If ComfyUI lives somewhere else, set `UPSCALE_COMFY_DIR` to its folder.

### 📥 Workflows for ComfyUI

The [`workflows`](workflows) folder has the exact pipeline the app runs:

| File | Use |
|---|---|
| [`xync-image-upscale.json`](workflows/xync-image-upscale.json) | **Drag into ComfyUI.** 4× upscale with the app's best-quality settings, plus a bypassed background-removal branch (select it and press **Ctrl+B** to enable) |
| [`xync-image-upscale-api.json`](workflows/xync-image-upscale-api.json) | API format for `POST /prompt` scripts |
| [`xync-remove-background-api.json`](workflows/xync-remove-background-api.json) | API format: BiRefNet cut-out to a transparent PNG |

---

## 🎛️ Using the app

1. **Source:** drop a PNG, JPEG or WebP onto the canvas, or click to browse.
2. **Scale:** **1×** enhances at the same size, **2×** doubles it, **4×** is for print or crops.
3. **Creativity:** **Faithful** (2) for faces, text and logos, **Balanced** (4) by default, **Texture** (6) for more invented detail.
4. Optional: turn on **Protect details** and paint over areas that must stay faithful.
5. Click **Upscale image**. Watch the tiles build, or **Cancel** (Esc) at any time.
6. Compare with the divider, then **Download PNG**. Click **Remove background** for a transparent cut-out.

| Shortcut | Action |
|---|---|
| Scroll | Zoom toward the pointer |
| Drag | Pan when zoomed in |
| **L** | Magnifier loupe on or off (Alt + scroll changes its power) |
| **F** | Fit the image to the canvas |
| **Esc** | Cancel the running upscale, or close the loupe or a dialog |

Scale, Creativity, the History panel and the loupe power are remembered between visits.

---

## ⚙️ Quality settings

The engine settings are fixed at the highest quality and are not shown in the app:

| Setting | Value | Why |
|---|---|---|
| Model | Kandinsky ImageSR 2.0, **BF16** (unquantized) | Full precision; no INT8 loss |
| Compute precision | **BF16** | Stable on RTX 30-series and newer; FP16 can overflow |
| Attention | **Standard** | No INT8 attention |
| VAE decode | **Reference** (unfused) | The exact reference path |
| Tiles at once | **1** | Leaves VRAM headroom for large images |
| Tile overlap | **25%** | Neighbouring tiles share a quarter of their area and are blended, which hides seams |

To change them, edit `job_settings()` in `server.py`, or use the workflow in ComfyUI.

---

## 📊 Analytics

Open **Analytics** in the header (or go to `http://127.0.0.1:8012/#analytics`) to see:

- upscales completed, failed and cancelled, and the success rate
- megapixels created, GPU time and average queue wait
- completed upscales per day (last 14 days)
- average time and speed (MP/s) for 1×, 2× and 4×
- background removals and their average time
- the 15 most recent jobs, the GPU, and library size

Each finished job adds one line to `analytics.jsonl` in this folder: time, job type, scale, Creativity, image sizes, queue wait and run time (taken from the engine's own timestamps). **No image names, notes or pixels are recorded, and nothing is sent anywhere.** Delete the file to reset.

---

## 🧪 Testing and benchmark

Run the benchmark with the app running:

```powershell
.\tests\"Run Benchmark.bat"           # full run, including the 270-megapixel 4x maximum
.\tests\"Run Benchmark.bat" --quick   # skip the maximum test
```

It sends real jobs through the app (upload → queue → upscale), measures wall-clock time and peak VRAM, checks that each result has exactly the expected size and isn't blank, writes [`docs/BENCHMARK.md`](docs/BENCHMARK.md), then deletes its own results.

<!-- BENCHMARK:START -->
<!-- BENCHMARK:END -->

---

## 🗂️ Project structure

```text
upscale/
├── Install.bat · install.ps1           first-time setup (ComfyUI, nodes, models)
├── Start / Stop / Restart Server.bat   server control (server.ps1)
├── server.py                           web server, job queue, analytics, ComfyUI bridge
├── web/
│   ├── index.html · style.css
│   ├── components.js                   reusable UI: icons, buttons, confirm, modal, history tile
│   ├── studio.js                       canvas, upscale flow, history, background removal
│   └── analytics.js                    analytics panel
├── workflows/                          ComfyUI workflows (UI + API format)
├── tests/benchmark.py                  benchmark and output checks
├── docs/                               screenshots and benchmark report
├── input/ · output/                    your images and results (not in git)
└── analytics.jsonl                     local usage log (not in git)
```

---

## 🛠️ Troubleshooting

| Problem | Fix |
|---|---|
| Page looks old or a button does nothing | Press **Ctrl+F5**, then run **Restart Server.bat** |
| "Engine stopped" | Read `comfy.log`; check the models are in place, or run `Install.bat -Verify` |
| "Ran out of graphics memory" | Close other GPU apps, use 2× instead of 4×, or install the INT8 model |
| "Port 8191 is already in use" | Run **Stop Server.bat**; it clears leftover engine processes |
| Delete or Remove background says "restart the server" | Run **Restart Server.bat** once after updating |
| Upscales fail to save | Free disk space; large 4× results can be 100–200 MB each |

---

## 📜 Credits and licenses

- **Kandinsky ImageSR 2.0** by [Kandinsky Lab](https://huggingface.co/kandinskylab/Kandinsky-ImageSR-2.0); ComfyUI checkpoints by [NidAll](https://huggingface.co/NidAll/Kandinsky-ImageSR-2.0-ComfyUI) (MIT)
- **ComfyUI-Kandinsky-ImageSR2** nodes by [NidAll](https://github.com/NidAll/ComfyUI-Kandinsky-ImageSR2) (GPL-3.0)
- **ComfyUI** by [Comfy Org](https://github.com/comfyanonymous/ComfyUI) (GPL-3.0)
- **BiRefNet** by [ZhengPeng7](https://huggingface.co/ZhengPeng7/BiRefNet), repackaged by [Comfy-Org](https://huggingface.co/Comfy-Org/BiRefNet) (MIT)
- **FLUX.1 VAE** (`ae.safetensors`), repackaged by [Comfy-Org](https://huggingface.co/Comfy-Org/Lumina_Image_2.0_Repackaged)

Each component keeps its own license. Review them before commercial use.
