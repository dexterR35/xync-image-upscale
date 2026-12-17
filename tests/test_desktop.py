"""Windows workspace integration checks. No GPU or network needed."""
import asyncio
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import server
from workspace import workspace_page


class DesktopTests(unittest.IsolatedAsyncioTestCase):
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
