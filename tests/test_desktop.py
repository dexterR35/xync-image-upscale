"""Windows workspace integration checks. No GPU or network needed."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import server
from workspace import workspace_page


class DesktopTests(unittest.IsolatedAsyncioTestCase):
    async def test_retired_models_are_unavailable_even_with_legacy_settings(self):
        routes = [route.resource.canonical for route in server.create_app().router.routes()]
        self.assertFalse(any("deblur" in path for path in routes))
        options = dict(decode=["exact_stock_pixel_blend"],
                       attention=["default"], timestep=["auto"])
        with self.assertRaises(web.HTTPBadRequest):
            server.job_settings({"deblur_order": "before"}, options)
        settings = server.job_settings({"chroma_denoise": True}, options)
        graph = server.workflow("image.png", settings)
        self.assertEqual(graph["9"]["class_type"], "XyncChromaDenoise")
        for data in ({"mode": "regions", "preview": True}, {"mode": "retouch", "strength": 30}):
            with self.assertRaises(web.HTTPBadRequest):
                await server.photo(SimpleNamespace(json=AsyncMock(return_value=data)))

    def test_available_models_have_a_license_entry(self):
        root = Path(__file__).resolve().parents[1]
        inventory = (root / "docs/MODEL-LICENSES.md").read_text(encoding="utf-8").split("## Features excluded")[0]
        for manifest in ("models.json", "video-models.json"):
            for entry in json.loads((root / manifest).read_text(encoding="utf-8")):
                self.assertIn(Path(entry["path"]).name, inventory)
        images = json.loads((root / "models.json").read_text(encoding="utf-8"))
        self.assertEqual([entry["path"] for entry in images if entry["path"].startswith("diffusion_models/")],
                         ["diffusion_models/" + server.MODEL])
        setup = (root / "install.ps1").read_text(encoding="utf-8").lower()
        for name in ("demoe", "rsfnet", "kandinsky-imagesr-2.0-int8", "includeint8", "skipint8"):
            self.assertNotIn(name, setup)

    def test_browser_has_no_update_endpoints(self):
        with patch.object(server, "DESKTOP_INSTANCE", None):
            app = server.create_app()
            self.assertFalse(any(route.resource.canonical.startswith("/update/") for route in app.router.routes()))

    async def test_only_local_workspace_requests_reach_handlers(self):
        handler = AsyncMock(return_value=web.Response())
        host = f"127.0.0.1:{server.PORT}"
        request = SimpleNamespace(remote="127.0.0.1", host=host, headers={"Origin": server.URL})
        await server.trusted_requests(request, handler)
        handler.assert_awaited_once_with(request)
        handler.reset_mock()
        for remote, target, headers in (
            ("192.0.2.1", host, {}),
            ("127.0.0.1", "example.org", {}),
            ("127.0.0.1", host, {"Origin": "https://example.org"}),
            ("127.0.0.1", host, {"Sec-Fetch-Site": "same-site"}),
            ("127.0.0.1", host, {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate",
                                 "Sec-Fetch-Dest": "document"}),
        ):
            with self.subTest(remote=remote, host=target, headers=headers), self.assertRaises(web.HTTPForbidden):
                request = SimpleNamespace(remote=remote, host=target, headers=headers)
                await server.trusted_requests(request, handler)
        handler.assert_not_awaited()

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

    def test_kandinsky_bf16_is_fixed_for_all_image_scales(self):
        defaults = dict(decode=["exact_stock_pixel_blend"], attention=["default"], timestep=["auto"])
        for scale in ("1", "2", "4"):
            with self.subTest(scale=scale):
                job = server.job_settings({"factor": scale}, defaults)
                graph = server.workflow("image.png", job)
                self.assertEqual(graph["2"]["inputs"], {
                    "model_name": "kandinsky-imagesr-2.0-bf16.safetensors", "compute_dtype": "bfloat16",
                    "fast_gelu_fusion": False, "exact_mode": False,
                })
                self.assertEqual(graph["4"]["inputs"]["upscale_factor"], scale)
        for invalid in ({"checkpoint": "int8"}, {"checkpoint": "../other.safetensors"},
                        {"precision": "float16"}, {"precision": "auto"}):
            with self.subTest(payload=invalid), self.assertRaises(web.HTTPBadRequest):
                server.job_settings(invalid, defaults)

    async def test_engine_without_bf16_reports_unavailable_before_submit(self):
        request = SimpleNamespace(app={server.STATE: {}})

        async def engine(request, path):
            if path == "/system_stats":
                return {"devices": [{"type": "cuda"}]}
            node = path.rsplit("/", 1)[-1]
            required = {"compute_dtype": ["COMBO", {"options": ["auto", "float16"]}]}
            return {node: {"input": {"required": required}}}

        with patch.object(server, "comfy", engine), patch.object(server.MODEL_HUB, "missing", return_value=[]):
            reply = json.loads((await server.status(request)).text)
            self.assertFalse(reply["ready"])
            self.assertIn("BF16", reply["message"])
            with self.assertRaises(web.HTTPServiceUnavailable):
                await server.engine_options(request)

    async def test_incomplete_engine_schema_returns_a_setup_message(self):
        request = SimpleNamespace(app={server.STATE: {}})

        async def engine(request, path):
            if path == "/system_stats":
                return {"devices": [{"type": "cuda"}]}
            node = path.rsplit("/", 1)[-1]
            return {node: {"input": {"required": {"compute_dtype": field}}}}

        with patch.object(server, "comfy", engine), patch.object(server.MODEL_HUB, "missing", return_value=[]):
            for field in (["COMBO"], ["COMBO", None], ["COMBO", {"options": "bfloat16"}]):
                with self.subTest(field=field):
                    reply = json.loads((await server.status(request)).text)
                    self.assertFalse(reply["ready"])
                    self.assertIn("compute_dtype", reply["message"])
                    self.assertNotIn("options", request.app[server.STATE])


class UpdateGateTests(unittest.IsolatedAsyncioTestCase):
    headers = {"X-Xync-Instance": "local-host"}

    async def asyncSetUp(self):
        self.enterContext(patch.object(server, "DESKTOP_INSTANCE", self.headers["X-Xync-Instance"]))
        self.engine = self.enterContext(patch.object(server, "comfy", new_callable=AsyncMock))
        self.empty = {"queue_running": [], "queue_pending": []}
        self.engine.return_value = self.empty
        self.video = server.VideoStudio(server.COMFY, server.INPUT, server.OUTPUT, self.engine, server.cancel_prompt)
        with patch.object(server, "VideoStudio", return_value=self.video):
            self.app = server.create_app()
        self.state = self.app[server.STATE] = {"stop": asyncio.Event()}
        self.started, self.resume = asyncio.Event(), asyncio.Event()

        async def hold(request):
            self.started.set()
            await self.resume.wait()
            return web.Response()

        class Download(web.Response):
            async def write_eof(response, data=b""):
                self.started.set()
                await self.resume.wait()
                await super().write_eof(data)

        async def stream(request):
            return Download(body=b"image")

        self.app.router.add_post("/hold", hold)
        self.app.router.add_get("/stream", stream)
        self.client = TestClient(TestServer(self.app))
        self.addAsyncCleanup(self.client.close)
        self.addCleanup(self.resume.set)
        await self.client.start_server()
        self.enterContext(patch.object(server, "PORT", self.client.port))

    async def prepare(self, busy=False):
        response = await self.client.post("/update/prepare", headers=self.headers)
        self.assertEqual(response.status, 409 if busy else 200)
        self.assertEqual(await response.json(), {"ready": not busy})

    async def test_reservation_rejects_new_work_but_allows_shutdown_and_release(self):
        response = await self.client.get("/update/status")
        self.assertEqual(await response.json(), {"busy": False})
        self.assertIn("no-store", response.headers["Cache-Control"])
        for headers in ({}, {"X-Xync-Instance": "wrong"}, {**self.headers, "Origin": "https://example.com"}):
            for path in ("/update/prepare", "/update/release"):
                self.assertEqual((await self.client.post(path, headers=headers)).status, 403)
        await self.prepare()
        await self.prepare(busy=True)
        for path in ("/jobs", "/upload", "/video/jobs", "/video/upload", "/models/download",
                     "/video/models/download", "/library/image/export/webp", "/cutout"):
            self.assertEqual((await self.client.post(path)).status, 409, path)
        self.assertEqual((await self.client.delete("/library/image")).status, 409)
        self.assertEqual((await self.client.get("/stream?download=1")).status, 409)
        self.assertEqual((await self.client.post("/update/release", headers=self.headers)).status, 200)
        self.resume.set()
        self.assertEqual((await self.client.post("/hold")).status, 200)
        await self.prepare()
        self.assertEqual((await self.client.post("/shutdown")).status, 200)
        await asyncio.wait_for(self.state["stop"].wait(), 1)

    async def test_all_engine_jobs_and_unknown_engine_state_prevent_update(self):
        for queue in (None, {}, {**self.empty, "queue_running": [[0, "running"]]},
                      {**self.empty, "queue_pending": [[1, "pending"]]}):
            self.engine.return_value = queue
            await self.prepare(busy=True)
        self.engine.side_effect = TimeoutError
        await self.prepare(busy=True)
        self.state["engine"] = Mock()
        self.state["engine"].poll.return_value = 1  # Already stopped, no work to interrupt.
        await self.prepare()

    async def test_model_download_video_and_export_block_updates_even_with_empty_gpu_queue(self):
        for hub in (self.video.models, server.MODEL_HUB):
            with patch.object(hub, "thread") as thread:
                thread.is_alive.return_value = True
                await self.prepare(busy=True)
        work = asyncio.create_task(self.resume.wait())
        self.video.tasks["video"] = work
        await self.prepare(busy=True)
        del self.video.tasks["video"]
        self.app[server.EXPORTS].active = work
        await self.prepare(busy=True)
        self.resume.set()
        await work
        await self.prepare()

    async def test_upload_and_streaming_download_hold_the_reservation(self):
        for method, path in (("POST", "/hold"), ("GET", "/stream?download=1")):
            self.started.clear()
            self.resume.clear()
            task = asyncio.create_task(self.client.request(method, path))
            await asyncio.wait_for(self.started.wait(), 2)
            await self.prepare(busy=True)
            self.resume.set()
            response = await task
            await response.read()
        await self.prepare()

    async def test_submission_during_queue_poll_invalidates_even_a_finished_request(self):
        async def pending_queue(request, path):
            self.assertEqual(path, "/queue")
            self.started.set()
            await self.resume.wait()
            return self.empty

        self.engine.side_effect = pending_queue
        poll = asyncio.create_task(self.prepare(busy=True))
        await asyncio.wait_for(self.started.wait(), 2)
        await self.client.post("/jobs")  # Completes before the old queue response arrives.
        self.resume.set()
        await poll
        await self.prepare()
