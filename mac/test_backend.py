"""Exercise the same HTTP contract used by the desktop queue, without a GPU."""
import asyncio
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer, unused_port
from PIL import Image, ImageCms

from mac import backend
from mac.launch import secure


OWNER = {"X-Xync-Client": "a" * 32}
OTHER = {"X-Xync-Client": "b" * 32}


def fixture(size=(16, 8), alpha=180, mode="RGBA"):
    stream = io.BytesIO()
    image = Image.new("RGBA", size, (9, 87, 140, alpha)).convert(mode)
    image.save(stream, format="PNG")
    return stream.getvalue()


class FixtureEngine:
    ready = True
    message = "Fixture"
    fail = False
    downloading = False
    deblur_available = False

    def __init__(self):
        self.started = asyncio.Event()
        self.resume = asyncio.Event()
        self.cancelled = asyncio.Event()
        self.factors = []
        self.options = []
        self.downloads = []

    def models(self, *, deblur=False):
        return {"state": "downloading" if self.downloading else "idle", "file": "DeMoE" if deblur else "Kandinsky",
                "done": 0, "total": 1024, "missing": 1 if deblur else 2, "missing_bytes": 1024, "message": ""}

    def request_download(self, *, deblur=False):
        self.downloads.append(deblur)
        self.downloading = True
        return self.models(deblur=deblur)

    async def run(self, source, destination, factor, progress, **options):
        self.options.append(options)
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

    async def submit(self, scale="2", owner=OWNER, **options):
        response = await self.client.post("/jobs", json={
            "image": self.image, "factor": scale, "source_name": "Family.png",
            "notes": "Trip", "checkpoint": "bf16", **options,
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

    async def test_preserve_16_bit_grayscale_range_and_exact_transparency_key(self):
        source = Image.new("I;16", (5, 1))
        source.putdata([0, 16384, 32768, 32769, 65535])
        for key in (None, 32768, 0):
            with self.subTest(key=key):
                data = io.BytesIO()
                source.save(data, format="PNG", transparency=key)
                response = await self.client.post("/upload", data=data.getvalue())
                self.assertEqual(response.status, 200)
                with Image.open(self.root / "input" / (await response.json())["image"]) as image:
                    self.assertEqual(image.mode, "RGB" if key is None else "RGBA")
                    self.assertEqual(image.getchannel("R").tobytes(), bytes([0, 64, 128, 128, 255]))
                    if key is not None:
                        expected = [255] * 5
                        expected[0 if key == 0 else 2] = 0
                        self.assertEqual(image.getchannel("A").tobytes(), bytes(expected))

    async def test_color_profile_conversion_keeps_keyed_transparency(self):
        source = Image.new("RGB", (2, 1))
        source.putdata([(42, 22, 80), (42, 22, 81)])
        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        data = io.BytesIO()
        source.save(data, format="PNG", transparency=(42, 22, 80), icc_profile=profile)
        response = await self.client.post("/upload", data=data.getvalue())
        self.assertEqual(response.status, 200)
        with Image.open(self.root / "input" / (await response.json())["image"]) as image:
            self.assertEqual(image.getchannel("A").tobytes(), bytes([0, 255]))
            self.assertNotIn("icc_profile", image.info)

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

    async def test_downloads_require_user_request_and_exclude_updates(self):
        for path, missing in (("/models", 2), ("/deblur-model", 1)):
            self.assertEqual((await (await self.client.get(path)).json())["missing"], missing)
        self.assertEqual((await self.client.post("/deblur-model/download")).status, 400)
        self.assertEqual(self.engine.downloads, [])
        for deblur, path in ((False, "/models/download"), (True, "/deblur-model/download")):
            headers = {"X-Xync-DeMoE-Use": "noncommercial"} if deblur else {}
            self.assertEqual((await self.client.post("/update/prepare")).status, 200)
            self.assertEqual((await self.client.post(path, headers=headers)).status, 409)
            self.assertEqual((await self.client.post("/update/release")).status, 200)
            response = await self.client.post(path, headers=headers)
            self.assertEqual((await response.json())["state"], "downloading")
            self.assertEqual((await self.client.post("/update/prepare")).status, 409)
            self.engine.downloading = False
        self.assertEqual(self.engine.downloads, [False, True])

    async def test_masked_kandinsky_settings_reach_engine_queue_and_history(self):
        response = await self.client.post("/mask", data=fixture((8, 4), alpha=67))
        filename = (await response.json())["mask"]
        path = self.root / "input" / filename
        with Image.open(path) as mask:
            self.assertEqual((mask.mode, mask.size, mask.getpixel((1, 1))), ("L", (8, 4), 67))
        options = dict(creativity=6, mask=filename, creativity_protect=2, feather_px=44, chroma_denoise=True,
                       deblur_order="before", deblur_mode="local_motion")
        failed = await self.client.post("/jobs", json={"factor": "2", "image": self.image, **options}, headers=OWNER)
        self.assertEqual(failed.status, 503)
        self.assertFalse(self.engine.options)
        self.engine.deblur_available = True
        first = await self.submit("1", **options)
        second = await self.submit("4", **{**options, "deblur_order": "after"})
        await asyncio.wait_for(self.engine.started.wait(), 2)
        self.assertEqual(self.engine.options[0], {**options, "mask": path})
        pending = (await self.queue())[second]
        self.assertEqual(pending["deblur_order"], "after")
        self.assertEqual(pending["mask"], filename)
        self.assertEqual((await self.client.get(f"/queue/{first}/mask", headers=OTHER)).status, 404)
        response = await self.client.get(f"/queue/{first}/mask", headers=OWNER)
        with Image.open(io.BytesIO(await response.read())) as painted:
            self.assertEqual(painted.getpixel((0, 0)), (255, 81, 184, 67))
        self.engine.resume.set()
        a = await self.until(first, "complete")
        b = await self.until(second, "complete")
        self.assertEqual(self.engine.options[1]["deblur_order"], "after")
        await self.client.close()
        await self.open_app()
        items = (await (await self.client.get("/library")).json())["items"]
        self.assertEqual({key: items[1][key] for key in options}, options)
        self.assertEqual(items[1]["notes"], "Trip")
        self.assertEqual((await self.client.delete(a["url"])).status, 200)
        self.assertEqual((await self.client.get(b["url"] + "/mask")).status, 200)
        self.assertEqual((await self.client.delete(b["url"])).status, 200)
        self.assertFalse(path.exists())

    async def test_reject_invalid_settings_and_masks_instead_of_falling_back(self):
        for data in (b"bad", fixture(alpha=0), fixture(mode="RGB"), fixture((1537, 1))):
            self.assertEqual((await self.client.post("/mask", data=data)).status, 400)
        bad = (await (await self.client.post("/mask", data=fixture((4, 8)))).json())["mask"]
        good = (await (await self.client.post("/mask", data=fixture())).json())["mask"]
        for settings in (dict(checkpoint="int8"), dict(creativity=-1), dict(creativity=9), dict(creativity=True),
                         dict(chroma_denoise=1), dict(chroma_denoise="false"), dict(mask=bad),
                         dict(mask=good, feather_px=129), dict(mask=good, creativity_protect=9), dict(feather_px=0),
                         dict(deblur_order="after", deblur_mode="unknown"), dict(deblur_order="skip"), dict(precision="fp16")):
            with self.subTest(settings=settings):
                result = await self.client.post("/jobs", json={"factor": "2", "image": self.image, **settings}, headers=OWNER)
                self.assertEqual(result.status, 400)
        for mask in ("../" + good, self.image):
            result = await self.client.post("/jobs", json={"factor": "2", "image": self.image, "mask": mask}, headers=OWNER)
            self.assertEqual(result.status, 404)
        self.assertFalse(self.engine.options)
        self.engine.resume.set()
        await self.until(await self.submit(mask=good), "complete")
        self.assertEqual(self.engine.options[0], {"mask": self.root / "input" / good, "creativity": 4,
                                                 "creativity_protect": 2, "feather_px": 24, "chroma_denoise": False})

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
