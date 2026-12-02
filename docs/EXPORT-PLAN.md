# Upscale export build plan

1. Keep the saved PNG as the master. Open the same Download menu from a fresh upscale or a History result, including a result too large for the preview. Use the background version currently selected.
2. Read the dimensions from the saved file. Keep AVIF at full resolution. For WebP, fit within 16,383 pixels per side while preserving aspect ratio. Show each format’s dimensions before encoding.
3. Give both formats 990,000 bytes per 8,294,400 exported pixels, rounded down, with a 1,024-byte minimum. Run the quality search on demand and check the encoded byte count. Offer quality 95 with flexible size when fine texture matters more than the target.
4. Encode AVIF on NVIDIA CUDA with the slow preset and perceptual image tuning. Encode WebP with Pillow’s libwebp encoder. Keep the server responsive during export and make the result available as a temporary download.
5. Offer light color denoising before upscale, off by default. Process the source in overlapping strips and preserve its luminance and any alpha channel.
