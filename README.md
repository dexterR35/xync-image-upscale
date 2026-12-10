<div align="center">

# ✖️ Xync-image-upscale

**Upscale and restore photos, upscale videos, and convert SDR footage to HDR on your own PC.**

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

- **Upscale** at 1×, 2× or 4× with Kandinsky ImageSR 2.0.
- **Upscale video** at 2× or 4× with RelayVSR, or use the NVIDIA RTX preset for 10-bit HDR. [Video setup and models](#video-upscale-and-hdr)
- **Deblur** with DeMoE as a standalone tool or as a stage before or after upscale.
- **Restore and colorize** old photos with DDColor, with controls for scan cleanup, color intensity, and face color.
- **Remove background** from an upload or a saved result. History keeps the original and the cutout together.
- **Retouch and export** a saved photo. Compare it with the original at 1:1, then download a PNG, GPU-encoded AVIF, or WebP.

---

## 🚀 Quick start

1. Double-click **`Install.bat`** (first time only, takes a while: it downloads about 11 GB).
2. Double-click **`Start Server.bat`**. The app opens in your browser at http://127.0.0.1:8012.
3. Drop an image on the canvas, pick **2×** or **4×**, and click **Upscale image**.
4. Open **Download** to save the result. Select **Fit size target** for a compact AVIF or WebP, or **Original PNG** for the saved pixels.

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

The installer sets up ComfyUI next to the `upscale` folder and installs the models:

| What | Size | What it's for |
|---|---|---|
| **ComfyUI Portable** | ~2 GB download | The engine that runs the AI models |
| **Kandinsky ImageSR 2.0 nodes** | small | Teaches ComfyUI how to use the upscaling model |
| **Kandinsky ImageSR 2.0 BF16** | 8 GB | Full image upscale model (`kandinsky-imagesr-2.0-bf16.safetensors`) |
| **FLUX.1 VAE** | 0.3 GB | Turns the model's output back into pixels |
| **BiRefNet** | 0.4 GB | Removes backgrounds |
| **av1gpu** | ~214 MB download | Encodes full-resolution AVIF files on the NVIDIA GPU |
| **libvips and its Python bindings** | small | Generates History thumbnails and detail previews for large images |
| **DDColor Tiny + YuNet** | ~122 MB | Colorization and face detection for the **Face color** adjustment |
| **DeMoE + sample photos** *(optional)* | ~93 MB | Run `Install.bat -IncludeDeMoE` to enable Deblur |
| **RSFNet** *(optional)* | ~65 MB | Run `Install.bat -IncludeRSFNet` to enable automatic retouching |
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

When **Deblur with upscale** is on, the app places the **Xync DeMoE Deblur** node before or after Kandinsky in the render graph.

## Video upscale and HDR

Open **Video upscale** from the image workspace. All three presets accept SDR footage. Scale applies to both width and height.

| Preset | Output dimensions | Output frame rate | Processing |
|---|---|---|---|
| RelayVSR 2× | 2× each dimension | Source frame rate | Upscales with the 2× RelayVSR model |
| RelayVSR 4× | 4× each dimension | Source frame rate | Upscales with the 4× RelayVSR model |
| RTX Video Enhance: HDR | 2× each dimension | 2× source frame rate | Applies NVIDIA Ultra super resolution, generates intermediate frames, and converts SDR to 10-bit BT.2020 HLG HDR |

For example, a 1920 × 1080 clip at 30 fps becomes 3840 × 2160 at 30 fps with RelayVSR 2×, or 3840 × 2160 at 60 fps with RTX HDR. [RelayVSR workflow](workflows/xync-video-relayvsr-api.json) · [RTX HDR workflow](workflows/xync-video-hdr-api.json)

### Install video support

1. Make `ffmpeg.exe` available on your Windows `PATH`. Run `ffmpeg -version` in a new PowerShell window to check.
2. From the project folder, run `.\Install.bat -IncludeVideo -SkipInt8`. This installs the NVIDIA Video Effects extension and both RelayVSR model pairs. The image workspace uses the full Kandinsky BF16 checkpoint. The `-SkipInt8` flag skips the optional **image** fallback. RelayVSR uses its own INT8 video checkpoints.
3. Double-click `Restart Server.bat`, open **Video upscale**, and select a preset. Its description identifies any missing models, extension, or FFmpeg executable.

### Video models

Each RelayVSR preset needs a diffusion checkpoint in `ComfyUI/models/diffusion_models/` and its matching decoder in `ComfyUI/models/vae/`.

| Preset | Diffusion checkpoint | VAE decoder | Pair download |
|---|---|---|---|
| RelayVSR 2× | `relayvsr_x2_lightx2v_int8_convrot.safetensors` | `relayvsr_flash_vae_x2_fp32.safetensors` | 5.29 GB |
| RelayVSR 4× | `relayvsr_x4_int8_convrot.safetensors` | `relayvsr_flash_vae_x4_fp32.safetensors` | 5.29 GB |

Both pairs total about **10.6 GB**. The video workspace can also download missing RelayVSR weights. The RTX HDR preset uses the NVIDIA Video Effects extension installed by the video installer. [Model download URLs, exact sizes, and SHA-256 checksums](video-models.json)

### Process and export a clip

1. Choose an SDR MP4, MOV, M4V, MKV, or WebM file, select a preset, and click **Process full video**.
2. The app processes the clip in segments and joins them into one MP4. FFmpeg includes the source audio when present, encoded as AAC. **Cancel** also works during the final export.
3. Drag the preview divider during playback to compare the original and result, then choose **Download MP4**. History reopens both when the original is available. Use **Choose original** to compare an older result with its source.

---

## ⏯️ Starting and stopping

| Double-click | What happens |
|---|---|
| ▶️ **`Start Server.bat`** | Starts the app in the background and opens it in your browser |
| ⏹️ **`Stop Server.bat`** | Stops the app and frees the graphics card for other work |
| 🔄 **`Restart Server.bat`** | Stops and starts again, for example after an update |

No black window stays open: the app runs quietly in the background. You can also stop it with the ⏻ button in the app's top bar.

For temporary remote access, install `cloudflared` and run `.\server.ps1 start -QuickTunnel` in PowerShell. Use `restart -QuickTunnel` if the app is already running. The command displays the HTTPS address and generated login. The login grants access to the app and its saved images. Add `-NoLogin` (`.\server.ps1 start -QuickTunnel -NoLogin`) to open the tunnel without a login: anyone with the address can then upscale, cancel jobs, see saved images and download them. Tunnel visitors can never stop the server, download models or delete saved images. Stopping the server closes the tunnel.

---

## 🎨 How to use it

![Comparing a portrait before and after](docs/screenshots/compare-portraits.jpg)

### 1. Add an image
Drop a PNG, JPEG, WebP, BMP or AVIF onto the canvas, or click it to choose a file. Uploads must be under 30 MB (30,000,000 bytes). Both the source and the selected upscale must stay below 25,000 pixels on each side. Transparency is preserved, and CMYK inputs are converted to RGB for processing.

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
Click **Upscale image**. The loading panel shows the current status, elapsed time, and an estimated percentage as the preview grid fills in. If another job is running, you'll see your place in the queue. Click **Cancel** or press **Esc** to stop the upscale.

For blurry originals, enable **Deblur with upscale** and choose a blur type. **Before upscale** is the default and processes fewer pixels. Choose **After upscale** to apply DeMoE to the finished image. Either order runs as a single workflow and saves one final PNG in History. See [Deblur a photo](#8-deblur-a-photo-optional) for the available modes.

### 5. Compare and download
At **Fit**, drag across the image to compare **Original** and **Upscaled**. Scroll or choose **1:1** to inspect detail. When zoomed, drag the image to pan or drag the divider to compare the same spot. History keeps a small thumbnail for each result. Large images open as a screen-sized overview, then load sharper crops where you zoom. Open **Download** for the saved result or a compressed copy.

- **Original PNG** downloads the saved result, including its original pixels and embedded metadata.
- **AVIF** encodes the full resolution on your NVIDIA GPU. Very large AVIFs (around 268 megapixels or more) can exceed a viewer's decoding limit.
- **WebP** uses libwebp through Pillow. For results over 16,383 pixels on either side, the menu shows the proportionally reduced dimensions before export.

**Fit size target** searches quality settings and measures the finished files. Both formats use a budget of 990,000 bytes per 3840 × 2160 pixels, with a 1 KB minimum. At 7680 × 4320 the budget is 3.96 MB. Choose **High quality · flexible size** for quality 95 with no size cap. Both compressed formats are lossy. Encoding starts when you choose a format and the resulting download is available for five minutes or until three newer exports finish.

For source photos with colored speckles, switch on **Reduce color noise** before upscaling. This optional GPU filter gently smooths color while preserving luminance detail. The default is off.

![Black-and-white group photo before and after 4× upscaling](docs/screenshots/compare-group-photo.png)

### 6. Remove the background (optional)
Choose **Remove background** in the header to process an upload at its original size, or open a History result and remove its background. Both versions belong to one History entry. Switch **Keep / Removed** on the canvas or in **Download**, then save the selected version as PNG, AVIF or WebP. The checkerboard shows transparency. Upscaling a transparent source preserves its existing alpha channel.

### 7. Restore or retouch a photo (optional)

- **Restore old photo** is highlighted for likely black-and-white photos. Choose **Black and white** for contrast and scan-noise cleanup, or **Add color** to estimate colors with DDColor. [DDColor examples](https://github.com/piddnad/DDColor)
- **Retouch** opens an editor with exposure, contrast, saturation, warmth, shadows, and highlights. **Auto retouch · RSFNet** applies the suggested adjustments. You can change their strength, see where the model applies the filters, and fine-tune the result. Install the academic and non-commercial RSFNet checkpoint with `Install.bat -IncludeRSFNet`. [RSFNet terms and setup](https://github.com/Vicky0522/RSFNet) · [Paper examples](https://arxiv.org/html/2303.08682#A3)

Restoration starts from the selected upscale. Adjust **Scan cleanup**, **Color intensity**, and **Face color**, or use the tone controls to fine-tune the result. DDColor starts with **Face color** at 65%. On an already colorized photo, open **Retouch** for the same face control. Drag the divider to compare, scroll or use **−** and **+** to zoom, and drag the image to pan. **Save to History** adds a full-size PNG as a new entry. The editor supports up to 64 megapixels.

### 8. Deblur a photo (optional)

Select **Deblur** in the header to process a photo at its current size. Open a photo, use the current result, or select **Load example** for the chosen mode. Click **Deblur image** or **Deblur result** to open the comparison and save a PNG in History.

| Blur type | When to use it |
|---|---|
| **Auto** | Let DeMoE pick the mode |
| **Defocus** | Missed focus or soft lens blur |
| **Low-Light** | Blur in dim or night photos |
| **Global-Motion** | Camera shake across the frame |
| **Synth-Global-Motion** | Try the model trained on simulated camera shake |
| **Local-Motion** | A moving subject or a blurred region |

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

### Historical photo detail at 4×

**1600 × 1393 → 6400 × 5572.** The comparison is zoomed in on faces and fabric. Original on the left, upscale on the right.

![Zoomed comparison of a historical group photo, from a blurry grayscale original to a detailed grayscale upscale](docs/screenshots/compare-historical-group-detail.png)

### Royal procession at 4×

**800 × 574 → 3200 × 2296.** Two views of the same photo show detail in King Ferdinand’s uniform and Queen Marie’s clothing.

![Original and upscaled close-up of King Ferdinand’s face, helmet, and medals](docs/screenshots/compare-king-ferdinand-detail.png)

![Original and upscaled views of Queen Marie and King Ferdinand in a procession](docs/screenshots/compare-royal-procession.png)

### Historic street at 4×

**800 × 521 → 3200 × 2084.** The split view shows storefront lettering and street detail.

![Original and upscaled historic street scene with storefront signs, a cyclist, and cobblestones](docs/screenshots/compare-historic-street.png)

### Historic cityscape at 4×

**900 × 799 → 3600 × 3196.** The aerial comparison shows rooflines and building detail.

![Original and upscaled aerial view of a historic city with church towers and tightly packed rooftops](docs/screenshots/compare-historic-cityscape.png)

### Portrait close-ups at 4×

![Two close-up portrait comparisons showing differences in hair, skin texture, and eyes](docs/screenshots/compare-portrait-closeups.png)

### Upscaled and colorized photos

**Vehicles, 640 × 640 → 2560 × 2560.** Black-and-white original on the left, 4× upscale with DDColor on the right.

![Before-and-after comparison of a black-and-white vehicle photo and its colorized 4× upscale](docs/screenshots/compare-colorized-vehicles.png)

**Dinner scene, 1200 × 800 → 4800 × 3200.** Black-and-white original on the left, 4× upscale with DDColor on the right.

![Before-and-after comparison of a black-and-white dinner photo and its colorized 4× upscale](docs/screenshots/compare-colorized-dinner.png)

---

## 📜 Credits

Xync-image-upscale is built on the work of:

- **Kandinsky ImageSR 2.0** by [Kandinsky Lab](https://huggingface.co/kandinskylab/Kandinsky-ImageSR-2.0), ComfyUI version by [NidAll](https://huggingface.co/NidAll/Kandinsky-ImageSR-2.0-ComfyUI) (MIT)
- **Kandinsky ImageSR 2.0 nodes** by [NidAll](https://github.com/NidAll/ComfyUI-Kandinsky-ImageSR2) (GPL-3.0)
- **ComfyUI** by [Comfy Org](https://github.com/comfyanonymous/ComfyUI) (GPL-3.0)
- **BiRefNet** by [ZhengPeng7](https://huggingface.co/ZhengPeng7/BiRefNet), packaged by [Comfy-Org](https://huggingface.co/Comfy-Org/BiRefNet) (MIT)
- **FLUX.1 VAE**, packaged by [Comfy-Org](https://huggingface.co/Comfy-Org/Lumina_Image_2.0_Repackaged)
- **DDColor** by Kang et al. [Colorization model](https://github.com/piddnad/DDColor)
- **YuNet** from OpenCV Zoo. [Face detection model](https://huggingface.co/opencv/face_detection_yunet)
- **DeMoE** by Feijoo et al. and CIDAUT. [Deblur model and license](https://huggingface.co/Cidaut/DeMoE)
- **RSFNet** by Ouyang et al. [Retouch model and terms](https://github.com/Vicky0522/RSFNet)
