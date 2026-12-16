# Xync Upscale for Mac · Intel Metal beta

This beta targets the 2020 Intel iMac with a Radeon Pro 5700 XT. It runs locally on macOS Ventura 13 or later. Drag **Xync Upscale.app** to **Applications** and eject the DMG. The app includes the model, Metal library and runtime. Image processing works offline.

The beta uses an ad hoc signature and has no Apple Developer ID notarization. Before opening, compare the SHA-256 with the checksum for the DMG in the [Mac release](https://github.com/dexterR35/xync-image-upscale/releases/tag/mac-v1.0.2). Review [Apple’s advice on opening downloaded apps](https://support.apple.com/en-us/102445) if macOS warns about the publisher.

## Updates

If you have beta 1, finish your jobs, quit Xync and replace the old copy in Applications using the 1.0.2 DMG. Keep the name **Xync Upscale.app**. The disk image includes a model for first installations.

From 1.0.2, Xync checks GitHub for new Intel Mac versions at startup. Choose **Xync Upscale → Check for Updates**, finish all jobs, save your work and click **Update Now**. Xync verifies the signed ZIP, reuses the installed model and reopens the workspace. Leave the ZIP to the updater. If the installed model is missing or incompatible, use the full DMG for that version. Your History stays in Application Support.

## First test

1. Open the app and check **Processing**. Expect **Metal** and the Radeon’s name. The app runs a tiny image through all 34 convolution layers and checks the result against reference pixels. A failed check disables submission and keeps the reason visible.
2. Choose a small photo, select **2×** and click **Upscale image**. Use **New image** to add another job, then press **⌘R**. The same queue, thumbnails and progress should return.
3. Select a completed result. Move the divider to compare it to the original. Use **Save PNG** or **⌘S** to export. The **File** menu can open the History folder.
4. If the engine fails, open **View → Show Engine Log**. Include your macOS version, GPU name, image dimensions and the error message when reporting a problem. Avoid sharing private media or paths.

Keep the app open during a render. Closing the window stops unfinished jobs. Saved images, originals and History stay in `~/Library/Application Support/Xync Upscale for Mac`. The workspace talks to a private 127.0.0.1 port with a launch-specific session. It does not start a tunnel.

## Scope

- Local 1× enhancement and 2× / 4× image upscaling. The interface and image queue use the shared Xync web assets inside a Swift AppKit and WebKit window.
- [Real-ESRGAN general x4v3](https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0) by Xintao Wang and contributors. Xync evaluates the SRVGGNetCompact weights in Metal. Each 256-pixel tile has 34 pixels of context where available. The final layer reconstructs 4× pixels, which are averaged for smaller scales. The app resizes transparency separately.
- Input under 30 MB, up to 16 megapixels. Maximum output 64 megapixels. Each side must stay below 25,000 pixels. A 4× upscale accepts up to 4 megapixels of input.
- Results differ from Windows Kandinsky. This image beta excludes video, NVIDIA tools, advanced photo edits and the Windows model manager.

## Build and verification

On an Intel Mac with Xcode 16.4 including the Metal tools, Python 3.12 and a fresh virtual environment, run from the project root.

```sh
python -m pip install --only-binary=:all: -r mac/requirements.txt
bash mac/build.sh
```

The build pins the model digest, converts its fixed tensor layout without loading pickle code and compiles the Metal library for Intel Macs. It also compiles the convolution into a SIMD verification path for small test images. The build compares samples against PyTorch, tests queue and PNG export, mounts the DMG and starts the bundled app in a WebKit smoke test. On a build machine with Metal devices the build additionally exercises the GPU. An Intel VM without a suitable GPU cannot verify the Radeon path. Production requires a real Metal device and never silently falls back to the test implementation.
