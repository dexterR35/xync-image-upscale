import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from aiohttp import web
from PIL import Image, PngImagePlugin

import image_exports
import server
from tests import benchmark


class ImageTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(server, INPUT=root / "input", OUTPUT=root / "output"))
        server.INPUT.mkdir()
        server.OUTPUT.mkdir()

    def upload(self, image, fmt="PNG", **kwargs):
        data = io.BytesIO()
        image.save(data, format=fmt, **kwargs)
        return server.INPUT / server.store_upload(data.getvalue())

    def test_16_bit_scan_keeps_tones_and_exact_transparency_key(self):
        scan = Image.new("I;16", (5, 1))
        scan.putdata([0, 256, 257, 32768, 65535])
        with Image.open(self.upload(scan, transparency=256)) as result:
            self.assertEqual(result.mode, "RGBA")
            self.assertEqual([result.getpixel((x, 0)) for x in range(5)],
                             [(0, 0, 0, 255), (1, 1, 1, 0), (1, 1, 1, 255),
                              (128, 128, 128, 255), (255, 255, 255, 255)])

    def test_benchmark_prepares_16_bit_scans_without_clipping(self):
        path = server.INPUT / "scan.png"
        scan = Image.new("I;16", (5, 1))
        scan.putdata([0, 257, 16384, 32768, 65535])
        scan.save(path)
        data, size = benchmark.prepare(benchmark.load_source(path), None, "1")
        self.assertEqual(size, scan.size)
        with Image.open(io.BytesIO(data)) as prepared:
            self.assertEqual(prepared.mode, "RGB")
            self.assertEqual(prepared.getchannel("R").tobytes(), bytes([0, 1, 64, 128, 255]))

    def test_exif_orientation_matches_mask_and_preview(self):
        exif = Image.Exif()
        exif[274] = 6
        path = self.upload(Image.new("RGB", (36, 24)), "JPEG", exif=exif)
        self.assertEqual(server.image_size(path), (24, 36))
        self.assertEqual(server.previews.dimensions(path), (24, 36))
        server.check_mask_aspect(path, self.upload(Image.new("RGB", (12, 18))))
        with self.assertRaises(web.HTTPBadRequest):
            server.check_mask_aspect(path, self.upload(Image.new("RGB", (18, 12))))

    def test_png_orientation_after_image_data_matches_preview_and_mask(self):
        source = Image.new("RGBA", (36, 24), "white")
        source.putpixel((0, 0), (12, 34, 56, 78))
        exif = Image.Exif()
        exif[274] = 6
        data = io.BytesIO()
        source.save(data, format="PNG", exif=exif)
        # PNG permits eXIf after IDAT. Move the entire chunk, including its
        # length and CRC, immediately before the 12-byte IEND chunk.
        png = data.getvalue()
        start = png.index(b"eXIf") - 4
        end = start + 12 + int.from_bytes(png[start:start + 4], "big")
        late = png[:start] + png[end:-12] + png[start:end] + png[-12:]
        for contents in (png, late):
            with self.subTest(late_exif=contents == late):
                path = server.INPUT / server.store_upload(contents)
                self.assertEqual(server.image_size(path), (24, 36))
                self.assertEqual(server.previews.dimensions(path), (24, 36))
                with Image.open(path) as normalized:
                    self.assertEqual(normalized.size, (24, 36))
                    self.assertEqual(normalized.getpixel((23, 0)), (12, 34, 56, 78))
                    self.assertEqual(normalized.getexif().get(274, 1), 1)
                server.check_mask_aspect(path, self.upload(Image.new("L", (12, 18))))
                with self.assertRaises(web.HTTPBadRequest):
                    server.check_mask_aspect(path, self.upload(Image.new("L", (18, 12))))

    def test_rejects_multiple_frames_before_storing_a_photo(self):
        with self.assertRaises(web.HTTPBadRequest):
            self.upload(Image.new("RGB", (4, 4)), save_all=True, append_images=[Image.new("RGB", (4, 4), "red")])
        self.assertFalse(list(server.INPUT.iterdir()))

    def test_upload_write_error_removes_partial_file(self):
        write = Path.write_bytes

        def partial(path, data):
            write(path, data[:5])
            raise OSError("disk full")

        with patch.object(Path, "write_bytes", partial), self.assertRaises(web.HTTPInsufficientStorage):
            self.upload(Image.new("RGB", (4, 4)))
        self.assertFalse(list(server.INPUT.iterdir()))

    def test_incomplete_deblur_metadata_does_not_break_history(self):
        path = server.OUTPUT / "Upscale_00001_.png"
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("prompt", json.dumps({
            "1": {"inputs": {"image": "original.png"}},
            "4": {"inputs": {"image": ["1", 0], "upscale_factor": "2"}},
            "5": {"inputs": {"images": ["10", 0]}},
            "8": {"class_type": server.DEBLUR_NODE, "inputs": {"blur_type": "auto"}},
            "10": None,
        }))
        Image.new("RGB", (36, 24)).save(path, pnginfo=metadata)
        item, = server.read_library(0)["items"]
        self.assertEqual(item["factor"], "2")
        self.assertIsNone(item["deblur_order"])

    def test_retouch_without_sliders_and_webp_export_keep_alpha(self):
        path = server.OUTPUT / "Upscale_00001_.png"
        Image.new("RGBA", (36, 24), (25, 50, 75, 96)).save(path)
        item = server.render_photo(path, path, "retouch", {}, False, 0)
        edited = server.OUTPUT / item["name"]
        with Image.open(edited) as saved:
            self.assertEqual(saved.getpixel((0, 0)), (25, 50, 75, 96))
        spec = image_exports.export_sizes(edited)["webp"]
        data = image_exports.encode(edited, "webp", spec, "adaptive")
        self.assertLessEqual(len(data), spec["bytes"])
        with Image.open(io.BytesIO(data)) as webp:
            self.assertEqual(webp.getpixel((0, 0))[3], 96)
