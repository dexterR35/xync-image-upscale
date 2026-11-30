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


NODE_CLASS_MAPPINGS = {"XyncDeMoEDeblur": XyncDeMoEDeblur}
NODE_DISPLAY_NAME_MAPPINGS = {"XyncDeMoEDeblur": "Xync DeMoE Deblur"}
