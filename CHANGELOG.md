# Xync Upscale v1.0.5 (unreleased)

## Windows

- Xync now targets Windows only. The last Mac beta was 1.0.4.
- **View update log** shows where an update stopped. Setup maps temporary files to their package names and records their SHA-256 digests in `update.log`.
- Setup verifies staged and installed files. If recovery fails, it keeps the remaining backups and explains how to repair the installation.
- Startup update checks can be disabled during setup. Manual checks remain available.
- The release workflow supports separate Authenticode signing of the desktop and installer, pending SignPath approval and configuration.

## Model and license changes

- Image upscaling uses the full Kandinsky BF16 model and requests BF16 computation on all GPUs. Older GPUs without BF16 support may fail to upscale. The installer skips the old 4 GB fallback. Existing downloads stay on disk. RelayVSR video models are unchanged.
- Removed DeMoE deblurring and RSFNet automatic retouch from the desktop and browser editions. Manual photo adjustments and previously saved results remain available. Existing model downloads are left untouched.
- Added GPL-3.0-only for Xync's own code, source links, [model licenses](docs/MODEL-LICENSES.md) and [third-party notices](docs/THIRD-PARTY-NOTICES.md).

# Xync Upscale v1.0.4

[Windows x64](https://github.com/dexterR35/xync-image-upscale/releases/tag/v1.0.4) · [Mac beta for Intel and Apple Silicon](https://github.com/dexterR35/xync-image-upscale/releases/tag/mac-v1.0.4)

Both platforms now preserve shading and transparency when importing 16-bit grayscale scans.

## Windows and browser

- Jobs stay in the queue when you switch tools or the engine briefly stops reporting progress. Deleting a result from History preserves source files still in use.
- Cancelling a video during the final checks no longer leaves an MP4 in History. Queued videos cancel immediately.
- Setup isolates interrupted installations. Model downloads check space on each destination drive and account for partially downloaded files.
- The desktop app warns before closing with work or downloads in progress. Closing Analytics with Escape no longer cancels an upscale.
- The browser edition now accepts only local connections.

## Mac beta

- Reopening a photo without a mask restores its Creativity setting. Fully protected tiles avoid an extra processing pass.
- An unreadable optional DeMoE model no longer blocks startup. **Save PNG** no longer exports the previous image while a new result is loading.

Use **Check for updates** on Windows 1.0.2 or Mac 1.0.3. Updates keep compatible models and History. For older versions, follow the [1.0.4 installation instructions](https://github.com/dexterR35/xync-image-upscale/blob/v1.0.4/README.md#desktop-downloads).

# Xync Upscale for Mac v1.0.3 beta

- Both Mac builds use the same Kandinsky ImageSR 2.0 BF16 checkpoint and FLUX VAE as Windows. They require a supported Metal GPU.
- Added native Apple Silicon and Intel builds, 1×, 2× and 4×, the three Creativity presets, mask painting, separate inside and outside values, feathering, color noise reduction and optional DeMoE deblur.
- Install the new DMG once, then download about 8.3 GB of models through the Models button. Future app updates keep compatible weights in Application Support.

See the [Mac guide](https://github.com/dexterR35/xync-image-upscale/blob/mac-v1.0.3/mac/README.md) for hardware requirements, installation and the limits of this beta. Windows remains on v1.0.2.

# Xync Upscale v1.0.2

[Windows setup](https://github.com/dexterR35/xync-image-upscale/releases/tag/v1.0.2) · [Intel Mac Metal beta](https://github.com/dexterR35/xync-image-upscale/releases/tag/mac-v1.0.2)

- Added in-app update checks and user-confirmed installation to Windows and Mac.
- Added signature verification, busy queue protection and rollback for failed replacements.
- App updates preserve your models and library. Windows keeps its existing runtime. The Mac updater downloads an app archive without model weights.
- Version tags build and test each selected platform on GitHub Actions, with separate releases, checksums and changelogs.

Install this version manually once to enable the updater. See the [Windows](windows/README.md) and [Mac](https://github.com/dexterR35/xync-image-upscale/blob/mac-v1.0.2/mac/README.md) guides for instructions.

# Xync Upscale v1.0.1

**[Download the Windows x64 installer](https://github.com/dexterR35/xync-image-upscale/releases/download/v1.0.1/Xync-Upscale-Setup-x64.exe)** · [SHA-256 checksum](https://github.com/dexterR35/xync-image-upscale/releases/download/v1.0.1/Xync-Upscale-Setup-x64.exe.sha256)

## What's new

- Run Xync in its own Windows window. Setup adds Start menu and desktop shortcuts, installs a private Python and ComfyUI runtime, and checks for Microsoft WebView2 and Visual C++.
- Setup tests the NVIDIA GPU and driver before installing. It chooses CUDA 12.6 for the GTX 1080 and 1080 Ti, CUDA 13.0 for RTX 50 series cards, and a compatible build for GPUs in between. Setup stops if it cannot use CUDA.
- Resume interrupted downloads by running setup again in the same folder. Setup verifies model checksums and lets you add optional video, INT8, deblur and retouch models.
- Track an upscale in the **Image queue** while you switch between Image and Video. Returning or reloading restores the thumbnail, filename, scale and status. Select a finished job to reopen its comparison or **New image** to queue another.

## Install

1. Download and run **Xync-Upscale-Setup-x64.exe**. Windows may show an unknown publisher warning because this build is unsigned.
2. Select your optional models, then click **Install**. The first download needs internet access and includes about 11–12 GB for the standard image tools.
3. Open **Xync Upscale** from Start. Leave the app open until your jobs finish. Closing it stops unfinished work.

Use Windows 10 or 11 x64 with .NET Framework 4.8 and a current NVIDIA driver. Allow 18 GB of free space for image tools or 34 GB with all options. We recommend 16 GB of RAM and 12 GB of VRAM. Smaller cards may run out of memory on large images. GTX 10 series cards use the standard image tools with video and INT8 disabled.

## Update an existing installation

Wait for the queue to finish and close Xync. Download the [latest Windows installer](https://github.com/dexterR35/xync-image-upscale/releases/latest/download/Xync-Upscale-Setup-x64.exe), run it and choose **Repair / update**. Setup keeps your saved images and reuses verified models. Updates are manual in v1.0.1.

See the [Windows guide](https://github.com/dexterR35/xync-image-upscale/blob/v1.0.1/windows/README.md) for troubleshooting and optional model usage restrictions.
