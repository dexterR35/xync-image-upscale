"""Windows workspace integration checks. No GPU or network needed."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aiohttp import web
import server
from workspace import workspace_page


class DesktopTests(unittest.IsolatedAsyncioTestCase):
    def test_browser_and_desktop_pages(self):
        for video in (False, True):
            with self.subTest(video=video):
                browser = workspace_page(video=video)
                app = workspace_page(video=video, desktop=True)
                self.assertIn("<body>", browser)
                self.assertIn("<body data-desktop>", app)
                self.assertIn("<title>Xync Video Upscale</title>" if video else "<title>Xync Upscale</title>", app)
                self.assertNotIn("data-desktop", browser)

    async def test_instance_header_only_on_local_desktop_status(self):
        for instance, path, expected in ((None, "/status", None), ("test", "/status", "test"), ("test", "/", None)):
            with self.subTest(instance=instance, path=path), patch.object(server, "DESKTOP_INSTANCE", instance):
                response = web.Response()
                await server.secure_response(SimpleNamespace(path=path, app={}), response)
                self.assertEqual(expected, response.headers.get("X-Xync-Instance"))
                if expected:
                    self.assertEqual("no-store", response.headers["Cache-Control"])

    def test_model_choice_is_allowlisted_and_requires_installed_weights(self):
        defaults = dict(precision=["bfloat16"], decode=["exact_stock_pixel_blend"],
                        attention=["default"], timestep=["auto"])
        with patch.object(server, "INT8_PATH") as weights:
            weights.is_file.return_value = False
            bf16 = server.job_settings({}, defaults)
            self.assertEqual(server.MODEL, server.workflow("image.png", bf16)["2"]["inputs"]["model_name"])
            with self.assertRaises(web.HTTPBadRequest):
                server.job_settings({"checkpoint": "int8"}, defaults)
            weights.is_file.return_value = True
            int8 = server.job_settings({"checkpoint": "int8"}, defaults)
            self.assertEqual(server.INT8_MODEL, server.workflow("image.png", int8)["2"]["inputs"]["model_name"])
            with self.assertRaises(web.HTTPBadRequest):
                server.job_settings({"checkpoint": "../other.safetensors"}, defaults)

    def test_pascal_uses_compatibility_settings(self):
        opts = dict(precision=["auto", "bfloat16"], decode=["exact_stock_pixel_blend"],
                    attention=["default"], timestep=["auto"])
        with patch.object(server, "GPU_SM", 61), patch.object(server, "INT8_PATH") as weights:
            weights.is_file.return_value = True
            loader = server.workflow("image.png", server.job_settings({}, opts))["2"]["inputs"]
            self.assertEqual(loader["compute_dtype"], "auto")
            self.assertTrue(loader["exact_mode"])
            with self.assertRaises(web.HTTPBadRequest):
                server.job_settings({"checkpoint": "int8"}, opts)
        with patch.object(server, "GPU_SM", 120):
            settings = server.job_settings({}, opts)
            self.assertEqual(settings["precision"], "bfloat16")
            self.assertFalse(settings["exact_mode"])
