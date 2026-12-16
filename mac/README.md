# Xync Upscale for Mac · Kandinsky Metal beta

Xync uses the same Kandinsky ImageSR 2.0 BF16 checkpoint and FLUX VAE as the standard Windows image workflow. One local Metal pipeline handles 1× enhancement and 2× and 4× upscaling. The app stops with a visible error if the model, available memory or Metal device cannot process the image.

## Choose a Mac build

Use **Apple menu → About This Mac**. Download the matching disk image from [Mac releases](https://github.com/dexterR35/xync-image-upscale/releases).

| Your Mac | Disk image |
|---|---|
| Intel processor and compatible AMD Metal graphics, including the 2020 iMac with Radeon Pro 5700 XT | Intel |
| Apple M series chip, including M1, M2, M3, M4 and M5 | AppleSilicon |

The beta targets macOS Ventura 13 or later with PyTorch Metal support. The main model uses about 8 GB of GPU memory before working buffers. Allow substantial headroom for macOS, the display, and temporary buffers. Start with a small image. Memory use and speed vary with the hardware. This app runs on macOS only.

The beta uses an ad hoc signature and has no Apple Developer ID notarization. Compare the DMG's SHA-256 with the checksum on its release page. Review [Apple’s advice on opening downloaded apps](https://support.apple.com/en-us/102445) if macOS warns about the publisher.

## First install or migration

1. Finish any jobs and quit Xync. Open the DMG, drag **Xync Upscale.app** to **Applications**, and replace the old copy. Eject the disk. Beta 1 and 1.0.2 need this one-time manual installation to switch engines.
2. Launch Xync. Choose **Download models** to install about 8.3 GB of weights. The app checks the same file sizes and SHA-256 digests as Windows. Interrupted transfers can resume. Processing works offline once both files are verified.
3. Choose an image. Select **1×** to enhance at the original size, **2×** to double both dimensions, or **4×** to quadruple them. Start with **Balanced**.
4. Choose **Faithful**, **Balanced** or **Texture**, or set Creativity from 0 to 8. Raising Creativity can generate details that were absent in the original. For sensitive areas, enable **Protect details**, paint a mask and adjust the inside and outside values and feathering.
5. Turn on **Reduce color noise** for colored speckles. **Deblur with upscale** is optional. Its DeMoE CPU filter requires a separate download and non-commercial use. The upscaler itself always uses Kandinsky on Metal.
6. Use **New image** to queue another job. Select a thumbnail to reopen a job. **History** in the top bar shows saved results. **File → Show History Folder** opens the output directory. Press **⌘S** to save a PNG.

Closing the app ends unfinished jobs. History, originals, masks and models stay in `~/Library/Application Support/Xync Upscale for Mac`. The workspace uses a private loopback session and never starts a public tunnel.

## Updates and troubleshooting

From Mac 1.0.3 onward, use **Xync Upscale → Check for Updates** and **Update Now**. Xync verifies the update for your CPU architecture and keeps compatible weights and saved work in place. The update ZIP is reserved for the app. A failed launch triggers a rollback.

If the GPU check or an upscale fails, open **View → Show Engine Log**. Include your macOS version, GPU name, image dimensions and error when reporting a problem. Exclude private paths and media. The beta has no alternative upscaler or CPU inference mode.

## Scope and verification

- Image inputs under 30 MB, up to 16 megapixels. Outputs up to 64 megapixels, under 25,000 pixels per side. 4× accepts at most 4 megapixels of input.
- [Kandinsky ImageSR 2.0](https://huggingface.co/kandinskylab/Kandinsky-ImageSR-2.0) by Kandinsky Lab, using the [NidAll folded checkpoint](https://huggingface.co/NidAll/Kandinsky-ImageSR-2.0-ComfyUI) and FLUX VAE in [models.json](../models.json). The checkpoint is stored in BF16. Mac computes the transformer using FP16 and FP32 and the VAE in FP32. Outputs may differ slightly from CUDA.
- One 1024-pixel output tile at a time, with 25% overlap and pixel-space blending. Masks use separate Kandinsky passes where both creativity levels apply. Transparency is preserved independently.
- Windows-only tools such as video, INT8 acceleration, background removal, colorization and automatic photo retouch are outside this image-upscaling beta.

Build on the target architecture with Xcode 16.4 and Python 3.12. To exercise all three scales with the actual checkpoint on a physical Mac, first install the models in Xync and then run the last command.

```sh
python -m pip install --only-binary=:all: -r mac/requirements.txt
bash mac/build.sh
weights="$HOME/Library/Application Support/Xync Upscale for Mac/models"
python -m mac.check_kandinsky --model "$weights/kandinsky-imagesr-2.0-bf16.safetensors" --vae "$weights/ae.safetensors"
```

The build checks native packaging, the runtime, WebKit controls, queue, signatures, update, rollback and the mounted DMG. A virtual runner without Metal cannot validate physical GPU execution. The real-weight diagnostic requires Metal by default.
