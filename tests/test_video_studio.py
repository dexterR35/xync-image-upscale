import asyncio
import json
import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiohttp import web

import video_studio as video


class VideoStudioTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.inputs = self.root / "input"
        self.inputs.mkdir()
        self.studio = video.VideoStudio(self.root / "models", self.inputs, self.root / "output",
                                       AsyncMock(), AsyncMock())

    async def test_cancel_queued_video_does_not_wait_for_other_clip(self):
        source = "video_" + "a" * 32 + ".mp4"
        (self.inputs / source).touch()
        request = SimpleNamespace(json=AsyncMock(return_value={"mode": "relay2", "source": source}))
        async with self.studio.lock:
            with patch.object(video.shutil, "which", return_value="ffmpeg"), \
                    patch.object(self.studio.models, "missing", return_value=[]), \
                    patch.object(video, "clip_info", return_value={"hdr": False}):
                response = await self.studio.submit(request)
            job_id = json.loads(response.text)["id"]
            task = self.studio.tasks[job_id]
            await asyncio.sleep(0)
            query = SimpleNamespace(match_info={"id": job_id})
            await self.studio.cancel(query)
            self.assertEqual(json.loads((await self.studio.job(query)).text)["state"], "cancelled")
            await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 1)
            self.assertNotIn(job_id, self.studio.tasks)
            self.studio.interrupt.assert_not_called()

    async def test_deleted_video_no_longer_returns_a_completed_job(self):
        job_id = "f" * 32
        path = self.studio.outputs / "video" / f"Video_relay2_{job_id}.mp4"
        path.parent.mkdir(parents=True)
        path.touch()
        path.with_suffix(".json").write_text("{}")
        self.studio.jobs[job_id] = {"state": "complete"}
        request = SimpleNamespace(match_info={"name": path.name, "id": job_id})
        with patch.object(Path, "unlink", side_effect=PermissionError):
            with self.assertRaises(web.HTTPConflict):
                await self.studio.delete_result(request)
        self.assertIn(job_id, self.studio.jobs)
        self.assertEqual((await self.studio.delete_result(request)).status, 204)
        self.assertFalse(path.exists() or path.with_suffix(".json").exists())
        with self.assertRaises(web.HTTPNotFound):
            await self.studio.job(request)

    async def test_overlapping_uploads_share_space_and_release_it_on_disconnect(self):
        started = asyncio.Event()
        release = asyncio.Event()

        async def hold_stream(_):
            yield b"1234"
            started.set()
            await release.wait()
            raise ConnectionResetError()

        async def send_stream(_):
            yield b"abc"

        def request(size, stream):
            return SimpleNamespace(query={"name": "clip.mp4"}, content_length=size,
                                   content=SimpleNamespace(iter_chunked=stream))

        def disk_usage(_):
            used = sum(p.stat().st_size for p in self.inputs.iterdir())
            return SimpleNamespace(free=video.HEADROOM + 10 - used)

        with patch.object(video.shutil, "disk_usage", disk_usage), patch.object(video, "clip_info", return_value={}):
            first = asyncio.create_task(self.studio.upload(request(8, hold_stream)))
            try:
                await asyncio.wait_for(started.wait(), 2)
                for length in (3, None):
                    with self.assertRaises(web.HTTPInsufficientStorage):
                        await self.studio.upload(request(length, send_stream))
                self.assertEqual(len(list(self.inputs.iterdir())), 1)
            finally:
                release.set()
                with self.assertRaises(ConnectionResetError):
                    await first
            self.assertEqual(list(self.inputs.iterdir()), [])
            self.assertEqual(self.studio.reserved_upload_bytes, 0)
            self.assertEqual((await self.studio.upload(request(None, send_stream))).status, 200)

    async def test_status_matches_available_modes(self):
        self.studio.engine.side_effect = lambda _, path: {"node": {}} if "Relay" in path else {}
        with patch.object(video.shutil, "which", return_value="ffmpeg"):
            status = json.loads((await self.studio.status(None)).text)
            self.assertFalse(any(status["modes"].values()))
            self.assertIn("No video modes", status["message"])
            self.assertIn("models", status["reasons"]["relay2"])
            self.assertIn("extension", status["reasons"]["hdr"])
            with patch.object(self.studio.models, "missing", return_value=video.MODEL_ENTRIES[2:]):
                partial = json.loads((await self.studio.status(None)).text)
                self.assertEqual(partial["modes"], {"relay2": True, "relay4": False, "hdr": False})
                self.assertNotIn("relay2", partial["reasons"])
            self.studio.engine.side_effect = None
            self.studio.engine.return_value = {"node": {}}
            with patch.object(self.studio.models, "missing", return_value=[]):
                ready = json.loads((await self.studio.status(None)).text)
                self.assertTrue(all(ready["modes"].values()))
                self.assertFalse(ready["reasons"])
        with patch.object(video.shutil, "which", return_value=None):
            missing = json.loads((await self.studio.status(None)).text)
            self.assertFalse(any(missing["modes"].values()))
            self.assertTrue(all("FFmpeg" in reason for reason in missing["reasons"].values()))

    def test_hdr_graph_matches_gpu_frame_rate(self):
        self.assertTrue(video.hdr_unsupported([{"name": "cuda:0 NVIDIA GeForce GTX 1080", "type": "cuda"}]))
        self.assertFalse(video.hdr_unsupported([{"name": "cuda:0 NVIDIA GeForce RTX 5060 Ti", "type": "cuda"}]))
        for gpu, rate in [("RTX 3080 Ti", 1), ("RTX 4090", 2)]:
            preset = video.hdr_preset([{"name": "cuda:0 NVIDIA GeForce " + gpu, "type": "cuda"}])
            self.assertEqual(preset["fps_factor"], rate)
            graph = video.graph_for("source.mp4", "hdr", 0, 1, "segment", frames=24, fps_factor=rate)
            if rate == 1:
                self.assertFalse({"5", "6", "7", "11"} & graph.keys())
                self.assertEqual(graph["8"]["inputs"]["images"], ["4", 0])
                self.assertEqual(graph["9"]["inputs"]["fps"], ["3", 2])
            else:
                self.assertEqual(graph["11"]["inputs"]["image"], ["6", 0])
                self.assertEqual(graph["9"]["inputs"]["fps"], ["7", 0])

    async def test_unreadable_source_rejected_before_starting_a_job(self):
        source = "video_" + "b" * 32 + ".mp4"
        (self.inputs / source).touch()
        request = SimpleNamespace(match_info={"name": source}, query={"info": "1"},
                                  json=AsyncMock(return_value={"mode": "relay2", "source": source}))
        with patch.object(video.shutil, "which", return_value="ffmpeg"), \
                patch.object(self.studio.models, "missing", return_value=[]):
            for error, expected in ((ValueError(), web.HTTPBadRequest), (FileNotFoundError(), web.HTTPNotFound)):
                with patch.object(video, "clip_info", side_effect=error):
                    for handler in (self.studio.source, self.studio.submit):
                        with self.assertRaises(expected):
                            await handler(request)
        self.assertFalse(self.studio.jobs)

    def prepare_segment(self):
        ffmpeg = shutil.which("ffmpeg")
        clip = self.inputs / ("video_" + "a" * 32 + ".mp4")
        subprocess.run([ffmpeg, "-loglevel", "error", "-f", "lavfi", "-i", "color=s=32x32:r=2:d=3",
                        "-c:v", "mpeg4", str(clip)], check=True)
        # Supply one completed segment in place of a GPU render.
        async def engine(_, route, payload=None):
            if route == "/prompt":
                prefix = payload["prompt"]["10"]["inputs"]["filename_prefix"]
                part = self.studio.outputs / (prefix + ".mp4")
                shutil.copyfile(clip, part)
                self.studio.wait_for_part = AsyncMock(return_value={
                    "subfolder": str(part.parent.relative_to(self.studio.outputs)), "filename": part.name})
                return {"prompt_id": "segment"}
            self.fail(route)

        self.studio.engine = engine
        job = "c" * 32
        self.studio.jobs[job] = {"state": "queued", "cancel_requested": False}
        return job, clip, ffmpeg

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg needed for the export test")
    async def test_cancel_during_validation_does_not_publish_video_or_metadata(self):
        job, clip, ffmpeg = self.prepare_segment()
        to_thread = asyncio.to_thread

        async def cancel_after_probe(function, *args):
            result = await to_thread(function, *args)
            if function is video.video_asset:
                await self.studio.cancel(SimpleNamespace(match_info={"id": job}))
            return result

        with patch.object(asyncio, "to_thread", cancel_after_probe):
            await self.studio.run(None, job, clip, clip.name, "relay2", ffmpeg, 1)
        self.assertEqual(self.studio.jobs[job]["state"], "cancelled")
        self.assertFalse(list(self.studio.outputs.rglob("*.mp4")))
        self.assertFalse(list(self.studio.outputs.rglob("*.json")))

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg needed for the export test")
    async def test_cancel_during_final_mux_reaps_ffmpeg(self):
        job, clip, ffmpeg = self.prepare_segment()
        spawn = asyncio.create_subprocess_exec
        started = asyncio.Event()

        async def slow_mux(program, *args, **kwargs):
            process = await spawn(program, "-readrate", "0.1", *args, **kwargs)
            started.set()
            return process

        with patch.object(asyncio, "create_subprocess_exec", slow_mux):
            task = asyncio.create_task(self.studio.run(None, job, clip, clip.name, "relay2", ffmpeg, 1))
            try:
                await asyncio.wait_for(started.wait(), 5)
                process = self.studio.export_processes[job]
                self.assertIsNone(process.returncode)
                await self.studio.cancel(SimpleNamespace(match_info={"id": job}))
                await asyncio.wait_for(task, 5)
                self.assertIsNotNone(process.returncode)
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        self.assertEqual(self.studio.jobs[job]["state"], "cancelled")
        self.assertFalse(self.studio.export_processes)
        self.assertFalse(list(self.studio.outputs.rglob("*.mp4")))
