"""Exercise multi-tile coverage and masked settings independently of hardware."""
from io import BytesIO
from importlib.util import find_spec
import unittest
from unittest.mock import patch

from PIL import Image

AVAILABLE = find_spec("torch") and find_spec("safetensors")
if AVAILABLE:
    import torch
    from mac import kandinsky as k


@unittest.skipUnless(AVAILABLE, "Requires torch and safetensors")
class TileTests(unittest.TestCase):
    def run_tiles(self, rgb, **kwargs):
        progress, levels = [], []

        class Codec:
            encode = decode = staticmethod(lambda tile: tile.clone())

        def transform(raw, factor, level):
            self.assertEqual(factor, 1)
            levels.append(level)
            return raw * (level / 8)

        with patch.multiple(k, TILE=32, VAE=lambda *_: Codec(), DiT=lambda *_: transform):
            result = k.upscale(rgb, None, None, torch.device("cpu"), 1, 8, progress.append, **kwargs)
        self.assertEqual(progress, sorted(progress))
        self.assertGreaterEqual(progress[-1], 97)
        return result, levels

    def test_irregular_last_tiles_and_alpha(self):
        image = Image.new("RGBA", (71, 41), (195, 175, 111, 63))
        result, levels = self.run_tiles(image)
        self.assertEqual(len(levels), 6)
        self.assertEqual(result.tobytes(), image.tobytes())

    def test_half_mask_protects_across_multiple_tiles(self):
        image = Image.new("RGB", (77, 41), "white")
        mask = Image.new("L", image.size)
        mask.paste(255, (0, 0, 38, 41))
        path = BytesIO()
        mask.save(path, format="PNG")
        path.seek(0)
        result, levels = self.run_tiles(image, mask=path, creativity_protect=0, feather_px=4)
        self.assertEqual(set(levels), {0, 8})
        self.assertGreater(len(levels), 6)
        self.assertLess(len(levels), 12)
        for y in range(image.height):
            values = [result.getpixel((x, y))[0] for x in range(image.width)]
            self.assertEqual(values[0], 0)
            self.assertEqual(values[-1], 255)
            self.assertEqual(values, sorted(values))
            self.assertTrue(0 < values[38] < 255)

    def test_feather_roundoff_does_not_double_inference_for_fully_protected_tiles(self):
        image = Image.new("RGB", (71, 41), "white")
        # A separable FP32 Gaussian blur can leave a uniform white mask just below 1.
        mask = torch.full((41, 71), 1 - 8 * torch.finfo(torch.float32).eps)
        with patch.object(k, "protect_mask", return_value=mask):
            result, levels = self.run_tiles(image, mask="mask.png", creativity_protect=0)
        self.assertEqual(levels, [0] * 6)
        self.assertIsNone(result.getbbox())

    def test_failure_does_not_substitute_pixels(self):
        with patch.object(k, "VAE", side_effect=RuntimeError("MPS unavailable")):
            with self.assertRaisesRegex(RuntimeError, "MPS unavailable"):
                k.upscale(Image.new("RGB", (30, 50)), None, None, torch.device("cpu"), 4, 4, lambda _: None)
