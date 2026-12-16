"""Small offline CPU fixtures plus an opt-in real checkpoint integration test."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

try:
    import torch
    from safetensors.torch import save_file
except ModuleNotFoundError:
    torch = None
else:
    from mac import kandinsky_dit as dit


@unittest.skipIf(torch is None, "Install the Mac inference dependencies to run DiT tests.")
class DiTTests(unittest.TestCase):
    def test_creativity(self):
        for factor, steps in {
            1: (.005, .015, .025, .035, .05, .07, .086, .1, .118),
            2: (.07, .086, .118, .134, .15, .18, .21, .27, .3),
            4: (.17, .1885, .207, .2255, .244, .278, .312, .346, .38),
        }.items():
            self.assertEqual(tuple(dit._conditioning(factor, i)[1] for i in range(9)), steps)
        for args in ((1, -1), (2, 9), (3, 0), (True, 4), (4, 1.5)):
            with self.assertRaises(ValueError):
                dit._conditioning(*args)

    def test_real_pairs_match_complex_rope(self):
        x = torch.randn(1, 6, 2, 128)
        weight = torch.linspace(0.8, 1.1, 128)
        result = dit._rotate(x, weight, dit._rotation(2, 3, "cpu"))
        reference = x * torch.rsqrt(x.square().mean(-1, keepdim=True) + torch.finfo(x.dtype).eps) * weight
        pairs = torch.view_as_complex(reference.reshape(1, 2, 3, 2, 64, 2))
        frequency = 10000 ** (-torch.arange(24, dtype=torch.float32) / 24)
        for axis, offset, length in ((1, 16, 2), (2, 40, 3)):
            for position in range(length):
                pairs.select(axis, position)[..., offset:offset + 24] *= torch.exp(1j * position * frequency)
        torch.testing.assert_close(result, torch.view_as_real(pairs).reshape_as(result))

    def test_chunked_attention_is_global(self):
        q, k, v = torch.randn(3, 2, 13, 2, 128).unbind()
        output = dit._attention(q, k, v, chunk=4)
        scores = torch.einsum("bnhd,bmhd->bhnm", q, k) / 128 ** .5
        full = torch.einsum("bhnm,bmhd->bnhd", scores.softmax(-1), v).flatten(2)
        torch.testing.assert_close(output, full)

    def test_one_step_and_layout(self):
        # A tiny checkpoint with one block and predictable per-pixel velocity.
        with tempfile.TemporaryDirectory() as folder, patch.multiple(dit, _WIDTH=128, _BLOCKS=1):
            path = Path(folder) / "fixture.safetensors"
            state = {k: torch.zeros(shape, dtype=torch.float32 if k.endswith("_table") else torch.bfloat16)
                     for k, shape in dit._shapes()}
            state["visual_embeddings.in_layer.weight"][:64] = torch.eye(64)
            state["out_layer.out_layer.weight"][:, :64] = torch.eye(64)
            state["out_layer.out_layer.bias"] = torch.arange(64, dtype=torch.bfloat16)
            save_file(state, str(path))
            model = dit.DiT(path, torch.device("cpu"), torch.float32)
            latent = torch.randn(2, 16, 4, 6)
            restored = model(latent, 4, 4)
            # Independently unpack the encoder's four positions and the
            # decoder's four subpixels per channel.
            packed = torch.cat([latent[:, :, y::2, x::2] for y in range(2) for x in range(2)], dim=1)
            channels = torch.cat((packed * .3611, torch.zeros_like(packed)), dim=1)
            normalized = torch.nn.functional.layer_norm(channels.movedim(1, -1), (128,)).movedim(-1, 1)
            velocity = torch.nn.functional.pixel_shuffle(normalized[:, :64] + torch.arange(64)[:, None, None], 2)
            torch.testing.assert_close(restored, latent - velocity * .244 / .3611)
            with self.assertRaises(ValueError):
                model(latent[..., :3], 1, 4)
            del state["out_layer.modulation_table"]
            invalid = Path(folder) / "incomplete.safetensors"
            save_file(state, str(invalid))
            with self.assertRaises(ValueError):
                dit.DiT(invalid, torch.device("cpu"), torch.float32)
            del model

    @unittest.skipUnless(os.environ.get("XYNC_DIT_WEIGHTS"), "Set XYNC_DIT_WEIGHTS to test the full 8 GB model.")
    def test_checkpoint(self):
        device = torch.device("mps" if torch.backends.mps.is_available() else
                              "cuda" if torch.cuda.is_available() else "cpu")
        dtype = torch.float32 if device.type == "cpu" else torch.float16
        model = dit.DiT(Path(os.environ["XYNC_DIT_WEIGHTS"]), device, dtype)
        size = 8 if device.type == "cpu" else 128
        raw = torch.randn(1, 16, size, size) * 3
        for factor, creativity in ((1, 0), (2, 4), (4, 8)):
            restored = model(raw, factor, creativity).cpu()
            self.assertEqual(restored.shape, raw.shape)
            self.assertTrue(torch.isfinite(restored).all())
            self.assertFalse(torch.equal(raw, restored))


if __name__ == "__main__":
    unittest.main()
