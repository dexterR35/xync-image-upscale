# Xync Upscale for Windows

## Install

1. Run **Xync-Upscale-Setup-x64.exe** from the `dist` folder. This is an online installer. A fresh setup downloads about 11–12 GB for the image tools. Allow 18 GB of free space on an internal NTFS drive, plus room for your work.
2. Wait for the CUDA check. Setup shows the CPU, system memory, GPU, VRAM and CUDA version supported by the driver. If no supported GPU can open a CUDA context, setup exits before creating the installation folder or downloading files.
3. Choose a parent folder if you want to use another drive. Setup creates its own **Xync Upscale** folder. Select any optional tools and click **Install**.
4. Choose **Open Xync** or launch **Xync Upscale** from Start. Drop a photo into the window, select a scale, and click **Upscale image**. Use **Download** to save an export.

To share Xync, link to the [release page](https://github.com/dexterR35/xync-image-upscale/releases) with the matching source and checksums. Setup installs the program and its dependencies. No separate Python or CUDA Toolkit setup is needed. Windows may show an unknown publisher warning on builds without Authenticode.

This is a per-user x64 desktop application. It runs the Xync workspace in Microsoft Edge WebView2 with its own local Python and ComfyUI processes. Setup checks for WebView2 and Visual C++ x64 and uses Microsoft's signed installers when needed. Windows may ask for permission to install a missing Microsoft component. The desktop edition binds only to loopback. The separate browser edition keeps its original ports and library.

### Returning to a running job

The **Image queue** shows your source thumbnail, scale, place in line or running time. Switch to Video, return to Image tools or reload the page to follow the same job. Select **New image** to submit another job. Click a queue entry to reopen its original or finished comparison. Dismissing a finished item leaves its saved result in History. Each browser profile sees its own queue. Closing the desktop app stops its engine and ends unfinished work.

### Requirements

- Windows 10 x64 version 1803 or later, or Windows 11 x64, with .NET Framework 4.8, Windows PowerShell 5.1 and the Windows curl tool.
- A supported NVIDIA GPU and a current driver. Setup selects the usable GPU with the most dedicated memory. It runs a PyTorch CUDA calculation before downloading the large model files.
- 12 GB VRAM and 16 GB RAM recommended. Smaller GPUs may run out of memory. A separate CUDA Toolkit installation is unnecessary.
- Internet access for missing components. The SHA-256 file next to the installer identifies this build.

| GPU examples | Runtime selected by setup | Notes |
|---|---|---|
| GTX 1080 and 1080 Ti | CUDA 12.6 | No native BF16 acceleration. Video setup is disabled for Pascal. |
| GTX 16 and RTX 20 series | CUDA 13.0 or CUDA 12.6 depending on the driver | No native BF16 acceleration. RTX HDR requires RTX hardware. |
| RTX 30 and 40 series | CUDA 13.0 or CUDA 12.6 depending on the driver | Native BF16 support. |
| RTX 50 series including 5060 Ti | CUDA 13.0 | Update the NVIDIA driver if the CUDA check fails. |

This table describes CUDA runtime selection. Kandinsky upscaling also requires BF16 support. Older cards may fail to run the model even when the CUDA check succeeds.

### Models

| Selection | What setup installs |
| --- | --- |
| Included | Kandinsky ImageSR 2.0 BF16, FLUX VAE, BiRefNet, DDColor Tiny, YuNet, AVIF encoder and preview libraries |
| Video | Both RelayVSR pairs, NVIDIA VFX, and a private FFmpeg if one is unavailable on PATH. Allow 11 GB extra. |

For all three image scales, Xync loads the [full BF16 checkpoint](https://huggingface.co/NidAll/Kandinsky-ImageSR-2.0-ComfyUI) with the [NidAll ComfyUI loader](https://github.com/NidAll/ComfyUI-Kandinsky-ImageSR2/tree/9babb2e8287bc2fefd7b975825925318fba1414f). Xync requests `bfloat16` for the transformer, matching the [Kandinsky Lab inference example](https://huggingface.co/kandinskylab/Kandinsky-ImageSR-2.0). Previous optional image weights stay on disk and are ignored. Video uses separate RelayVSR models.

Review the model providers and terms in the [project credits](../README.md#-credits). Setup validates model files against their SHA-256 fingerprints before use. Cancellation or an interrupted connection can leave files for the next run to resume.

## Maintain the installation

For v1.0.1, finish any jobs, quit Xync and run the [latest installer](https://github.com/dexterR35/xync-image-upscale/releases/latest/download/Xync-Upscale-Setup-x64.exe) once. Choose **Repair / update** at the existing location to reuse verified models.

From 1.0.2, Xync checks GitHub when the workspace opens by default. In 1.0.5 you can clear **Check GitHub for updates when Xync opens** in Setup or use `--no-update-check` during unattended setup. You can still click **Check for updates** at the bottom of the window. Save edits and let all jobs and downloads finish. Choose **Update now** and confirm the restart. Xync verifies the release signature before replacing application files. The private runtime, models, preferences and History stay in place. If you are offline, you can still process files locally and check again later.

If an update stops, choose **View update log** or open `update.log` in the installation folder. Setup 1.0.5 records the real file behind each temporary name, the SHA-256 digest and whether recovery was verified. If security software blocked a file, stop and have the alert reviewed before continuing. A missing file alone cannot identify the cause. If recovery is incomplete, keep the backup folder listed in the log and use **Repair / update** after review. An older desktop cannot log failures that occur before the new Setup starts.

[Code signing policy](../docs/CODE-SIGNING.md) · [Privacy policy](../docs/PRIVACY.md) · [Model licenses](../docs/MODEL-LICENSES.md) · [Software notices](../docs/THIRD-PARTY-NOTICES.md)

Close the app, rerun the installer, and select **Repair / update** to refresh application files, verify the selected weights, or add components. Existing optional components remain in place. After an interrupted first installation, select the same parent folder again. A setup error leaves the private runtime and download cache available for another attempt.

| Location under the install folder | Contents |
| --- | --- |
| `app\Xync Upscale.exe` | Desktop program |
| `app\input` and `app\output` | Media and saved results |
| `app\.runtime` | Photo models, libraries, thumbnails and temporary files |
| `ComfyUI_windows_portable` | Private engine, Python, CUDA libraries and large models |
| `profile` | WebView2 preferences and cache |
| `setup.log`, `app\desktop.log`, `app\comfy.log` | Setup, startup and engine diagnostics |
| `update.log` | Update checks, verification and recovery diagnostics |

Use **Settings → Apps → Installed apps → Xync Upscale → Uninstall**. Confirm removal of the desktop program, private runtime, models and shortcuts. Input and output media are preserved in the application folder. Files you exported elsewhere are unaffected.

## Build and test

On a supported Windows machine, run from the project root in PowerShell.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\windows\build.ps1 -Test
```

The build compiles a CUDA preflight using the .NET Framework x64 compiler. After the probe succeeds it acquires a pinned, SHA-256-verified Microsoft WebView2 SDK from NuGet, builds the desktop host and packages a file allowlist into the setup executable. No user media, logs, local Python installation or weights are embedded. The test switch exercises driver errors, device selection, real and masked CUDA, provisioning fixtures and the compiled installer's refusal path. Generated build files are in `.install\build` and the distributable installer and checksum are in `dist`.

For unattended deployment the installer accepts `--quiet`, `--dir=D:\Xync Upscale`, `--no-desktop`, `--video` and `--no-update-check`. Quote the entire path argument when it contains spaces. On an existing installation, use the same path. Exit codes are 0 for success, 1 for an error, 2 for an unsupported PC and 3 for interactive cancellation.

For local migrations only, `--source-comfy=<trusted ComfyUI_windows_portable folder>` and `--source-runtime=<trusted Xync .runtime folder>` copy compatible dependencies and selected models. Use only a trusted runtime because setup executes Python from that copy. The app does not load the source installation after provisioning.

An installed host supports `--smoke-test`. It loads the workspace, checks the DOM, waits for the CUDA engine and Kandinsky nodes, and shuts down. Run with the main window closed and inspect `app\desktop.log` and the process exit code. This test does not submit a render.

For a clean installation test, run the same installer with `--quiet --portable "--dir=D:\Test\Xync Upscale"` using a new local directory. This uses the production downloader without local import, shortcuts or uninstall registration. On compatible pre-Blackwell GPUs, add `--cuda12` to test the older CUDA build. The WebView2 queue test in `windows\tests\queue\Test-Queue.ps1` uses simulated jobs by default. For real model inference, run the installed Python with `windows\tests\render.py "<install>\app" --queue-ui` from the project directory.
