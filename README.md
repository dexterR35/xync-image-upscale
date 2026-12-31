<div align="center">

<img src="src/web/logo.png" width="112" alt="Xync Upscale logo">

# Xync Upscale

**Upscale, restore and cut out images on your Windows PC.**

[**Download for Windows x64**](https://github.com/dexterR35/xync-image-upscale/releases/latest/download/Xync-Upscale-Setup-x64.exe) · [What's new in 2.0](CHANGELOG.md) · [Gallery](#gallery)

![Before and after a 4× upscale of a ballroom scene](docs/screenshots/compare-ballroom.jpg)

</div>

## Install

1. Run `Xync-Upscale-Setup-x64.exe`. The installer is 11 MB and downloads PyTorch and the image libraries (2.3 GB) from their publishers.
2. Open **Xync Upscale** and select **Download models**. The five image models (8.9 GB) come directly from Hugging Face. They are free and need no account.
3. Add up to ten images, choose a scale and start. After the downloads, image processing works offline.

You can pause both downloads and continue later. Every file is checked against a pinned SHA-256 digest.

| Requirement | Details |
|---|---|
| System | Windows 10 or 11 x64, Microsoft Edge WebView2 and Visual C++ x64 runtimes |
| Graphics card | NVIDIA with native BF16 support and a driver for CUDA 13 |
| Storage | About 15 GB free during installation, plus room for your images |

The installer is unsigned, so Windows may show an unknown publisher warning. Compare the file with the SHA-256 checksum in the release.

## Tools

| Task | What you can do |
|---|---|
| Enhance and enlarge | Keep the original size or upscale 2× or 4× with Kandinsky ImageSR 2.0. Paint a mask to protect details. |
| Restore photos | Clean up scans, colorize black and white photos and adjust skin tones. |
| Remove backgrounds | Create a cutout from an upload or a previous result. |
| Export | Save PNG, AVIF or WebP, or a ZIP of several results. |

## Build from source

Run `.\Build.ps1` in PowerShell. It downloads the embeddable Python and Inno Setup, verifies both, compiles the desktop launcher and writes the installer and its checksum to `dist`.

`src/packages.json` pins every Python package and `src/models.json` pins every model.

The tests use an installed copy with its models. Set `XYNC_APP` if it is not in the default folder. Run `test/photos.py`, `test/updates.py` and `test/serve.py` with the Python in its `runtime` folder. `serve.py` starts a server with temporary data for the interface tests:

```powershell
npm ci --prefix test
node test/ui.cjs
node test/run.cjs
node test/batch.cjs
node test/updates.cjs
```

`node test/models.cjs <url>` tests the model download and needs an installation without models.

## Publish an update

1. Change `src/version.txt`, add the changes to `CHANGELOG.md` and run `.\Build.ps1`.
2. Create a GitHub release with a matching tag, such as `v2.1.1`, and attach both files from `dist`. The app shows the release's bullet points.
3. Set the update level with a hidden line in the release description. Without it, the update is optional.

| Line | In the app |
|---|---|
| `<!-- update: optional -->` | An update button in the header |
| `<!-- update: recommended -->` | Also asks once at each start |
| `<!-- update: required -->` | Must be installed before the app can be used again |

The level also applies to people who skip that version. The app installs only files from this repository whose SHA-256 checksum matches the one GitHub reports.

## Gallery

![Comparing a portrait before and after](docs/screenshots/compare-portraits.jpg)

![Black-and-white group photo before and after 4× upscaling](docs/screenshots/compare-group-photo.png)

<details>
<summary>More 4× comparisons, historical photos and colorization</summary>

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

</details>

## License

Xync's own code is licensed under the [GNU General Public License version 3 only](LICENSE). Third-party software and model weights keep their own terms. See [model licenses](docs/MODEL-LICENSES.md), [third-party notices](docs/THIRD-PARTY-NOTICES.md) and the [privacy policy](docs/PRIVACY.md).

## Credits

- **[Kandinsky ImageSR 2.0](https://huggingface.co/kandinskylab/Kandinsky-ImageSR-2.0)** by Kandinsky Lab, with [BF16 weights](https://huggingface.co/NidAll/Kandinsky-ImageSR-2.0-ComfyUI) by NidAll
- **[FLUX.1 VAE](https://huggingface.co/black-forest-labs/FLUX.1-schnell)** by Black Forest Labs
- **[BiRefNet](https://huggingface.co/ZhengPeng7/BiRefNet)** by Peng Zheng and colleagues, with the network definition adapted from [ComfyUI](https://github.com/Comfy-Org/ComfyUI)
- **[DDColor Tiny](https://github.com/piddnad/DDColor)** by Xiaoyang Kang and colleagues, with an [ONNX conversion](https://huggingface.co/ipsilondev/ddcolor-onnx) by ipsilondev
- **[YuNet](https://huggingface.co/opencv/face_detection_yunet)** by Wei Wu, Hanyang Peng and Shiqi Yu
- **[PyTorch](https://pytorch.org/)**, **[libvips](https://www.libvips.org/)** and **[av1gpu](https://github.com/maddog107/av1gpu)**
