"""One-step inference for the dense BF16 Kandinsky ImageSR 2.0 checkpoint.

Architecture and weights © Kandinsky Lab (Kandinsky-ImageSR-2.0, MIT).
Targets the native-v2 folded checkpoint distributed by NidAll. Timestep
choices and patch ordering follow ComfyUI-Kandinsky-ImageSR2. This module
has no dependency on ComfyUI, Diffusers or custom GPU kernels.
"""
from __future__ import annotations

import math
from pathlib import Path

import torch
import torch.nn.functional as F
from safetensors import safe_open


_SCALE = 0.3611
_TIMES = (
    .005, .01, .015, .02, .025, .035, .05, .07, .086, .1, .118, .134, .15,
    .17, .18, .1885, .207, .21, .2255, .244, .27, .278, .3, .312, .346, .38,
)
# Each entry indexes the baked conditioning tables, from faithful to creative.
_ROWS = {
    1: (0, 2, 4, 5, 6, 7, 8, 9, 10),
    2: (7, 8, 10, 11, 12, 14, 17, 20, 22),
    4: (13, 15, 16, 18, 19, 21, 23, 24, 25),
}
_BLOCKS, _WIDTH, _HEAD = 50, 2560, 128


def _conditioning(factor, creativity):
    if type(factor) is not int or factor not in _ROWS or type(creativity) is not int or not 0 <= creativity <= 8:
        raise ValueError("Choose 1×, 2× or 4× and a creativity level from 0 to 8.")
    row = _ROWS[factor][creativity]
    return row, _TIMES[row]


def _shapes():
    d, t = _WIDTH, len(_TIMES)
    yield "visual_embeddings.in_layer.weight", (d, 64)
    yield "visual_embeddings.in_layer.bias", (d,)
    yield "out_layer.modulation_table", (t, 2, d)
    yield "out_layer.out_layer.weight", (64, d)
    yield "out_layer.out_layer.bias", (64,)
    for i in range(_BLOCKS):
        prefix = f"visual_transformer_blocks.{i}."
        yield prefix + "modulation_table", (t, 6, d)
        yield prefix + "xattn_bias_table", (t, d)
        yield prefix + "feed_forward.in_layer.weight", (4 * d, d)
        yield prefix + "feed_forward.out_layer.weight", (d, 4 * d)
        attn = prefix + "self_attention."
        yield attn + "to_qkv.weight", (3 * d, d)
        yield attn + "to_qkv.bias", (3 * d,)
        yield attn + "query_norm.weight", (_HEAD,)
        yield attn + "key_norm.weight", (_HEAD,)
        yield attn + "out_layer.weight", (d, d)
        yield attn + "out_layer.bias", (d,)


def _load(path, device, dtype):
    weights = {}
    with safe_open(str(path), framework="pt", device="cpu") as source:
        expected = dict(_shapes())
        if set(source.keys()) != expected.keys():
            raise ValueError("Expected the dense Kandinsky ImageSR 2.0 BF16 model.")
        # Intel MPS cannot receive BF16, even as a temporary. Convert a single
        # tensor at a time on the host. Keep the conditioning tables in FP32.
        for name in source.keys():
            tensor = source.get_tensor(name)
            storage = torch.float32 if name.endswith("_table") else torch.bfloat16
            if tuple(tensor.shape) != expected[name] or tensor.dtype != storage:
                raise ValueError(f"Incompatible Kandinsky tensor: {name}")
            kind = torch.float32 if name.endswith(("_table", "_norm.weight")) else dtype
            weights[name] = tensor.to(kind).to(device)
    return weights


def _rotation(height, width, device):
    # Image-only RoPE. The time coordinate is zero for this single frame.
    frequency = torch.exp(-math.log(10000) * torch.arange(24, dtype=torch.float32) / 24)
    rows = torch.arange(height).repeat_interleave(width)
    cols = torch.arange(width).repeat(height)
    angles = torch.cat((torch.zeros(height * width, 16), rows[:, None] * frequency,
                        cols[:, None] * frequency), dim=1)[:, None, :]
    return angles.cos().to(device), angles.sin().to(device)


def _rotate(x, weight, rotation):
    # Per-head RMS normalization and interleaved pairs, without complex MPS ops.
    z = x.float()
    z = z * torch.rsqrt(z.square().mean(dim=-1, keepdim=True) + torch.finfo(torch.float32).eps) * weight
    first, second = z.to(x.dtype).float().reshape(*x.shape[:-1], -1, 2).unbind(-1)
    cos, sin = rotation
    pairs = torch.stack((first * cos - second * sin, second * cos + first * sin), dim=-1)
    return pairs.reshape_as(x).to(x.dtype)


