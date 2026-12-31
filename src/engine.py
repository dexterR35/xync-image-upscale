"""Direct PyTorch inference for the folded NidAll BF16 ImageSR 2.0 weights."""
import json
import time

import numpy as np
import psutil
from PIL import Image, ImageChops, ImageFilter, ImageOps, PngImagePlugin
import torch
import torch.nn.functional as F

from safetensors.torch import load_file

from flux_vae import AutoEncoder, AutoEncoderParams
from provision import MODELS

STEPS = {
    1: (.005, .015, .025, .035, .05, .07, .086, .1, .118),
    2: (.07, .086, .118, .134, .15, .18, .21, .27, .30),
    4: (.17, .1885, .207, .2255, .244, .278, .312, .346, .38),
}
BF16 = torch.bfloat16
MODEL = MODELS / "diffusion_models/kandinsky-imagesr-2.0-bf16.safetensors"


class Checkpoint:
    """Read each tensor into a bounded buffer to avoid multi-GB mappings on Windows."""
    def __init__(self, stream):
        self.stream = stream
        length = int.from_bytes(stream.read(8), "little")
        if length > 2**20:
            raise ValueError("Invalid ImageSR checkpoint")
        self.header = json.loads(stream.read(length))
        self.config = json.loads(self.header.pop("__metadata__")["kandinsky_imagesr2_config"])
        self.start = stream.tell()

    def get_tensor(self, key):
        entry = self.header[key]
        start, end = entry["data_offsets"]
        dtype = {"BF16": BF16, "F32": torch.float32}[entry["dtype"]]
        self.stream.seek(self.start + start)
        if not 0 < end - start <= 128 * 1024**2:
            raise ValueError("Invalid ImageSR weight size")
        buffer = bytearray(end - start)
        if self.stream.readinto(buffer) != len(buffer):
            raise ValueError("Incomplete ImageSR checkpoint")
        return torch.frombuffer(buffer, dtype=dtype).view(entry["shape"])


def rotary_grid():
    y, x = torch.meshgrid(torch.arange(64), torch.arange(64), indexing="ij")
    frequencies = 10000 ** (-torch.arange(24).float() / 24)
    angles = torch.cat([torch.zeros(4096, 16), y.reshape(-1, 1) * frequencies,
                        x.reshape(-1, 1) * frequencies], dim=1)
    return torch.polar(torch.ones_like(angles), angles).view(1, 4096, 1, 64).cuda()


def rotate(value, scale, grid):
    normalized = F.rms_norm(value.float(), (128,), scale.float(), torch.finfo(torch.float32).eps)
    pairs = torch.view_as_complex(normalized.reshape(*value.shape[:-1], 64, 2))
    return torch.view_as_real(pairs * grid).flatten(-2).to(BF16).transpose(1, 2)


def modulate(value, shift, scale):
    normalized = F.layer_norm(value.float(), (2560,))
    return (normalized * (scale + 1) + shift).to(BF16)


def predict(latent, checkpoint, index, weights, check):
    # Keep one transformer block on the device at a time on smaller GPUs.
    def tensor(key):
        if key in weights:
            return weights[key].cuda()
        return checkpoint.get_tensor(key).cuda()

    def linear(value, key, bias=True):
        return F.linear(value, tensor(key + ".weight"), tensor(key + ".bias") if bias else None)

    patches = latent.permute(0, 2, 3, 1).reshape(1, 64, 2, 64, 2, 16)
    patches = patches.transpose(2, 3).reshape(1, 4096, 64)
    state = linear(patches.cuda().to(BF16), "visual_embeddings.in_layer")
    grid = rotary_grid()
    for block in range(50):
        check()
        prefix = f"visual_transformer_blocks.{block}."
        attention = prefix + "self_attention."
        feed = prefix + "feed_forward."
        shift, scale, gate, ff_shift, ff_scale, ff_gate = tensor(prefix + "modulation_table")[index]
        projections = linear(modulate(state, shift, scale), attention + "to_qkv")
        query, key, value = projections.view(1, 4096, 3, 20, 128).unbind(2)
        mixed = F.scaled_dot_product_attention(
            rotate(query, tensor(attention + "query_norm.weight"), grid),
            rotate(key, tensor(attention + "key_norm.weight"), grid), value.transpose(1, 2))
        context = linear(mixed.transpose(1, 2).reshape(1, 4096, 2560), attention + "out_layer")
        state = (state.float() + gate * context.float()).to(BF16)
        state = (state.float() + tensor(prefix + "xattn_bias_table")[index]).to(BF16)
        hidden = linear(modulate(state, ff_shift, ff_scale), feed + "in_layer", False)
        result = linear(F.gelu(hidden), feed + "out_layer", False)
        state = (state.float() + ff_gate * result.float()).to(BF16)
    shift, scale = tensor("out_layer.modulation_table")[index]
    out = linear(modulate(state, shift, scale), "out_layer.out_layer")
    return F.pixel_shuffle(out.transpose(1, 2).reshape(1, 64, 64, 64), 2).float().cpu()


def positions(size, tile, stride):
    return [*range(0, size - tile, stride), size - tile]


def blend_axis(start, end):
    weights = torch.hann_window(1024).clamp_min_(1e-6)
    if start == 0:
        weights[:512] = 1
    if start + 1024 == end:
        weights[512:] = 1
    return weights


