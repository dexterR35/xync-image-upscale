"""Local inference adapter for CIDAUT's DeMoE."""

from functools import lru_cache
import importlib
from pathlib import Path
import sys

from PIL import Image, ImageOps


MODES = ("defocus", "global_motion", "local_motion", "synth_global_motion", "low_light")
FILES = ("DeMoE.pt", "DeMoE.py", "arch_model.py", "arch_util.py", "moeblocks.py")
DIRECTORY = Path(__file__).resolve().parent / ".runtime" / "models" / "demoe"
TILE = 640
CONTEXT = 64


def available():
    return all((DIRECTORY / name).is_file() for name in FILES)


@lru_cache(maxsize=1)
def load_model():
    import torch

    # Import the inference classes directly so the upstream training dependencies stay optional.
    sys.path.insert(0, str(DIRECTORY.parent))
    try:
        architecture = importlib.import_module("demoe.DeMoE")
    finally:
        sys.path.remove(str(DIRECTORY.parent))
    model = architecture.DeMoE(width=32, middle_blk_num=2, enc_blk_nums=[2] * 4,
                              dec_blk_nums=[2] * 4, num_exp=5, k_used=1)
    checkpoint = torch.load(DIRECTORY / "DeMoE.pt", map_location="cpu", weights_only=True)
    model.load_state_dict({key.removeprefix("module."): value for key, value in checkpoint["params"].items()})
    return model.eval()


def restore_tiles(width, height, mode, read_tile, write_tile, overview, device, interrupt=None):
    """Run DeMoE on float RGB tiles in HWC layout."""
    import torch

    model = load_model()
    if device.type == "cpu":
        torch.set_num_threads(min(torch.get_num_threads(), 4))
    with torch.inference_mode():
        try:
            model.to(device)

            def infer(tile, task):
                if interrupt:
                    interrupt()
                return model(tile.permute(2, 0, 1).unsqueeze(0).to(device, dtype=torch.float32), task)

            if mode == "auto":
                mode = MODES[infer(overview(), mode)["pred_labels"].argmax(dim=1).item()]
            for y in range(0, height, TILE):
                for x in range(0, width, TILE):
                    right, bottom = min(x + TILE, width), min(y + TILE, height)
                    left_edge, top_edge = max(0, x - CONTEXT), max(0, y - CONTEXT)
                    box = left_edge, top_edge, min(width, right + CONTEXT), min(height, bottom + CONTEXT)
                    restored = infer(read_tile(box), mode)["output"]
                    inner = restored[0, :, y - top_edge:bottom - top_edge, x - left_edge:right - left_edge]
                    write_tile((x, y, right, bottom), inner.clamp(0, 1).permute(1, 2, 0))
        finally:
            model.cpu()
    return mode


def restore(image, mode):
    import numpy as np
    import torch

    image = ImageOps.exif_transpose(image)
    alpha = image.convert("RGBA").getchannel("A") if "A" in image.getbands() or "transparency" in image.info else None
    rgb = image.convert("RGB")

    def as_tensor(region):
        return torch.from_numpy(np.array(region)).float().div_(255)

    output = Image.new("RGB", rgb.size)

    def overview():
        sample = rgb.copy()
        sample.thumbnail((512, 512), Image.Resampling.LANCZOS)
        return as_tensor(sample)

    def write_tile(box, tile):
        pixels = tile.mul(255).round().to(torch.uint8).cpu().numpy()
        output.paste(Image.fromarray(pixels), box[:2])

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    mode = restore_tiles(*rgb.size, mode, lambda box: as_tensor(rgb.crop(box)), write_tile, overview, device)
    if alpha:
        output.putalpha(alpha)
    if image.info.get("icc_profile"):
        output.info["icc_profile"] = image.info["icc_profile"]
    return output, mode
