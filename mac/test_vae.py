"""FLUX autoencoder tests. Set XYNC_VAE_WEIGHTS to run the real-weight check."""
from importlib.util import find_spec
import os
from pathlib import Path
import unittest


AVAILABLE = find_spec("torch") is not None and find_spec("safetensors") is not None
if AVAILABLE:
    import torch
    from mac.kandinsky_vae import VAE, _attention, _down, _up


@unittest.skipUnless(AVAILABLE, "Requires torch and safetensors")
class VAETests(unittest.TestCase):
    def test_attention_chunks_keep_every_key_and_separate_batches(self):
        rng = torch.Generator().manual_seed(7)
        q, k, v = torch.randn((3, 2, 32, 3, 5), generator=rng).unbind()
        # Four query positions per chunk and a short final chunk.
        actual = _attention(q, k, v, score_limit=2 * 15 * 4)
        flat = [x.flatten(2).transpose(1, 2) for x in (q, k, v)]
        expected = torch.nn.functional.scaled_dot_product_attention(*flat)
        torch.testing.assert_close(actual, expected.transpose(1, 2).reshape_as(q))

    def test_resolution_and_channel_transitions(self):
        with torch.inference_mode():
            x = torch.randn(1, 32, 8, 16)
            smaller = _down(32, 64)(x)
            self.assertEqual(smaller.shape, (1, 64, 4, 8))
            self.assertEqual(_up(64, 32)(smaller).shape, x.shape)

    @unittest.skipUnless(os.environ.get("XYNC_VAE_WEIGHTS"), "Set XYNC_VAE_WEIGHTS to ae.safetensors")
    def test_flux_checkpoint_matches_reference(self):
        path = Path(os.environ["XYNC_VAE_WEIGHTS"])
        model = VAE(path, torch.device("cpu"), torch.float32)
        rgb = torch.arange(3 * 32 * 48).remainder(251).float().reshape(1, 3, 32, 48) / 250
        raw = model.encode(rgb)
        result = model.decode(raw)
        self.assertEqual(raw.shape, (1, 16, 4, 6))
        self.assertEqual(result.shape, rgb.shape)
        self.assertTrue((result >= 0).all() and (result <= 1).all())
        # Reference samples from the ComfyUI FLUX.1 encoder mean and decoder,
        # using the ae.safetensors checkpoint pinned in models.json on CPU.
        latent = torch.tensor([
            -.400553, .584934, -1.144433, -.698726, .369721, -1.218064, -1.710350,
            .368501, -.511892, .865111, -.928916, -.037659, 1.782887, 3.369683,
            2.866148, -.712216, -1.854126])
        pixels = torch.tensor([
            .273882, .377653, .878020, .983481, .781214, .722829, .374589,
            .209522, .041908, .135678, .445680, .726290, .864026, .871303,
            .771731, .621440, .313110, .255258, .135446, .287260, .490255])
        torch.testing.assert_close(raw.flatten()[::23], latent, rtol=0, atol=5e-4)
        torch.testing.assert_close(result.flatten()[::227], pixels, rtol=0, atol=5e-4)
        with self.assertRaises(ValueError):
            model.encode(rgb[:, :, :-1])
        with self.assertRaises(ValueError):
            model.decode(raw[:, :4])


if __name__ == "__main__":
    unittest.main()
