"""Inference-only FLUX.1 autoencoder for the Kandinsky ImageSR tiles."""
from collections import OrderedDict
from pathlib import Path

import torch
from safetensors.torch import load_file
from torch import nn
from torch.nn import functional as F


def _attention(q, k, v, score_limit=8 * 1024 * 1024):
    """Single-head attention over the whole tile, with at most 32 MiB per score block."""
    batch, channels, height, width = q.shape
    rows = max(1, score_limit // (batch * height * width))
    queries = q.flatten(2).transpose(1, 2).float() * (channels ** -0.5)
    keys = k.flatten(2).float()
    values = v.flatten(2).transpose(1, 2).float().contiguous()
    # Explicit FP32 batches work on Intel MPS without a fused attention kernel.
    parts = []
    for query in queries.split(rows, dim=1):
        scores = torch.bmm(query.contiguous(), keys)
        parts.append(torch.bmm(scores.softmax(dim=-1), values))
        del scores
    return torch.cat(parts, dim=1).transpose(1, 2).reshape(q.shape).contiguous().to(q.dtype)


def _norm(width):
    return nn.GroupNorm(32, width, eps=1e-6)


def _conv(inputs, outputs):
    return nn.Conv2d(inputs, outputs, 3, padding=1)


class _Residual(nn.Module):
    def __init__(self, inputs, outputs):
        super().__init__()
        self.norm1 = _norm(inputs)
        self.conv1 = _conv(inputs, outputs)
        self.norm2 = _norm(outputs)
        self.conv2 = _conv(outputs, outputs)
        self.nin_shortcut = nn.Identity() if inputs == outputs else nn.Conv2d(inputs, outputs, 1)

    def forward(self, x):
        y = self.conv1(F.silu(self.norm1(x), inplace=True))
        y = self.conv2(F.silu(self.norm2(y), inplace=True))
        return y.add_(self.nin_shortcut(x))


class _Attention(nn.Module):
    def __init__(self):
        super().__init__()
        self.norm = _norm(512)
        self.q = nn.Conv2d(512, 512, 1)
        self.k = nn.Conv2d(512, 512, 1)
        self.v = nn.Conv2d(512, 512, 1)
        self.proj_out = nn.Conv2d(512, 512, 1)

    def forward(self, x):
        y = self.norm(x)
        return self.proj_out(_attention(self.q(y), self.k(y), self.v(y))).add_(x)


def _middle():
    return nn.Sequential(OrderedDict(
        block_1=_Residual(512, 512), attn_1=_Attention(), block_2=_Residual(512, 512)))


def _down(inputs, width, resize=True):
    level = nn.Sequential()
    level.add_module("block", nn.Sequential(_Residual(inputs, width), _Residual(width, width)))
    if resize:
        # Alignment is asymmetric. Symmetric padding shifts the latent grid.
        level.add_module("downsample", nn.Sequential(OrderedDict(
            pad=nn.ZeroPad2d((0, 1, 0, 1)), conv=nn.Conv2d(width, width, 3, stride=2))))
    return level


def _up(inputs, width, resize=True):
    level = nn.Sequential()
    level.add_module("block", nn.Sequential(
        _Residual(inputs, width), _Residual(width, width), _Residual(width, width)))
    if resize:
        level.add_module("upsample", nn.Sequential(OrderedDict(
            scale=nn.Upsample(scale_factor=2, mode="nearest"), conv=_conv(width, width))))
    return level


class VAE(nn.Module):
    """Map RGB [0,1] to raw posterior means and back. The caller handles DiT scaling."""

    def __init__(self, path: Path, device: torch.device, dtype: torch.dtype):
        super().__init__()
        # Assign the checkpoint directly to avoid allocating a second copy of the model.
        with torch.device("meta"):
            self.encoder = nn.Sequential(OrderedDict(
                conv_in=_conv(3, 128),
                down=nn.Sequential(_down(128, 128), _down(128, 256),
                                   _down(256, 512), _down(512, 512, resize=False)),
                mid=_middle(), norm_out=_norm(512), activation=nn.SiLU(inplace=True),
                conv_out=_conv(512, 32)))
            # The checkpoint numbers levels by resolution, so decode from 3 to 0.
            self.decoder = nn.Sequential(OrderedDict(
                conv_in=_conv(16, 512), mid=_middle(),
                up=nn.Sequential(OrderedDict([
                    ("3", _up(512, 512)), ("2", _up(512, 512)),
                    ("1", _up(512, 256)), ("0", _up(256, 128, resize=False))])),
                norm_out=_norm(128), activation=nn.SiLU(inplace=True), conv_out=_conv(128, 3)))
        self.load_state_dict(load_file(str(path)), strict=True, assign=True)
        self.requires_grad_(False).eval()
        # Float32 avoids FP16 activation overflow and unsupported BF16 on Intel Macs.
        if torch.device(device).type in ("cpu", "mps"):
            dtype = torch.float32
        self.to(device=device, dtype=dtype)

    @torch.inference_mode()
    def encode(self, rgb: torch.Tensor) -> torch.Tensor:
        if rgb.ndim != 4 or rgb.shape[1] != 3 or any(n < 8 or n % 8 for n in rgb.shape[2:]):
            raise ValueError("Expected NCHW RGB tiles with dimensions divisible by 8.")
        x = (rgb.float() * 2 - 1).to(self.encoder.conv_in.weight)
        # The second half of the channels contains log variance. Do not sample.
        return self.encoder(x)[:, :16].float().contiguous()

    @torch.inference_mode()
    def decode(self, raw: torch.Tensor) -> torch.Tensor:
        if raw.ndim != 4 or raw.shape[1] != 16 or min(raw.shape[2:]) < 1:
            raise ValueError("Expected 16-channel NCHW latents.")
        x = self.decoder(raw.to(self.decoder.conv_in.weight))
        if not torch.isfinite(x).all().item():
            raise FloatingPointError("The VAE produced non-finite RGB values.")
        return x.float().clamp_(-1, 1).add_(1).mul_(0.5)
