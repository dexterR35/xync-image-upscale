"""ComfyUI image-to-image node for the Upscale DeMoE stage."""

import importlib.util
from pathlib import Path

import torch
import torch.nn.functional as F
from comfy import model_management


spec = importlib.util.spec_from_file_location("xync_deblur_inference", Path(__file__).resolve().parents[2] / "deblur.py")
deblur = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deblur)


class XyncDeMoEDeblur:
    CATEGORY = "Xync/Image"
    RETURN_TYPES = ("IMAGE",)
    FUNCTION = "apply"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "image": ("IMAGE",),
            "blur_type": (["auto", *deblur.MODES],),
        }}

    def apply(self, image, blur_type):
        if not deblur.available():
            raise RuntimeError("Run Install.bat -IncludeDeMoE to enable Deblur.")
        device = model_management.get_torch_device()
        if device.type == "cuda":
            model_management.free_memory(2 * 1024 ** 3, device)
        output = torch.empty_like(image, device="cpu")
        for sample, restored in zip(image, output):
            height, width, channels = sample.shape
            pixels = sample[..., :3]

            def read_tile(box):
                left, top, right, bottom = box
                return pixels[top:bottom, left:right]

            def write_tile(box, tile):
                left, top, right, bottom = box
                restored[top:bottom, left:right, :3].copy_(tile)

            def overview():
                scale = min(1, 512 / max(height, width))
                if scale == 1:
                    return pixels
                size = max(1, round(height * scale)), max(1, round(width * scale))
                reduced = F.interpolate(pixels.permute(2, 0, 1).unsqueeze(0), size=size, mode="area")
                return reduced[0].permute(1, 2, 0)

            deblur.restore_tiles(width, height, blur_type, read_tile, write_tile, overview,
                                 device, model_management.throw_exception_if_processing_interrupted)
            if channels > 3:
                restored[..., 3:].copy_(sample[..., 3:])
        return (output,)


class XyncChromaDenoise:
    CATEGORY = "Xync/Image"
    RETURN_TYPES = ("IMAGE",)
    FUNCTION = "apply"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"image": ("IMAGE",)}}

    def apply(self, image):
        device = model_management.get_torch_device()
        output = image.clone()
        # A one-row halo keeps the 3x3 filter continuous across strips.
        for sample, result in zip(image, output):
            height, width = sample.shape[:2]
            rows = max(1, min(256, 500000 // width))
            for top in range(0, height, rows):
                model_management.throw_exception_if_processing_interrupted()
                bottom = min(height, top + rows)
                start = max(0, top - 1)
                rgb = sample[start:min(height, bottom + 1), :, :3].to(device)
                r, g, b = rgb.unbind(-1)
                y = 0.299 * r + 0.587 * g + 0.114 * b
                chroma = torch.stack((r - y, b - y)).unsqueeze(0)
                padded = F.pad(chroma, (1, 1, 1, 1), mode="replicate")
                windows = padded.unfold(2, 3, 1).unfold(3, 3, 1)
                median = windows.flatten(-2).median(dim=-1).values
                # Limit color shifts at saturated edges and keep luminance intact.
                dr, db = (0.5 * (median - chroma).clamp(-0.06, 0.06))[0]
                clean = torch.stack((r + dr, g - (0.299 * dr + 0.114 * db) / 0.587, b + db), dim=-1)
                result[top:bottom, :, :3].copy_(clean[top-start:bottom-start].clamp(0, 1))
        return (output,)


NODE_CLASS_MAPPINGS = {"XyncDeMoEDeblur": XyncDeMoEDeblur, "XyncChromaDenoise": XyncChromaDenoise}
NODE_DISPLAY_NAME_MAPPINGS = {"XyncDeMoEDeblur": "Xync DeMoE Deblur", "XyncChromaDenoise": "Xync Light Color Denoise"}