def upscale(image, settings, check, masks):
    factor = int(settings["factor"])
    tile = 1024 // factor
    stride = int(tile * (1 - settings["overlap"]))
    width, height = image.size
    pixels = np.asarray(image)
    if settings["chroma_denoise"]:
        import cv2
        yuv = cv2.cvtColor(pixels, cv2.COLOR_RGB2YCrCb)
        yuv[:, :, 1:] = cv2.medianBlur(yuv[:, :, 1:], 3)
        pixels = cv2.cvtColor(yuv, cv2.COLOR_YCrCb2RGB)
    padded = np.pad(pixels, ((0, max(0, tile-height)), (0, max(0, tile-width)), (0, 0)), mode="edge")
    rows, cols = padded.shape[:2]
    params = AutoEncoderParams(256, 3, 128, 3, [1, 2, 4, 4], 2, 16, 1.0, 0.0)
    with torch.device("meta"):
        vae = AutoEncoder(params)
    vae.load_state_dict(load_file(MODELS / "vae/ae.safetensors"), assign=True)
    vae.eval().to(device="cuda", dtype=BF16)
    latents = {}
    for y in positions(rows, tile, stride):
        for x in positions(cols, tile, stride):
            check()
            crop = torch.from_numpy(padded[y:y+tile, x:x+tile]).permute(2, 0, 1)[None].float() / 255
            if factor > 1:
                crop = F.interpolate(crop, size=1024, mode="bicubic", align_corners=False).clamp(0, 1)
            latents[y, x] = vae.encode((crop * 2 - 1).to("cuda", BF16)).float().cpu() * .3611
    torch.cuda.empty_cache()
    creativity = settings["creativity"]
    mask = settings.get("mask")
    if mask:
        mask = Image.open(masks / mask).convert("L")
        mask = mask.resize((width * factor, height * factor), Image.Resampling.BILINEAR)
        mask = mask.filter(ImageFilter.GaussianBlur(settings["feather_px"]))
    with MODEL.open('rb') as stream:
        checkpoint = Checkpoint(stream)
        config = checkpoint.config
        weights = {}
        if len(latents) > 1 and psutil.virtual_memory().available > 12 * 1024**3:
            for key in checkpoint.header:
                check()
                weights[key] = checkpoint.get_tensor(key)
        for cell, latent in latents.items():
            variants = [creativity]
            if mask and settings["creativity_protect"] != creativity:
                variants.append(settings["creativity_protect"])
            corrected = []
            for level in variants:
                timestep = STEPS[factor][level]
                index = config["baked_timesteps"].index(timestep)
                corrected.append((latent - timestep * predict(latent, checkpoint, index, weights, check)) / .3611)
            latents[cell] = corrected
        weights.clear()
    torch.cuda.empty_cache()
    result = torch.zeros(rows * factor, cols * factor, 3)
    total = torch.zeros_like(result[..., :1])
    for (row, col), variants in latents.items():
        check()
        y, x = row * factor, col * factor
        def decode(z):
            rgb = vae.decode(z.to("cuda", BF16))[0].permute(1, 2, 0)
            return (rgb.float().cpu() * .5 + .5).clamp(0, 1)
        rgb = decode(variants[0])
        if len(variants) == 2:
            region = mask.crop((x, y, x+1024, y+1024))
            alpha = torch.from_numpy(np.array(region)).float().unsqueeze(-1) / 255
            rgb.lerp_(decode(variants[1]), alpha)
        window = blend_axis(y, rows * factor)[:, None] * blend_axis(x, cols * factor)
        result[y:y+1024, x:x+1024] += rgb * window[..., None]
        total[y:y+1024, x:x+1024] += window[..., None]
    result.div_(total)
    return Image.fromarray(result[:height*factor, :width*factor].mul_(255).round_().byte().numpy())


def remove_background(image):
    from birefnet import BiRefNet
    model = BiRefNet(operations=torch.nn)
    state = load_file(MODELS / "background_removal/birefnet.safetensors")
    model.load_state_dict(state, strict=True)
    model.eval().cuda()
    pixels = np.array(image.resize((1024, 1024), Image.Resampling.BILINEAR))
    normalized = (torch.from_numpy(pixels).float() / 255 - torch.tensor([.485,.456,.406])) / torch.tensor([.229,.224,.225])
    mask = model(normalized.permute(2, 0, 1)[None].cuda()).sigmoid()[0, 0]
    image.putalpha(Image.fromarray((mask * 255).byte().cpu().numpy()).resize(image.size, Image.Resampling.BILINEAR))
    return image


@torch.inference_mode()
def render(source, destination, job, check):
    check()
    # Uploads are size checked on arrival. Saved PNG results can exceed Pillow's safety limit.
    with (PngImagePlugin.PngImageFile(source) if source.suffix == ".png" else Image.open(source)) as opened:
        original = ImageOps.exif_transpose(opened)
    rgb = original.convert("RGB")
    if job["kind"] == "cutout":
        image = remove_background(rgb)
        filename = f'{source.stem.rstrip("_")}_cutout_{time.time_ns()}_.png'
    else:
        image = upscale(rgb, job["settings"], check, source.parent)
        # The pixels stay in the source color space, so the result needs the same profile.
        if "icc_profile" in original.info:
            image.info["icc_profile"] = original.info["icc_profile"]
        filename = f"Upscale_{time.time_ns()}_.png"
    if "A" in original.getbands() or "transparency" in original.info:
        alpha = original.convert("RGBA").getchannel("A").resize(image.size, Image.Resampling.LANCZOS)
        if "A" in image.getbands():
            alpha = ImageChops.multiply(alpha, image.getchannel("A"))
        image.putalpha(alpha)
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("upscale_studio", json.dumps({**job, "source_image": source.name}))
    path = destination / filename
    temporary = path.with_suffix(".part")
    try:
        check()
        image.save(temporary, format="PNG", pnginfo=metadata, compress_level=2)
        check()
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return path



