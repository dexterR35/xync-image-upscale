"""Tiled one-step Kandinsky ImageSR 2.0 pipeline for the Mac worker.

The VAE and diffusion transformer run in separate stages to leave GPU memory
available for 1024px tiles. The host only prepares pixels and composites the
result. No substitute network or interpolated output is returned on failure.
"""
import gc
import math

import numpy as np
from PIL import Image
import torch
import torch.nn.functional as F

from mac.kandinsky_dit import DiT
from mac.kandinsky_vae import VAE

TILE = 1024
# Feathering can leave fully opaque tiles just below 1 in FP32. Avoid an
# entire second inference pass for differences far below an 8-bit step.
MASK_EPSILON = 1e-5


def positions(length, tile):
    end = max(0, length - tile)
    return [*range(0, end, tile * 3 // 4), end]


def window(first, last):
    axis = torch.hann_window(TILE, periodic=True)
    if first:
        axis[:TILE//2] = 1
    if last:
        axis[TILE//2:] = 1
    return axis


def denoise(rgb):
    # Same 3x3 luminance-preserving chroma filter as the Windows workflow.
    clean = torch.empty_like(rgb)
    for start in range(0, rgb.size(1), 128):
        y0, y1 = max(0, start - 1), min(rgb.size(1), start + 128)
        r, g, b = rgb[:, y0:y1+1].unbind()
        y = .299*r + .587*g + .114*b
        uv = torch.stack((r-y, b-y))
        patches = F.pad(uv, (1, 1, 1, 1), mode="replicate").unfold(1, 3, 1).unfold(2, 3, 1)
        median = patches.flatten(-2).median(-1).values
        dr, db = (median - uv).clamp(-.06, .06) * .5
        row = torch.stack((r+dr, g-(.299*dr+.114*db)/.587, b+db)).clamp(0, 1)
        clean[:, start:y1] = row[:, start-y0:y1-y0]
    return clean


def protect_mask(path, height, width, feather):
    with Image.open(path) as image:
        m = torch.from_numpy(np.array(image.convert("L"))).float() / 255
    m = F.interpolate(m[None, None], (height, width), mode="bilinear", align_corners=False)
    if feather:
        sigma = max(.5, feather / 3)
        radius = math.ceil(3 * sigma)
        k = torch.arange(-radius, radius+1).float().div(sigma).square().mul(-.5).softmax(0)
        # Work in strips to cap temporary memory for high-resolution masks.
        for _ in range(2):
            for part in m.split(64, dim=2):
                block = F.pad(part, (radius, radius, 0, 0), mode="replicate")
                part.copy_(F.conv2d(block, k[None, None, None, :]))
            m = m.transpose(-1, -2)
    return m[0, 0].clamp_(0, 1)


def release(device):
    gc.collect()
    if device.type == "mps":
        torch.mps.synchronize()
        torch.mps.empty_cache()
    elif device.type == "cuda":  # Cross-platform verification on a development machine
        torch.cuda.empty_cache()


@torch.inference_mode()
def upscale(image, weights, codec, device, factor, creativity, progress, *,
            mask=None, creativity_protect=2, feather_px=24, chroma_denoise=False):
    if factor not in (1, 2, 4):
        raise ValueError("Invalid scale.")
    rgb = torch.from_numpy(np.array(image.convert("RGB"))).permute(2, 0, 1).float().div_(255)
    if chroma_denoise:
        rgb = denoise(rgb)
    width, height = image.width * factor, image.height * factor
    tile = TILE // factor
    xs, ys = positions(image.width, tile), positions(image.height, tile)
    rgb = F.pad(rgb[None], (0, max(0, tile-image.width), 0, max(0, tile-image.height)), mode="replicate")
    protection = protect_mask(mask, height, width, feather_px) if mask is not None and creativity_protect != creativity else None
    cells = []
    for y in ys:
        for x in xs:
            top, left = y * factor, x * factor
            m = None if protection is None else protection[top:top+TILE, left:left+TILE]
            levels = []
            if m is None or m.min() < 1 - MASK_EPSILON:
                levels.append(creativity)
            if m is not None and m.max() > MASK_EPSILON:
                levels.append(creativity_protect)
            cells.append((top, left, levels))
    count = sum(len(levels) for _, _, levels in cells)
    progress(2)
    vae = VAE(codec, device, torch.float32)
    latents = []
    for i, (top, left, _) in enumerate(cells, 1):
        y, x = top//factor, left//factor
        crop = rgb[:, :, y:y+tile, x:x+tile]
        if factor != 1:
            crop = F.interpolate(crop, (TILE, TILE), mode="bicubic", align_corners=False).clamp_(0, 1)
        latents.append(vae.encode(crop).cpu())
        progress(3 + 22*i//len(cells))
    del vae, rgb, crop
    release(device)

    model = DiT(weights, device, torch.float16)
    corrected = []
    for i, (_, _, levels) in enumerate(cells):
        for level in levels:
            corrected.append(model(latents[i], factor, level).cpu())
            progress(26 + 47*len(corrected)//count)
    del model, latents
    release(device)

    vae = VAE(codec, device, torch.float32)
    output = torch.zeros(3, height, width)
    total = torch.zeros(height, width)
    current = 0
    for top, left, levels in cells:
        h, w = min(TILE, height-top), min(TILE, width-left)
        region = (slice(top, top+h), slice(left, left+w))
        weight = (window(top == 0, top == ys[-1]*factor)[:h, None] *
                  window(left == 0, left == xs[-1]*factor)[None, :w])
        total[region] += weight
        for level in levels:
            pixels = vae.decode(corrected[current]).cpu()[0, :, :h, :w]
            if not torch.isfinite(pixels).all():
                raise FloatingPointError("The VAE produced non-finite pixels.")
            if len(levels) == 2:
                m = protection[region]
                pixels.mul_(m if level == creativity_protect else 1-m)
            output[:, top:top+h, left:left+w].addcmul_(pixels, weight)
            current += 1
            progress(73 + 24*current//count)
    if total.min() <= 0:
        raise RuntimeError("The upscale left an uncovered tile.")
    pixels = output.div_(total).clamp_(0, 1).mul_(255).round_().byte().permute(1, 2, 0)
    result = Image.fromarray(pixels.numpy())
    if "A" in image.getbands():
        result.putalpha(image.getchannel("A").resize(result.size, Image.Resampling.LANCZOS))
    return result
