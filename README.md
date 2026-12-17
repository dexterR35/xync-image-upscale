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

## Desktop downloads

**[What's new in 1.0.4](https://github.com/dexterR35/xync-image-upscale/blob/v1.0.4/CHANGELOG.md)** · [Windows release and checksums](https://github.com/dexterR35/xync-image-upscale/releases/tag/v1.0.4) · [Mac beta and checksums](https://github.com/dexterR35/xync-image-upscale/releases/tag/mac-v1.0.4)

| Platform | Install | Updates |
|---|---|---|
| Windows 10 or 11 x64, supported NVIDIA GPU | [Windows installer](https://github.com/dexterR35/xync-image-upscale/releases/download/v1.0.4/Xync-Upscale-Setup-x64.exe) · [Windows guide](windows/README.md) | **Check for updates** at the bottom of the window |
| Mac beta with Metal, macOS 13 or later | [Intel DMG](https://github.com/dexterR35/xync-image-upscale/releases/download/mac-v1.0.4/Xync-Upscale-Mac-1.0.4-Intel.dmg) · [Apple Silicon DMG](https://github.com/dexterR35/xync-image-upscale/releases/download/mac-v1.0.4/Xync-Upscale-Mac-1.0.4-AppleSilicon.dmg) · [Kandinsky Mac guide](mac/README.md) | **Xync Upscale → Check for Updates** |

On Windows 1.0.1, finish your jobs, quit Xync and choose **Repair / update** at the existing location. On Mac 1.0.1 or 1.0.2, replace the app in Applications from the matching DMG, then choose **Download models** once to install Kandinsky and the FLUX VAE. From Windows 1.0.2 and Mac 1.0.3 onward, choose **Update now** for future releases. The updater verifies the download and reuses compatible models.

[All releases](https://github.com/dexterR35/xync-image-upscale/releases) · [Publishing guide for maintainers](release/README.md)

## 👋 About

- **Upscale** at 1×, 2× or 4× with Kandinsky ImageSR 2.0.
- **Upscale video** at 2× or 4× with RelayVSR, or use the NVIDIA RTX preset for 10-bit HDR. [Video setup and models](#video-upscale-and-hdr)
- **Deblur** with DeMoE as a standalone tool or as a stage before or after upscale.
- **Restore and colorize** old photos with DDColor, with controls for scan cleanup, color intensity, and face color.
- **Remove background** from an upload or a saved result. History keeps the original and the cutout together.
- **Retouch and export** a saved photo. Compare it with the original at 1:1, then download a PNG, GPU-encoded AVIF, or WebP.

---

## Windows desktop app

Open **`dist\Xync-Upscale-Setup-x64.exe`** from a Windows build. Setup checks CUDA first, then installs a private engine and verifies model downloads. Launch **Xync Upscale** from Start or the desktop. Closing its window stops the private engine. The desktop app keeps its own history.

See the [Windows setup and build guide](windows/README.md) for requirements, optional models, repair, logs, and the build command.

## 🚀 Browser edition quick start

1. Double-click **`Install.bat`** (first time only, takes a while: it downloads about 11 GB).
2. Double-click **`Start Server.bat`**. The app opens in your browser at http://127.0.0.1:8012.
3. Drop a still image on the canvas, pick **2×** or **4×**, and click **Upscale image**.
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

## Video upscale and HDR

Open **Video upscale** from the image workspace. All three presets accept SDR footage. Scale applies to both width and height.

| Preset | Output dimensions | Output frame rate | Processing |
|---|---|---|---|
| RelayVSR 2× | 2× each dimension | Source frame rate | Upscales with the 2× RelayVSR model |
| RelayVSR 4× | 4× each dimension | Source frame rate | Upscales with the 4× RelayVSR model |
| RTX Video Enhance: HDR | 2× each dimension | Source frame rate on GeForce RTX 20/30 series, 2× on GeForce RTX 40 series and newer | Applies NVIDIA Ultra super resolution and converts SDR to 10-bit BT.2020 HLG HDR |

For example, a 1920 × 1080 clip at 30 fps becomes 3840 × 2160 at 30 fps with RTX HDR on a GeForce RTX 3080 Ti. On a GeForce RTX 4090, frame generation brings the HDR output to 60 fps.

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

---

![Comparing a portrait before and after](docs/screenshots/compare-portraits.jpg)

![Black-and-white group photo before and after 4× upscaling](docs/screenshots/compare-group-photo.png)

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

### Video models and effects

- **[RelayVSR 4×](https://github.com/kopperx/RelayVSR)** by Xijun Wang and colleagues is the original video upscaling model.
- **[RelayVSR 2×](https://huggingface.co/lightx2v/RelayVSR_X2)** was adapted and trained by LightX2V for native 2× upscaling.
- **[Comfy Org](https://huggingface.co/Comfy-Org/RelayVSR)** packaged both INT8 video models and their matching FP32 Flash VAE decoders. See the [video model files and checksums](video-models.json).
- **[NVIDIA RTX Video](https://developer.nvidia.com/rtx-video-sdk)** powers super resolution, HDR conversion and frame generation on supported GPUs through [Comfy Org’s NVIDIA VFX nodes](https://github.com/Comfy-Org/ComfyUI_Nvidia_VFX_Nodes).

### Image models

- **[Kandinsky ImageSR 2.0](https://huggingface.co/kandinskylab/Kandinsky-ImageSR-2.0)** by Kandinsky Lab upscales images. NidAll provides the [BF16 and INT8 weights](https://huggingface.co/NidAll/Kandinsky-ImageSR-2.0-ComfyUI) (MIT).
- **[FLUX.1 VAE](https://huggingface.co/black-forest-labs/FLUX.1-schnell)** by Black Forest Labs decodes the upscaled image. [Weights packaged by Comfy Org](https://huggingface.co/Comfy-Org/Lumina_Image_2.0_Repackaged).
- **[BiRefNet](https://huggingface.co/ZhengPeng7/BiRefNet)** by Peng Zheng and colleagues removes backgrounds. [Weights packaged by Comfy Org](https://huggingface.co/Comfy-Org/BiRefNet) (MIT).
- **[DDColor Tiny](https://github.com/piddnad/DDColor)** by Xiaoyang Kang and colleagues colorizes photos. [ONNX conversion by ipsilondev](https://huggingface.co/ipsilondev/ddcolor-onnx).
- **[YuNet](https://huggingface.co/opencv/face_detection_yunet)** by Wei Wu, Hanyang Peng and Shiqi Yu detects faces for the Face color adjustment. OpenCV Zoo provides the weights.
- **[DeMoE](https://huggingface.co/Cidaut/DeMoE)** by Daniel Feijoo and colleagues at CIDAUT AI, POSTECH and the University of Würzburg powers optional deblurring.
- **[RSFNet](https://github.com/Vicky0522/RSFNet)** by Wenqi Ouyang and colleagues powers optional automatic retouching. [Model weights](https://huggingface.co/Vicky0522/RSFNet-models).

### Processing tools

- **[ComfyUI](https://github.com/Comfy-Org/ComfyUI)** by Comfy Org and **[Kandinsky ImageSR 2.0 nodes](https://github.com/NidAll/ComfyUI-Kandinsky-ImageSR2)** by NidAll run the Windows image pipeline (GPL-3.0).
- **[FFmpeg](https://ffmpeg.org/)** and **[PyAV](https://github.com/PyAV-Org/PyAV)** handle video decoding, validation and export.
- **[libvips](https://www.libvips.org/)** generates image previews and **[av1gpu](https://github.com/maddog107/av1gpu)** encodes AVIF exports on the GPU.
