"""Queue tests against the HTTP app and a controlled ComfyUI queue."""
import asyncio
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import uuid

from aiohttp.test_utils import TestClient, TestServer
from PIL import Image, PngImagePlugin

import server


OWNER = {"X-Xync-Client": "a" * 32}
OTHER = {"X-Xync-Client": "b" * 32}


class QueueTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.enterContext(patch.multiple(server, INPUT=root / "input", OUTPUT=root / "output",
                                         ANALYTICS=root / "analytics.jsonl"))
        self.enterContext(patch.object(server.previews, "THUMBNAILS", root / "thumbs"))
        self.addCleanup(server.previews.thumbnail.cache_clear)
        server.INPUT.mkdir()
        server.OUTPUT.mkdir()
        self.pending, self.running, self.history = [], [], {}
        self.comfy = self.enterContext(patch.object(server, "comfy", side_effect=self.engine))
        self.cancel = self.enterContext(patch.object(server, "cancel_prompt"))
        app = server.create_app()
        self.state = app[server.STATE] = {
            "options": {"precision": ["bfloat16", "auto"], "attention": ["default"],
                        "decode": ["exact_stock_pixel_blend"], "timestep": ["auto"]},
            "thumbnails": asyncio.Semaphore(2), "photo_lock": asyncio.Lock(),
        }
        self.client = TestClient(TestServer(app))
        self.addAsyncCleanup(self.client.close)
        await self.client.start_server()
        self.enterContext(patch.object(server, "PORT", self.client.port))
        data = io.BytesIO()
        Image.new("RGB", (36, 24), "orange").save(data, format="PNG")
        self.raw = data.getvalue()
        response = await self.client.post("/upload", data=self.raw)
        self.image = (await response.json())["image"]

    async def engine(self, request, path, payload=None):
        if path == "/prompt":
            self.assertNotIn(OWNER["X-Xync-Client"], json.dumps(payload))
            prompt_id = str(uuid.uuid4())
            self.pending.append([len(self.pending), prompt_id])
            return {"prompt_id": prompt_id}
        if path == "/queue":
            return {"queue_running": self.running, "queue_pending": self.pending}
        if path.startswith("/history/"):
            prompt_id = path.split("/")[-1]
            return {prompt_id: self.history[prompt_id]} if prompt_id in self.history else {}
        self.fail(f"Unexpected engine endpoint {path}")

    async def submit(self, client=OWNER, expected=200):
        response = await self.client.post("/jobs", json={
            "image": self.image, "factor": "2", "source_name": "sample.png", "notes": "portrait",
            "creativity": 3, "chroma_denoise": True,
        }, headers=client)
        self.assertEqual(response.status, expected, await response.text())
        if expected == 200:
            return (await response.json())["id"]

    async def queue(self, client=OWNER):
        response = await self.client.get("/queue", headers=client)
        self.assertEqual(response.status, 200, await response.text())
        self.assertIn("no-store", response.headers["Cache-Control"])
        return (await response.json())["jobs"]

    def finish(self, prompt_id):
        self.running.clear()
        self.pending.clear()
        path = server.OUTPUT / "Upscale_00001_.png"
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("prompt", json.dumps({
            "1": {"inputs": {"image": self.image}}, "4": {"inputs": {"upscale_factor": "2"}},
        }))
        Image.new("RGB", (72, 48), "orange").save(path, pnginfo=metadata)
        self.history[prompt_id] = {"status": {"status_str": "success"},
                                   "outputs": {"5": {"images": [{"filename": path.name}]}}}
        return path

    async def test_return_to_workspace_recovers_source_status_and_result(self):
        job = await self.submit()
        await self.client.get("/video")
        await self.client.get("/")
        queued, = await self.queue()
        self.assertEqual((queued["id"], queued["state"], queued["ahead"]), (job, "queued", 0))
        self.assertEqual(queued["image"], self.image)
        self.assertEqual(queued["source_size"], [36, 24])
        self.assertEqual(queued["source_name"], "sample.png")
        self.assertEqual(queued["factor"], "2")
        self.assertEqual(queued["creativity"], 3)
        self.assertTrue(queued["chroma_denoise"])
        self.assertIsNone(queued["started"])
        self.assertGreater(queued["created"], 1_000_000_000_000)
        source = await self.client.get(f"/queue/{job}/source", headers=OWNER)
        self.assertEqual(await source.read(), self.raw)
        self.assertIn("no-store", source.headers["Cache-Control"])
        preview = await self.client.get(f"/queue/{job}/thumbnail", headers=OWNER)
        self.assertEqual(preview.content_type, "image/webp")
        with Image.open(io.BytesIO(await preview.read())) as image:
            self.assertEqual(image.size, (36, 24))
        self.running.append(self.pending.pop())
        running, = await self.queue()
        self.assertEqual(running["state"], "running")
        self.assertGreaterEqual(running["started"], running["created"])
        poll = await self.client.get(f"/jobs/{job}", headers=OWNER)
        self.assertEqual(await poll.json(), running)
        path = self.finish(job)
        first, second = await asyncio.gather(self.queue(), self.queue())
        self.assertEqual(first, second)
        done, = first
        self.assertEqual((done["state"], done["width"], done["height"]), ("complete", 72, 48))
        self.assertEqual(done["url"], f"/library/{path.name}")
        self.assertEqual(len(server.ANALYTICS.read_text().splitlines()), 1)
        self.history.clear()
        self.comfy.reset_mock()
        self.assertEqual(await self.queue(), first)
        self.comfy.assert_not_called()
        response = await self.client.delete(f"/queue/{job}", headers=OWNER)
        self.assertEqual(await response.json(), {"dismissed": True})
        self.assertEqual(await self.queue(), [])
        self.assertTrue(path.is_file())
        self.assertTrue((server.INPUT / self.image).is_file())

    async def test_queue_is_private_and_counts_other_jobs_without_disclosing_them(self):
        first = await self.submit()
        foreign = await self.submit(OTHER)
        last = await self.submit()
        self.running.append(self.pending.pop(0))
        self.comfy.reset_mock()
        jobs = await self.queue()
        self.assertEqual([item["id"] for item in jobs], [last, first])
        self.assertEqual(jobs[0]["ahead"], 2)
        self.assertNotIn(foreign, json.dumps(jobs))
        self.assertNotIn(OWNER["X-Xync-Client"], json.dumps(jobs))
        self.assertEqual(self.comfy.await_count, 1)
        for method, url in (("GET", f"/queue/{first}/source"), ("GET", f"/queue/{first}/thumbnail"),
                            ("GET", f"/jobs/{first}"), ("POST", f"/jobs/{first}/cancel"),
                            ("DELETE", f"/queue/{first}")):
            response = await self.client.request(method, url, headers=OTHER)
            self.assertEqual(response.status, 404)
        self.cancel.assert_not_awaited()
        self.assertEqual((await self.client.get("/queue")).status, 400)
        await self.submit({"X-Xync-Client": "invalid"}, 400)
        self.assertEqual((await self.client.delete(f"/queue/{first}", headers=OWNER)).status, 409)

    async def test_cancel_pending_and_race_with_completion(self):
        job = await self.submit()
        response = await self.client.post(f"/jobs/{job}/cancel", headers=OWNER)
        self.assertEqual(response.status, 200)
        self.assertTrue((await self.queue())[0]["cancel_requested"])
        self.pending.clear()
        self.assertEqual((await self.queue())[0]["state"], "cancelled")
        other = await self.submit()
        await self.client.post(f"/jobs/{other}/cancel", headers=OWNER)
        self.finish(other)
        self.assertEqual((await self.queue())[0]["state"], "complete")

    async def test_engine_disconnected_is_retryable_but_engine_exit_is_final(self):
        job = await self.submit()
        self.state["engine"] = Mock()
        self.state["engine"].poll.return_value = None
        self.comfy.side_effect = TimeoutError()
        self.assertEqual((await self.client.get("/queue", headers=OWNER)).status, 503)
        self.comfy.side_effect = self.engine
        self.running.append(self.pending.pop())
        self.assertEqual((await self.queue())[0]["state"], "running")
        self.state["engine"].poll.return_value = 1
        self.assertEqual((await self.queue())[0]["state"], "failed")
        self.assertNotIn(job, self.state["jobs"])

    async def test_deleting_history_keeps_source_used_by_another_job(self):
        job = await self.submit()
        result = self.finish(job)
        await self.queue()
        other = await self.submit()
        response = await self.client.delete(f"/library/{result.name}")
        self.assertEqual(response.status, 200)
        self.assertFalse(result.exists())
        self.assertEqual([item["id"] for item in await self.queue()], [other])
        source = await self.client.get(f"/queue/{other}/source", headers=OWNER)
        self.assertEqual(await source.read(), self.raw)

    async def test_navigation_during_submit_still_records_the_job(self):
        accepted = asyncio.Event()
        release = asyncio.Event()

        async def hold_response(request, path, payload=None):
            result = await self.engine(request, path, payload)
            if path == "/prompt":
                accepted.set()
                await release.wait()
            return result

        self.comfy.side_effect = hold_response
        pending = asyncio.create_task(self.submit())
        try:
            await asyncio.wait_for(accepted.wait(), 3)
            pending.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await pending
        finally:
            release.set()
        await self.client.get("/video")
        jobs = await self.queue()
        self.assertEqual([item["id"] for item in jobs], [self.pending[0][1]])

    async def test_temporary_gap_and_eviction(self):
        job = await self.submit()
        entry = self.pending.pop()
        self.assertEqual((await self.queue())[0]["state"], "queued")
        self.running.append(entry)
        self.assertEqual((await self.queue())[0]["state"], "running")
        item = self.state["image_queue"][job]
        self.assertIsNone(item.missing_since)
        self.running.clear()
        await self.queue()
        item.missing_since -= 20
        self.assertEqual((await self.queue())[0]["state"], "failed")

    async def test_limits_keep_active_jobs_and_legacy_jobs_work(self):
        old = await self.submit({})
        self.assertEqual(await self.queue(), [])
        self.running.append(self.pending.pop())
        response = await self.client.get(f"/jobs/{old}")
        self.assertEqual((await response.json())["state"], "running")
        self.running.clear()
        with patch.object(server, "QUEUE_PER_CLIENT", 1):
            job = await self.submit()
            await self.submit(expected=429)
            self.finish(job)
            new = await self.submit()
            self.assertEqual([entry["id"] for entry in await self.queue()], [new])
