"""Exercise the same HTTP contract used by the desktop queue, without a GPU."""
import asyncio
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer, unused_port
from PIL import Image

from mac import backend
from mac.launch import secure


OWNER = {"X-Xync-Client": "a" * 32}
OTHER = {"X-Xync-Client": "b" * 32}


def fixture():
    stream = io.BytesIO()
    image = Image.new("RGBA", (16, 8), (9, 87, 140, 180))
    image.save(stream, format="PNG")
    return stream.getvalue()


class FixtureEngine:
    ready = True
    message = "Fixture"
    fail = False

    def __init__(self):
        self.started = asyncio.Event()
        self.resume = asyncio.Event()
        self.cancelled = asyncio.Event()
        self.factors = []

    async def run(self, source, destination, factor, progress):
        self.factors.append(factor)
        destination.write_bytes(b"partial image")
        progress(37)
        self.started.set()
        try:
            await self.resume.wait()
        except asyncio.CancelledError:
            self.cancelled.set()
            raise
        if self.fail:
            raise RuntimeError("The test GPU is busy.")
        with Image.open(source) as image:
            image.resize((image.width * factor, image.height * factor)).save(destination)


class BackendTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        await self.open_app()
        response = await self.client.post("/upload", data=fixture())
        self.assertEqual(response.status, 200)
        self.image = (await response.json())["image"]

    async def open_app(self):
        self.engine = FixtureEngine()
        app = backend.create_app(self.root, self.engine)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def submit(self, scale="2", owner=OWNER):
        response = await self.client.post("/jobs", json={
            "image": self.image, "factor": scale, "source_name": "Family.png",
            "notes": "Trip", "checkpoint": "bf16",
        }, headers=owner)
        self.assertEqual(response.status, 200)
        return (await response.json())["id"]

    async def queue(self, owner=OWNER):
        result = await self.client.get("/queue", headers=owner)
        return {job["id"]: job for job in (await result.json())["jobs"]}

    async def until(self, key, state):
        for _ in range(100):
            job = (await self.queue())[key]
            if job["state"] == state:
                return job
            await asyncio.sleep(.01)
        self.fail(f"Expected {state}, got {job}")

    async def test_updates_wait_for_queue_and_block_new_work_until_released(self):
        first = await self.submit()
        await asyncio.wait_for(self.engine.started.wait(), 2)
        second = await self.submit()
        response = await self.client.post("/update/prepare")
        self.assertEqual(response.status, 409)
        self.assertEqual(await response.json(), {"ready": False})
        self.engine.resume.set()
        item = await self.until(first, "complete")
        await self.until(second, "complete")
        response = await self.client.post("/update/prepare")
        self.assertEqual(response.status, 200)
        self.assertEqual(await response.json(), {"ready": True})
        self.assertEqual((await self.client.post("/update/prepare")).status, 409)
        self.assertEqual((await self.client.post("/upload", data=fixture())).status, 409)
        self.assertEqual((await self.client.post("/jobs", json={}, headers=OWNER)).status, 409)
        self.assertEqual((await self.client.delete(item["url"])).status, 409)
        self.assertEqual((await self.client.get(item["url"] + "?download=1")).status, 409)
        self.assertEqual((await self.queue())[first]["state"], "complete")
        self.assertEqual((await self.client.post("/update/release")).status, 200)
        await self.until(await self.submit(), "complete")

    async def test_local_session_authentication_precedes_update_lock(self):
        await self.client.close()
        app = backend.create_app(self.root, self.engine)
        port = unused_port()
        url = secure(app, port)
        self.client = TestClient(TestServer(app, port=port))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        self.assertEqual((await self.client.post("/update/prepare")).status, 403)
        origin, key = url.split("/start/")
        await self.client.get("/start/" + key, allow_redirects=False)
        self.assertEqual((await self.client.post("/update/prepare", headers={"Origin": origin})).status, 200)
        for path in ("/upload", "/update/release"):
            response = await self.client.post(path, headers={"Origin": "https://example.com"})
            self.assertEqual(response.status, 403)
        self.assertEqual((await self.client.post("/upload")).status, 409)
        self.client.session.cookie_jar.clear()
        self.assertEqual((await self.client.post("/update/release")).status, 403)

    async def test_cancel_pending_and_running_without_duplicate_submission(self):
        first = await self.submit()
        await asyncio.wait_for(self.engine.started.wait(), 2)
        second = await self.submit("1")
        third = await self.submit("4")
        for _ in range(2):
            jobs = await self.queue()
            self.assertEqual(jobs[first]["progress"], 37)
            self.assertEqual(jobs[first]["source_name"], "Family.png")
            self.assertEqual(jobs[second]["ahead"], 1)
            self.assertEqual(jobs[third]["ahead"], 2)
        self.assertEqual((await self.client.delete("/queue/" + first, headers=OWNER)).status, 409)
        await self.client.post(f"/jobs/{second}/cancel", headers=OWNER)
        self.assertEqual((await self.queue())[third]["ahead"], 1)
        await self.client.post(f"/jobs/{first}/cancel", headers=OWNER)
        await asyncio.wait_for(self.engine.cancelled.wait(), 2)
        self.engine.resume.set()
        await self.until(third, "complete")
        jobs = await self.queue()
        self.assertEqual([jobs[key]["state"] for key in (first, second)], ["cancelled", "cancelled"])
        self.assertEqual(self.engine.factors, [2, 4])
        self.assertEqual(len(list((self.root / "output").iterdir())), 1)

    async def test_restore_preview_download_and_shared_source(self):
        first = await self.submit()
        second = await self.submit("4")
        for suffix in ("source", "thumbnail"):
            result = await self.client.get(f"/queue/{second}/{suffix}", headers=OWNER)
            self.assertEqual(result.content_type, "image/png")
            self.assertEqual(Image.open(io.BytesIO(await result.read())).size, (16, 8))
        self.engine.resume.set()
        a = await self.until(first, "complete")
        b = await self.until(second, "complete")
        self.assertEqual((b["width"], b["height"], b["progress"]), (64, 32, 100))
        self.assertEqual((await self.client.delete("/queue/" + first, headers=OWNER)).status, 200)
        await self.client.close()
        await self.open_app()
        self.assertEqual(await self.queue(), {})
        items = (await (await self.client.get("/library")).json())["items"]
        self.assertEqual([item["name"] for item in items], [b["name"], a["name"]])
        self.assertEqual(items[0]["notes"], "Trip")
        self.assertEqual((await self.client.delete(a["url"])).status, 200)
        for suffix, size in (("/source", (16, 8)), ("/source-preview", (16, 8)), ("/preview", (64, 32)),
                             ("/thumbnail", (64, 32)), ("/preview?region=0,0,20,10&width=10", (10, 5))):
            response = await self.client.get(b["url"] + suffix)
            self.assertEqual(Image.open(io.BytesIO(await response.read())).size, size)
        response = await self.client.get(b["url"] + "?download=1")
        self.assertIn("attachment", response.headers["Content-Disposition"])
        with Image.open(io.BytesIO(await response.read())) as image:
            self.assertEqual(image.mode, "RGBA")
            self.assertEqual(image.size, (64, 32))
        self.assertEqual((await self.client.get(b["url"] + "/preview?region=62,0,20,10")).status, 400)
        self.assertEqual((await self.client.delete(b["url"])).status, 200)
        self.assertEqual((await self.client.get(b["url"])).status, 404)
        self.assertFalse((self.root / "input" / self.image).exists())

    async def test_client_boundaries_and_limits(self):
        key = await self.submit()
        self.assertEqual(await self.queue(OTHER), {})
        self.assertEqual((await self.client.get("/queue")).status, 400)
        self.assertEqual((await self.client.get(f"/queue/{key}/source", headers=OTHER)).status, 404)
        self.assertEqual((await self.client.post(f"/jobs/{key}/cancel", headers=OTHER)).status, 404)
        self.assertEqual((await self.client.post("/upload", data=b"bad")).status, 400)
        for data, code in (({"image": "../test.png", "factor": "1"}, 404), ({"image": self.image, "factor": 4}, 400)):
            self.assertEqual((await self.client.post("/jobs", json=data, headers=OWNER)).status, code)
        with patch.object(backend, "RESULT_PIXELS", 100):
            bad = await self.client.post("/jobs", json={"image": self.image, "factor": "2"}, headers=OWNER)
            self.assertEqual(bad.status, 400)
        with patch.object(backend, "SOURCE_PIXELS", 100):
            self.assertEqual((await self.client.post("/upload", data=fixture())).status, 400)
        with patch.object(backend, "MAX_QUEUE", 1):
            full = await self.client.post("/jobs", json={"image": self.image, "factor": "1"}, headers=OWNER)
            self.assertEqual(full.status, 429)
        await self.client.close()
        self.assertTrue(self.engine.cancelled.is_set())
        self.assertFalse(list((self.root / "output").iterdir()))

    async def test_history_pagination_after_a_result_is_moved_in_finder(self):
        self.engine.resume.set()
        names = []
        for factor in ("1", "2", "4"):
            item = await self.until(await self.submit(factor), "complete")
            names.append(item["name"])
        (self.root / "output" / names[1]).rename(self.root / "moved.png")
        with patch.object(backend, "PAGE", 1):
            page = await (await self.client.get("/library")).json()
            self.assertEqual(page["items"][0]["name"], names[2])
            page = await (await self.client.get("/library?offset=" + str(page["next"]))).json()
            self.assertEqual(page["items"][0]["name"], names[0])
            self.assertIsNone(page["next"])

    async def test_engine_failure_does_not_block_queue(self):
        self.engine.ready = False
        self.assertFalse((await (await self.client.get("/status")).json())["ready"])
        self.assertEqual((await self.client.post("/jobs", json={}, headers=OWNER)).status, 503)
        self.engine.ready = self.engine.fail = True
        with self.assertLogs(level="ERROR"):
            key = await self.submit()
            self.engine.resume.set()
            self.assertEqual((await self.until(key, "failed"))["message"], "The test GPU is busy.")
        self.engine.fail = False
        next_key = await self.submit("1")
        await self.until(next_key, "complete")
        self.assertEqual((await self.client.get(f"/jobs/{next_key}", headers=OWNER)).status, 200)
        self.assertEqual(len(list((self.root / "output").iterdir())), 1)


if __name__ == "__main__":
    unittest.main()
