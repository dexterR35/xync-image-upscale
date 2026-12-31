"""Color profiles, phone photos, very large results, unusual folders and leftover files.

Run with the installed Python: runtime/python.exe -B test/photos.py. Set XYNC_APP for another folder.
"""
import io
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

project = Path(__file__).resolve().parents[1]
studio = Path(os.environ.get("XYNC_APP") or Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Xync Upscale")
libs = studio / "app" / ".runtime" / "preview-libs"
sys.path[:0] = [str(project / "src"), str(libs)]
dll = os.add_dll_directory(str(libs))

import provision
provision.MODELS = studio / "models"
import engine
import image_exports
import photo_edits
import previews
import server
from PIL import Image, ImageCms

PROFILE = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


class Photos(unittest.TestCase):
    def setUp(self):
        # The folder name covers user names with diacritics.
        self.root = Path(tempfile.mkdtemp(prefix="xync-Ștefan-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        server.INPUT, server.OUTPUT = self.root / "input", self.root / "output"
        previews.THUMBNAILS = self.root / "thumbnails"
        for folder in (server.INPUT, server.OUTPUT):
            folder.mkdir()

    def upload(self, kind="JPEG", **options):
        data = io.BytesIO()
        Image.new("RGB", (64, 48), (200, 40, 40)).save(data, kind, **options)
        return server.INPUT / server.store_upload(data.getvalue())

    def render(self, source):
        real, engine.upscale = engine.upscale, lambda image, *_: Image.new("RGB", image.size)
        try:
            job = {"kind": "upscale", "settings": {"factor": "1", "creativity": 4}, "source_name": "a", "notes": ""}
            return engine.render(source, server.OUTPUT, job, lambda: None)
        finally:
            engine.upscale = real

    def test_color_profile_is_kept(self):
        result = self.render(self.upload(icc_profile=PROFILE))
        with Image.open(result) as image:
            self.assertEqual(image.info.get("icc_profile"), PROFILE)
        stamp = result.stat().st_mtime_ns
        for data in (previews.overview(result, stamp), previews.thumbnail(result, stamp),
                     previews.region(result, (0, 0, 20, 20))):
            with Image.open(io.BytesIO(data)) as image:
                self.assertIn("icc_profile", image.info)
        with Image.open(self.render(self.upload())) as image:
            self.assertNotIn("icc_profile", image.info)

    def test_exports_show_the_same_color(self):
        import pyvips
        image_exports.AV1GPU = studio / "app" / ".runtime" / "av1gpu-0.13.0" / "av1gpu.exe"
        color = (200, 60, 40)
        plain, wide = server.OUTPUT / "plain.png", server.OUTPUT / "wide.png"
        Image.new("RGBA", (320, 240), (*color, 128)).save(plain)
        pyvips.Image.new_from_file(str(plain)).icc_transform("p3", input_profile="srgb").pngsave(str(wide))
        with Image.open(wide) as image:
            self.assertGreater(abs(image.getpixel((9, 9))[0] - color[0]), 5)
        data = image_exports.encode(wide, "avif", image_exports.export_sizes(wide)["avif"], "quality")
        with Image.open(io.BytesIO(data)) as image:
            pixel = image.convert("RGBA").getpixel((9, 9))
        for value, expected in zip(pixel, (*color, 128)):
            self.assertAlmostEqual(value, expected, delta=4)

    def test_phone_photo_with_second_picture(self):
        path = self.upload("MPO", save_all=True, append_images=[Image.new("RGB", (32, 24), "blue")])
        self.assertEqual(path.suffix, ".jpg")
        with Image.open(self.render(path)) as image:
            self.assertEqual(image.size, (64, 48))
        self.assertEqual(previews.dimensions(path), (64, 48))

    def test_animation_is_refused(self):
        with self.assertRaises(server.web.HTTPBadRequest):
            self.upload("WEBP", save_all=True, append_images=[Image.new("RGB", (64, 48), "blue")])

    def test_background_removal_above_pillow_limit(self):
        import pyvips
        path = server.OUTPUT / "Upscale_1_.png"
        pyvips.Image.black(16000, 12000, bands=3).pngsave(str(path), compression=1)
        real, engine.remove_background = engine.remove_background, lambda image: image
        try:
            result = engine.render(path, server.OUTPUT, {"kind": "cutout"}, lambda: None)
        finally:
            engine.remove_background = real
        self.assertEqual(server.image_size(result), (16000, 12000))

    def test_models_open_in_folder_with_diacritics(self):
        face = shutil.copy(server.FACE_MODEL, self.root / "face.onnx")
        color = shutil.copy(server.COLOR_MODEL, self.root / "color.onnx")
        photo = self.root / "photo.png"
        Image.new("RGB", (200, 200), "gray").save(photo)
        self.assertEqual(photo_edits.face_regions(photo, 1, Path(face)), ())
        with Image.open(photo) as image:
            self.assertEqual(photo_edits.restore(image, Path(color), True).size, (200, 200))

    def test_leftovers(self):
        used, unused = self.upload(), self.upload()
        self.render(used)
        mask = server.INPUT / ("protect_" + "a" * 32 + ".png")
        mask.write_bytes(b"x")
        later = self.upload()
        server.remove_leftovers([used, unused, mask])
        self.assertEqual({path.name for path in server.INPUT.iterdir()}, {used.name, later.name})
        # Keep every upload when a saved result cannot be read.
        (server.OUTPUT / "Upscale_2_.png").write_bytes(b"damaged")
        server.remove_leftovers([later])
        self.assertTrue(later.is_file())


if __name__ == "__main__":
    unittest.main()
