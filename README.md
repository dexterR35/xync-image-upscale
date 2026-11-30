<div align="center">

# ✖️ Xync-image-upscale

**Make images bigger and sharper with AI, on your own PC.**

![Kandinsky ImageSR 2.0](https://img.shields.io/badge/AI%20model-Kandinsky%20ImageSR%202.0-8b5cf6?style=flat-square)
![ComfyUI](https://img.shields.io/badge/engine-ComfyUI-1f1f2e?style=flat-square)
![BiRefNet](https://img.shields.io/badge/background%20removal-BiRefNet-6d4bd1?style=flat-square)
![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-0078d4?style=flat-square&logo=windows&logoColor=white)
![NVIDIA](https://img.shields.io/badge/NVIDIA-12%20GB%2B-76b900?style=flat-square&logo=nvidia&logoColor=white)
![Private](https://img.shields.io/badge/runs-100%25%20on%20your%20PC-2ea043?style=flat-square)

![Before and after: a ballroom scene upscaled 4x](docs/screenshots/compare-ballroom.jpg)

</div>

---

## 👋 About

Xync-image-upscale is a small app that opens in your browser. You drop in an image, choose how much bigger you want it, and an AI model rebuilds it at the new size with real detail: sharper faces, cleaner textures, readable edges.

- 🔒 **Private.** Everything runs on your own computer and graphics card. No uploads, no accounts, no internet needed after installing.
- 🧠 **Powered by Kandinsky ImageSR 2.0**, an AI upscaling model, run by **ComfyUI** quietly in the background.
- 👥 **Made for teams.** Several people can use it at once; jobs wait in line and everyone sees their place.

---

## 🚀 Quick start

1. Double-click **`Install.bat`** (first time only, takes a while: it downloads about 11 GB).
2. Double-click **`Start Server.bat`**. The app opens in your browser at http://127.0.0.1:8012.
3. Drop an image on the canvas, pick **2×** or **4×**, and click **Upscale image**.

That's it. The rest of this page explains each step in more detail.

---

## 💻 What you need

| | Minimum | Better |
|---|---|---|
| **Computer** | Windows 10 or 11 | |
| **Graphics card** | NVIDIA with 12 GB memory (e.g. RTX 3080 Ti) | NVIDIA with 16–24 GB (e.g. RTX 4090, 5060 Ti 16 GB) |
| **Memory (RAM)** | 16 GB | 32–64 GB for very large 4× images |
| **Free disk space** | about 18 GB to install | plus room for your results |

---

## 📦 Install

Put the `upscale` folder where you want to keep it (for example `D:\llm\upscale`), then double-click **`Install.bat`**.

The installer downloads and sets up everything the app needs, next to the `upscale` folder:

| What | Size | What it's for |
|---|---|---|
| **ComfyUI Portable** | ~2 GB download | The engine that runs the AI models |
| **Kandinsky ImageSR 2.0 nodes** | small | Teaches ComfyUI how to use the upscaling model |
| **Kandinsky ImageSR 2.0 model** | 8 GB | The AI that does the upscaling |
| **FLUX.1 VAE** | 0.3 GB | Turns the model's output back into pixels |
| **BiRefNet** | 0.4 GB | Removes backgrounds |
| **Smaller INT8 model** *(optional)* | 4 GB | Offered on 12 GB cards as a backup if memory runs short |

Good to know:

- You can run it again at any time. It skips anything already installed.
- If the download stops, run it again and it continues where it left off.
- Every model is checked against its official fingerprint (SHA-256), so a broken download is caught right away.

---

## 🧩 Setting up ComfyUI yourself (optional)

Only needed if you prefer not to use `Install.bat`, or already have ComfyUI.

1. Download [ComfyUI Portable for NVIDIA](https://github.com/comfyanonymous/ComfyUI/releases) and unzip it next to the `upscale` folder.
2. Add the [Kandinsky ImageSR 2.0 nodes](https://github.com/NidAll/ComfyUI-Kandinsky-ImageSR2) to `ComfyUI/custom_nodes/`.
3. Put the three model files in these folders:

```text
ComfyUI/models/
├── diffusion_models/  kandinsky-imagesr-2.0-bf16.safetensors   (huggingface.co/NidAll/Kandinsky-ImageSR-2.0-ComfyUI)
├── vae/               ae.safetensors                            (huggingface.co/Comfy-Org/Lumina_Image_2.0_Repackaged)
└── background_removal/ birefnet.safetensors                     (huggingface.co/Comfy-Org/BiRefNet)
```

If your ComfyUI folder is somewhere else, set the `UPSCALE_COMFY_DIR` environment variable to its path.

### Use the same pipeline inside ComfyUI

Drag [`workflows/xync-image-upscale.json`](workflows/xync-image-upscale.json) into ComfyUI. It's the exact pipeline the app uses: a 4× upscale with the same quality settings. It also includes a background-removal branch that starts switched off; select those nodes and press **Ctrl+B** to turn it on.

For scripts, there are API versions too: [`xync-image-upscale-api.json`](workflows/xync-image-upscale-api.json) and [`xync-remove-background-api.json`](workflows/xync-remove-background-api.json).

---

## ⏯️ Starting and stopping

| Double-click | What happens |
|---|---|
| ▶️ **`Start Server.bat`** | Starts the app in the background and opens it in your browser |
| ⏹️ **`Stop Server.bat`** | Stops the app and frees the graphics card for other work |
| 🔄 **`Restart Server.bat`** | Stops and starts again, for example after an update |

No black window stays open: the app runs quietly in the background. You can also stop it with the ⏻ button in the app's top bar.

---

## 🎨 How to use it

![Comparing a portrait before and after](docs/screenshots/compare-portraits.jpg)

### 1. Add an image
Drop a PNG, JPEG or WebP onto the canvas, or click it to choose a file.

### 2. Choose the size

| Scale | What it does | Use it for |
|---|---|---|
| **1×** | Same size, but cleaner and sharper | Fixing blurry or compressed images |
| **2×** | Twice as wide and tall | Most everyday work |
| **4×** | Four times as wide and tall | Print, posters, or cropping in close |

### 3. Choose the creativity

Creativity is how much new detail the AI is allowed to invent.

| Preset | Value | Best for |
|---|---|---|
| **Faithful** | 2 | Faces, text, logos: stays close to the original |
| **Balanced** | 4 | Most images (the default) |
| **Texture** | 6 | Landscapes, fabrics, illustrations: richer detail |

> [!TIP]
> If faces or text come out slightly "different", lower the creativity, or switch on **Protect details** and paint over those areas. They then get a gentler setting than the rest of the image.

### 4. Upscale
Click **Upscale image**. You'll see the picture rebuild piece by piece, with a progress ring and the time so far. If someone else is already upscaling, you'll see your place in the queue. Click **Cancel** or press **Esc** to stop it.

### 5. Compare and download
Drag the divider left and right to compare **Original** and **Upscaled**. Scroll to zoom, or press **L** for a magnifier. When you're happy, click **Download PNG**.

![An illustration before and after](docs/screenshots/compare-illustration.jpg)

### 6. Remove the background (optional)
Click **Remove background** under the image. The app cuts out the subject and shows it on a checkerboard, which means transparent. Switch **Background: Keep / Removed** to compare, and Download saves whichever one is showing.

### Your history
Every result appears in **History** on the right. Click one to reopen it next to its original. Hover over one and click the bin icon to delete it for good; you'll be asked first.

### Handy shortcuts

| Key | Action |
|---|---|
| Scroll | Zoom in and out |
| Drag | Move around when zoomed in |
| **L** | Magnifier on or off (Alt + scroll changes its strength) |
| **F** | Fit the whole image on screen |
| **Esc** | Cancel the upscale, or close the magnifier or a window |

The app remembers your last scale, creativity, and whether History was open.

---

## ⚙️ Default: super quality

Every upscale uses the highest-quality settings:

- Full-size Kandinsky ImageSR 2.0 model (BF16)
- Reference-quality decoding
- One tile at a time, 25% tile overlap

---

## 🧪 Tested on my PC

**RTX 5060 Ti 16 GB · Ryzen 5 5600 · 64 GB RAM · Windows 10** · all tests passed

| Test | Input | Output | Time | Result |
|---|---|---|---|---|
| 1× enhance | 960 × 960 | 960 × 960 | 2 s | ✅ |
| 2× upscale | 960 × 960 | 1920 × 1920 | 15 s | ✅ |
| 4× upscale | 704 × 1024 | 2816 × 4096 | 34 s | ✅ |
| 4× upscale | 941 × 1672 | 3764 × 6688 | 1 min 13 s | ✅ |
| 4× upscale | 2752 × 1536 | 11008 × 6144 | 3 min 6 s | ✅ |
| 4× maximum | 5504 × 3072 | 22016 × 12288 (270 MP) | 12 min 29 s | ✅ |

Graphics memory stayed under 13 GB in every test. Full report: [docs/BENCHMARK.md](docs/BENCHMARK.md).

---

## 🖼️ More examples

| Close-up of the original | Red-light portrait |
|---|---|
| ![Ballroom close-up before upscaling](docs/screenshots/ballroom-before-closeup.jpg) | ![Red-light portrait before and after](docs/screenshots/compare-red-portrait.jpg) |

---

## 📜 Credits

Xync-image-upscale is built on the work of:

- **Kandinsky ImageSR 2.0** by [Kandinsky Lab](https://huggingface.co/kandinskylab/Kandinsky-ImageSR-2.0), ComfyUI version by [NidAll](https://huggingface.co/NidAll/Kandinsky-ImageSR-2.0-ComfyUI) (MIT)
- **Kandinsky ImageSR 2.0 nodes** by [NidAll](https://github.com/NidAll/ComfyUI-Kandinsky-ImageSR2) (GPL-3.0)
- **ComfyUI** by [Comfy Org](https://github.com/comfyanonymous/ComfyUI) (GPL-3.0)
- **BiRefNet** by [ZhengPeng7](https://huggingface.co/ZhengPeng7/BiRefNet), packaged by [Comfy-Org](https://huggingface.co/Comfy-Org/BiRefNet) (MIT)
- **FLUX.1 VAE**, packaged by [Comfy-Org](https://huggingface.co/Comfy-Org/Lumina_Image_2.0_Repackaged)

Each one keeps its own license; check them before commercial use.
