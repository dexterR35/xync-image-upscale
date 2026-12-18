"""Color denoise node for image upscaling."""

import torch
import torch.nn.functional as F
from comfy import model_management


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


NODE_CLASS_MAPPINGS = {"XyncChromaDenoise": XyncChromaDenoise}
NODE_DISPLAY_NAME_MAPPINGS = {"XyncChromaDenoise": "Xync Light Color Denoise"}
