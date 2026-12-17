"""Exercise the Mac model store and worker protocol without downloading or running models."""
import asyncio
import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from mac.engine import KandinskyEngine
from mac.weights import CORE, Store, Weight


def spec(name, data):
    return Weight(name, len(data), hashlib.sha256(data).hexdigest(), "https://example.invalid/" + name)


def child(*lines, code=0):
    output = asyncio.StreamReader()
    for line in lines:
        output.feed_data((line + "\n").encode())
    output.feed_eof()
    return SimpleNamespace(stdout=output, returncode=code, wait=AsyncMock(return_value=code),
                           stdin=SimpleNamespace(write=Mock(), close=Mock(), drain=AsyncMock()))


class ModelTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.engine = KandinskyEngine(self.root)
        self.addAsyncCleanup(self.engine.close)
        self.files = {spec("dit.bin", b"transformer"): b"transformer", spec("vae.bin", b"codec"): b"codec"}
        self.dit, self.vae = self.files
        self.store = Store(self.root / "models", tuple(self.files))
        self.store.path.mkdir()
        self.engine.stores = (self.store, Store(self.store.path / "demoe", (spec("filter", b"filter"),)))
        self.spawn = self.enterContext(patch("asyncio.create_subprocess_exec", new_callable=AsyncMock))
        self.disk = self.enterContext(patch("mac.weights.shutil.disk_usage", return_value=SimpleNamespace(free=1 << 40)))

    def install(self):
        for weight, data in self.files.items():
            (self.store.path / weight.name).write_bytes(data)

    async def test_only_bf16_and_vae_are_required(self):
        self.assertEqual([w.name for w in CORE], ["kandinsky-imagesr-2.0-bf16.safetensors", "ae.safetensors"])
        self.assertEqual(self.engine.models()["missing"], 2)
        self.install()
        self.spawn.return_value = child("READY Metal")
        await self.engine.start()
        self.assertTrue(self.engine.ready)
        self.assertFalse(self.engine.deblur_available)
        self.assertEqual(self.engine.request_download()["missing"], 0)
        self.assertFalse(self.engine.downloading)
        self.spawn.assert_awaited_once()
        self.assertEqual(self.spawn.await_args.args[-1], "--probe")
        # A fresh app process must rediscover the same files without any network request.
        reopened = Store(self.store.path, self.store.specs)
        await reopened.scan()
        self.assertEqual(reopened.status()["state"], "done")
        self.spawn.assert_awaited_once()

    async def test_reject_same_size_tampering_and_missing_files(self):
        self.install()
        await self.store.scan()
        replacement = self.root / "bad"
        replacement.write_bytes(b"X" * self.dit.size)
        replacement.replace(self.store.path / self.dit.name)
        self.assertEqual(list(self.store.missing()), [self.dit])
        (self.store.path / self.vae.name).unlink()
        await self.store.scan()
        self.assertEqual(self.store.status()["missing"], 2)
        self.spawn.assert_not_awaited()

    async def test_unreadable_optional_weights_do_not_disable_kandinsky(self):
        self.install()
        self.spawn.return_value = child("READY Metal")
        optional = self.engine.stores[1]
        optional.path.mkdir()
        target = optional.path / "filter"
        target.write_bytes(b"filter")
        original_open = Path.open

        def guarded_open(path, *args, **kwargs):
            if path == target:
                raise PermissionError("Unreadable optional filter")
            return original_open(path, *args, **kwargs)

        with patch.object(Path, "open", guarded_open), self.assertLogs(level="WARNING"):
            await self.engine.start()
        self.assertTrue(self.engine.ready)
        self.assertFalse(self.engine.deblur_available)
        self.assertEqual(self.engine.models(deblur=True)["missing"], 1)
        self.assertNotEqual(self.engine.models(deblur=True)["state"], "downloading")

    async def test_resume_only_missing_weight_and_report_byte_progress(self):
        (self.store.path / self.vae.name).write_bytes(self.files[self.vae])
        part = self.store.path / (self.dit.name + ".part")
        part.write_bytes(self.files[self.dit][:4])
        await self.store.scan()
        self.assertEqual(self.store.status()["done"], self.vae.size + 4)
        self.assertEqual(self.store.status()["missing_bytes"], self.dit.size - 4)

        async def resume(*args, **kwargs):
            self.assertIn("--continue-at", args)
            self.assertEqual(args[args.index("--output") + 1], str(part))
            self.assertEqual(args[-1], self.dit.url)
            self.assertEqual(self.store.status()["file"], self.dit.name)
            with part.open("ab") as output:
                output.write(self.files[self.dit][4:])
            return child()

        self.spawn.side_effect = resume
        await self.store.download()
        self.spawn.assert_awaited_once()
        self.assertFalse(part.exists())
        self.assertEqual((self.store.path / self.dit.name).read_bytes(), self.files[self.dit])
        self.assertEqual(self.store.status()["missing"], 0)

    async def test_corrupt_partial_never_replaces_existing_file(self):
        target = self.store.path / self.dit.name
        target.write_bytes(b"old")
        part = target.with_suffix(".bin.part")
        part.write_bytes(b"!" * self.dit.size)
        with self.assertRaisesRegex(RuntimeError, "Checksum"):
            await self.store.download()
        self.assertEqual(target.read_bytes(), b"old")
        self.assertFalse(part.exists())
        self.spawn.assert_not_awaited()

    async def test_low_disk_space_blocks_download(self):
        self.disk.return_value.free = 1
        with self.assertRaisesRegex(RuntimeError, "disk space"):
            await self.store.download()
        self.spawn.assert_not_awaited()

    async def test_failed_download_can_retry_without_duplicate_transfers(self):
        self.spawn.return_value = child("READY Metal")
        await self.engine.start()
        self.spawn.reset_mock()
        self.spawn.return_value = child(code=28)
        with self.assertLogs(level="ERROR"):
            self.engine.request_download()
            self.assertTrue(self.engine.downloading)
            self.engine.request_download()
            await self.engine.download
        self.spawn.assert_awaited_once()
        self.assertEqual(self.engine.models()["state"], "error")
        self.assertFalse(self.engine.ready)
        self.assertFalse(self.engine.downloading)
        for weight, data in self.files.items():
            (self.store.path / (weight.name + ".part")).write_bytes(data)
        self.engine.request_download()
        await self.engine.download
        self.assertTrue(self.engine.ready)
        self.spawn.assert_awaited_once()

    async def test_failed_metal_probe_never_starts_another_renderer(self):
        self.install()
        self.spawn.return_value = child("ERROR No compatible Metal device", code=1)
        with self.assertLogs(level="ERROR"):
            await self.engine.start()
        self.assertFalse(self.engine.ready)
        self.assertEqual(self.engine.models()["missing"], 0)
        self.assertEqual(self.engine.request_download()["state"], "error")
        with self.assertRaisesRegex(RuntimeError, "Metal"):
            await self.engine.run("input", "output", 2, Mock())
        self.spawn.assert_awaited_once()

    async def test_render_progress_settings_and_no_fallback_after_failure(self):
        self.install()
        await self.store.scan()
        self.engine.device = "Metal"
        self.engine.checking = False
        destination = self.root / "output.png"
        with self.assertRaisesRegex(RuntimeError, "DeMoE"):
            await self.engine.run("source", destination, 2, Mock(), deblur_order="after")
        self.spawn.assert_not_awaited()
        process = child("PROGRESS 3", "PROGRESS 39", "ERROR Metal render failed", code=1)
        self.spawn.return_value = process
        progress = []
        with self.assertRaisesRegex(RuntimeError, "Metal render failed"):
            await self.engine.run("source", destination, 4, progress.append, creativity=6, mask=self.root / "mask.png",
                                  creativity_protect=1, feather_px=34, chroma_denoise=True)
        self.assertEqual(progress, [3, 39])
        self.spawn.assert_awaited_once()
        self.assertEqual(self.spawn.await_args.args[-1], "--render")
        payload = json.loads(process.stdin.write.call_args.args[0])
        self.assertEqual(payload["destination"], str(destination))
        self.assertEqual(payload["mask"], str(self.root / "mask.png"))
        self.assertEqual((payload["factor"], payload["creativity"], payload["creativity_protect"],
                          payload["feather_px"], payload["chroma_denoise"]), (4, 6, 1, 34, True))
        self.assertFalse(destination.exists())


if __name__ == "__main__":
    unittest.main()