def _attention(q, k, v, chunk=256):
    # Split only the queries. Every patch still attends to all 4096 keys.
    q, k, v = (t.transpose(1, 2).contiguous() for t in (q, k, v))
    if q.is_cuda:
        parts = [F.scaled_dot_product_attention(part, k, v) for part in q.split(chunk, dim=2)]
        mixed = torch.cat(parts, dim=2)
    else:
        # Intel MPS on PyTorch 2.2 has no fused attention kernel. Use basic
        # operations with FP32 logits and at most 80 MiB per score tensor.
        n = q.shape[0] * q.shape[1]
        rows = min(chunk, max(1, (20 * 1024**2) // (n * k.shape[2])))
        keys = k.flatten(0, 1).float().transpose(1, 2)
        values = v.flatten(0, 1).float()
        parts = []
        for part in q.flatten(0, 1).split(rows, dim=1):
            scores = torch.bmm(part.float() * (q.shape[-1] ** -0.5), keys)
            parts.append(torch.bmm(scores.softmax(-1), values).to(v.dtype))
            del scores
        mixed = torch.cat(parts, dim=1).reshape_as(q)
    return mixed.transpose(1, 2).flatten(2)


def _adapt(x, shift, scale, dtype):
    normalized = F.layer_norm(x.float(), (x.shape[-1],), eps=1e-5)
    return (normalized * (scale + 1) + shift).to(dtype)


class DiT:
    """Restore raw FLUX.1 VAE latents. Pass the encoder output with no shift
    or scaling. The returned FP32 tensor on `device` goes directly to decode.

    Inputs are B×16×H×W, normally 128×128 per 1024px target tile. Resize
    the source image before encoding. The factor only selects conditioning.
    """

    def __init__(self, path: Path, device: torch.device, dtype: torch.dtype):
        self.device = torch.device(device)
        self.dtype = dtype
        self.weights = _load(path, self.device, dtype)

    def _linear(self, name, x):
        return F.linear(x, self.weights[name + ".weight"], self.weights.get(name + ".bias"))

    def _block(self, x, index, row, rotation):
        name = f"visual_transformer_blocks.{index}."
        attn = name + "self_attention."
        ff = name + "feed_forward."
        shift, scale, gate, ff_shift, ff_scale, ff_gate = self.weights[name + "modulation_table"][row].unbind()
        qkv = self._linear(attn + "to_qkv", _adapt(x, shift, scale, self.dtype))
        q, k, v = qkv.reshape(*x.shape[:2], 3, -1, _HEAD).unbind(2)
        q = _rotate(q, self.weights[attn + "query_norm.weight"], rotation)
        k = _rotate(k, self.weights[attn + "key_norm.weight"], rotation)
        mixed = _attention(q, k, v)
        del qkv, q, k, v
        # The gates and bias can drive the residual beyond FP16 range.
        x = x + self._linear(attn + "out_layer", mixed).float() * gate
        x = x + self.weights[name + "xattn_bias_table"][row]
        hidden = self._linear(ff + "in_layer", _adapt(x, ff_shift, ff_scale, self.dtype))
        return x + self._linear(ff + "out_layer", F.gelu(hidden)).float() * ff_gate

    @torch.inference_mode()
    def __call__(self, latent: torch.Tensor, factor: int, creativity: int) -> torch.Tensor:
        row, step = _conditioning(factor, creativity)
        if latent.ndim != 4 or latent.shape[1] != 16 or any(n < 2 or n % 2 for n in latent.shape[2:]):
            raise ValueError("Expected B×16×H×W FLUX latents with even height and width.")
        b, c, h, w = latent.shape
        scaled = latent.to(device=self.device, dtype=torch.float32) * _SCALE
        rotation = _rotation(h // 2, w // 2, self.device)
        # Input packs pixels before channels. The output projection instead
        # packs channels before pixels, as in pixel shuffle.
        patches = scaled.reshape(b, c, h // 2, 2, w // 2, 2).permute(0, 2, 4, 3, 5, 1)
        x = self._linear("visual_embeddings.in_layer", patches.reshape(b, -1, 64).to(self.dtype)).float()
        for index in range(_BLOCKS):
            x = self._block(x, index, row, rotation)
        shift, scale = self.weights["out_layer.modulation_table"][row].unbind()
        velocity = self._linear("out_layer.out_layer", _adapt(x, shift, scale, self.dtype))
        velocity = velocity.reshape(b, h // 2, w // 2, c, 2, 2).permute(0, 3, 1, 4, 2, 5).reshape_as(scaled)
        restored = (scaled - step * velocity.float()) / _SCALE
        if not torch.isfinite(restored).all().item():
            raise FloatingPointError("The Kandinsky model produced non-finite values.")
        return restored
