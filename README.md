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

Upscale images 1×, 2× or 4× with AI on your own PC, for design work and print.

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

## 🧩 ComfyUI workflows

- [`xync-image-upscale.json`](workflows/xync-image-upscale.json): drag into ComfyUI
- [`xync-image-upscale-api.json`](workflows/xync-image-upscale-api.json): API format
- [`xync-remove-background-api.json`](workflows/xync-remove-background-api.json): background removal, API format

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

For blurry originals, enable **Deblur with upscale**. **Before upscale** is the default and processes fewer pixels. Choose **After upscale** to apply DeMoE to the finished image. Either order runs as a single workflow and saves one final PNG in History. In ComfyUI, the stage is named **Xync DeMoE Deblur**. Run `Install.bat -IncludeDeMoE` to install its model.

### 5. Compare and download
Drag the divider left and right to compare **Original** and **Upscaled**. Scroll to zoom, or press **L** for a magnifier. When you're happy, click **Download PNG**.

![Black-and-white group photo before and after 4× upscaling](docs/screenshots/compare-group-photo.png)

### 6. Remove the background (optional)
Click **Remove background** under the image. The app cuts out the subject and shows it on a checkerboard, which means transparent. Switch **Background: Keep / Removed** to compare, and Download saves whichever one is showing.

### 7. Restore or retouch a photo (optional)

- **Restore old photo** is highlighted for likely black-and-white photos. Choose **Keep black and white** for contrast and scan-noise cleanup, or **Add color with DDColor** for estimated colors. Run `Install.bat` if the color model is missing. [DDColor examples](https://github.com/piddnad/DDColor)
- **Retouch** opens an editor with exposure, contrast, saturation, warmth, shadows, and highlights. **Auto retouch · RSFNet** applies the suggested adjustments. You can change their strength, see where the model applies the filters, and fine-tune the result. Install the academic and non-commercial RSFNet checkpoint with `Install.bat -IncludeRSFNet`. [RSFNet terms and setup](https://github.com/Vicky0522/RSFNet) · [Paper examples](https://arxiv.org/html/2303.08682#A3)

Restoration starts from the selected upscale. Adjust **Scan cleanup**, **Color intensity**, and **Face color**, or use the tone controls to fine-tune the result. DDColor starts with **Face color** at 65%. On an already colorized photo, open **Retouch** for the same face control. Drag the divider to compare, scroll or use **−** and **+** to zoom, and drag the image to pan. **Save to History** adds a full-size PNG as a new entry. The editor supports up to 64 megapixels.

### 8. Deblur a photo (optional)

Select **Deblur** in the sidebar. Choose **Auto**, **Defocus**, **Low-Light**, **Global-Motion**, **Synth-Global-Motion**, or **Local-Motion**. Open a photo, use the current result, or select **Load example** for the chosen mode. **Deblur image** saves a same-size PNG in History and opens the before-and-after comparison.

Deblur runs locally on an NVIDIA GPU when available and supports images up to 64 megapixels. Install CIDAUT's DeMoE model and official examples with `Install.bat -IncludeDeMoE`. [DeMoE model and non-commercial license](https://huggingface.co/Cidaut/DeMoE)

---

## 🧪 Tested PC

**RTX 5060 Ti 16 GB · Ryzen 5 5600 · 64 GB RAM · Windows 10** · one test image (704 × 1024), all tests passed

| Test | Input | Output | Time | Result |
|---|---|---|---|---|
| 1× enhance | 704 × 1024 | 704 × 1024 | 2 s | ✅ |
| 2× upscale | 704 × 1024 | 1408 × 2048 | 10 s | ✅ |
| 4× upscale | 704 × 1024 | 2816 × 4096 (12 MP) | 33 s | ✅ |
| 4× upscale | 1036 × 1508 | 4144 × 6032 (25 MP) | 1 min 18 s | ✅ |
| 4× upscale | 1709 × 2486 | 6836 × 9944 (68 MP) | 3 min 10 s | ✅ |
| 4× maximum | 3406 × 4954 | 13624 × 19816 (270 MP) | ~12 min | ✅ |

Graphics memory stayed under 13 GB in every test. Full report: [docs/BENCHMARK.md](docs/BENCHMARK.md).

---

## 🖼️ More examples

**Photographer and camera, 4× (700 × 639 → 2800 × 2556)**

| Original | Upscaled |
|---|---|
| ![Photographer and camera before upscaling](docs/screenshots/photographer-before.png) | ![Photographer and camera after 4× upscaling](docs/screenshots/photographer-after.png) |

![Red-light portrait before and after](docs/screenshots/compare-red-portrait.jpg)

**Old photo, 4× (640 × 640 → 2560 × 2560)**

![Old black-and-white photo of vehicles, before and after 4x](docs/screenshots/compare-vehicles.jpg)

---

## 📜 Credits

Xync-image-upscale is built on the work of:

- **Kandinsky ImageSR 2.0** by [Kandinsky Lab](https://huggingface.co/kandinskylab/Kandinsky-ImageSR-2.0), ComfyUI version by [NidAll](https://huggingface.co/NidAll/Kandinsky-ImageSR-2.0-ComfyUI) (MIT)
- **Kandinsky ImageSR 2.0 nodes** by [NidAll](https://github.com/NidAll/ComfyUI-Kandinsky-ImageSR2) (GPL-3.0)
- **ComfyUI** by [Comfy Org](https://github.com/comfyanonymous/ComfyUI) (GPL-3.0)
- **BiRefNet** by [ZhengPeng7](https://huggingface.co/ZhengPeng7/BiRefNet), packaged by [Comfy-Org](https://huggingface.co/Comfy-Org/BiRefNet) (MIT)
- **FLUX.1 VAE**, packaged by [Comfy-Org](https://huggingface.co/Comfy-Org/Lumina_Image_2.0_Repackaged)
