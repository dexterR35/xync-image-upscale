#!/usr/bin/env python3
"""Opt-in real-weight validation of the Mac Kandinsky pipeline, without downloads.

Run python -m mac.check_kandinsky --model <Kandinsky BF16> --vae <ae.safetensors>.
Metal is required by default. --device cuda is only for cross-platform checks.
"""
import argparse
import asyncio
from io import BytesIO
import os
from pathlib import Path
import sys
import time

import numpy as np
from PIL import Image
import torch

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mac.kandinsky import upscale
from mac.weights import CORE, verified


def check(model, vae, device):
    if device.type == "mps":
        if not torch.backends.mps.is_available():
            raise SystemExit("A Mac with Metal acceleration is required.")
        if os.environ.get("PYTORCH_ENABLE_MPS_FALLBACK") == "1":
            raise SystemExit("Disable CPU fallback to validate the Metal kernels.")
    elif not torch.cuda.is_available():
        raise SystemExit("CUDA is unavailable for this development check.")
    for path, spec in zip((model, vae), CORE):
        if not asyncio.run(verified(path, spec)):
            raise SystemExit(f"Size or SHA-256 mismatch for {spec.name}.")
        print(f"Verified {spec.name}", flush=True)

    # Uneven dimensions check the padded tile crop. Include high-frequency
    # chroma, a gradual alpha ramp and a mask spanning both detail settings.
    y, x = np.indices((37, 53))
    alpha = x * 255 // x.max()
    rgb = np.stack((alpha, y * 255 // y.max(), (43*x + 59*y) % 256), axis=-1).astype(np.uint8)
    mask = BytesIO()
    Image.fromarray(np.where(x < 25, 255, 0).astype(np.uint8)).save(mask, "PNG")
    mask.seek(0)
    for factor, creativity in ((1, 0), (2, 4), (4, 8)):
        image = Image.fromarray(rgb)
        if factor != 1:
            image.putalpha(Image.fromarray(alpha.astype(np.uint8)))
        options = dict(mask=mask, creativity_protect=2, feather_px=8, chroma_denoise=True) if factor == 4 else {}
        progress = []
        start = time.monotonic()
        result = upscale(image, model, vae, device, factor, creativity, progress.append, **options)
        size = (image.width * factor, image.height * factor)
        if result.size != size or result.mode != image.mode:
            raise AssertionError(f"Incorrect {factor}x image shape or channels.")
        if not progress or progress != sorted(progress) or progress[-1] < 95:
            raise AssertionError(f"Unexpected progress reports: {progress}")
        if "A" in image.getbands():
            expected = image.getchannel("A").resize(size, Image.Resampling.LANCZOS)
            if result.getchannel("A").tobytes() != expected.tobytes():
                raise AssertionError("The alpha channel changed.")
        actual = np.asarray(result.convert("RGB"))
        baseline = np.asarray(image.convert("RGB").resize(size, Image.Resampling.BICUBIC))
        if actual.std() < 2 or np.array_equal(actual, baseline):
            raise AssertionError("Missing or flat neural output.")
        print(f"PASS {device} {factor}x {result.mode} {size} creativity={creativity}"
              f"{' with dual mask and chroma denoise' if options else ''} in {time.monotonic()-start:.1f}s", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--vae", type=Path, required=True)
    parser.add_argument("--device", choices=("mps", "cuda"), default="mps")
    args = parser.parse_args()
    torch.set_num_threads(min(4, torch.get_num_threads()))
    check(args.model, args.vae, torch.device(args.device))
