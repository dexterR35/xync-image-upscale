import asyncio
from contextlib import suppress
import errno
from functools import lru_cache
import io
import json
import logging
import re
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import av
from aiohttp import ClientError, web

from modelhub import HEADROOM, ModelHub


ROOT = Path(__file__).resolve().parent
VIDEO_SUFFIXES = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}
SOURCE_NAME = re.compile(r"video_[0-9a-f]{32}\.(mp4|mov|mkv|webm|m4v)")
RESULT_NAME = re.compile(r"Video_(relay2|relay4|hdr)_[0-9a-f]{32}\.mp4")
ACTIVE = {"queued", "preparing", "processing", "saving"}
HDR_GRAPH = json.loads((ROOT / "workflows/xync-video-hdr-api.json").read_text(encoding="utf-8"))
RTX_FRAME_MULTIPLIER = HDR_GRAPH["5"]["inputs"]["value"]
VIDEO_MODES = {
    "relay2": {"label": "RelayVSR 2×", "badge": "2×", "scale": 2, "fps_factor": 1,
               "detail": "Double the width and height"},
    "relay4": {"label": "RelayVSR 4×", "badge": "4×", "scale": 4, "fps_factor": 1,
               "detail": "Quadruple the width and height"},
    "hdr": {"label": "RTX Video Enhance: HDR", "badge": "HDR", "scale": HDR_GRAPH["4"]["inputs"]["resize_type.scale"],
            "fps_factor": RTX_FRAME_MULTIPLIER, "detail": "2× resolution, 2× FPS, 10-bit HLG"},
}
HISTORY_PAGE_SIZE = 24
RELAY_4X_SEED = 184958125111612
MODEL_ENTRIES = json.loads((ROOT / "video-models.json").read_text(encoding="utf-8"))
RELAY_FILES = {
    "relay2": tuple(Path(entry["path"]).name for entry in MODEL_ENTRIES[:2]),
    "relay4": tuple(Path(entry["path"]).name for entry in MODEL_ENTRIES[2:]),
}
HDR_TRANSFERS = {16, 18}  # SMPTE ST 2084 and ARIB STD-B67


def hdr_unsupported(devices):
    return any(device.get("type") == "cuda" and re.search(r"\bGTX\b", device.get("name", ""), re.I)
               for device in devices)


def hdr_preset(devices):
    gpu = next((device["name"] for device in devices if device.get("type") == "cuda"), "")
    preset = VIDEO_MODES["hdr"]
    if re.search(r"\bGeForce RTX [23]\d{3}\b", gpu, re.IGNORECASE):
        return {**preset, "fps_factor": 1, "detail": "2× resolution, source frame rate, 10-bit HLG"}
    return preset


def graph_for(source, mode, start, duration, prefix, frames=None, fps_factor=None):
    template = "hdr" if mode == "hdr" else "relayvsr"
    graph = json.loads((ROOT / f"workflows/xync-video-{template}-api.json").read_text(encoding="utf-8"))
    graph["1"]["inputs"]["file"] = source
    graph["2"]["inputs"].update(start_time=start, duration=duration)
    if mode in RELAY_FILES:
        diffusion, vae = RELAY_FILES[mode]
        graph["4"]["inputs"]["unet_name"] = diffusion
        graph["7"]["inputs"]["vae_name"] = vae
        if mode == "relay4":
            graph["6"]["inputs"]["seed"] = RELAY_4X_SEED
    elif fps_factor == 1:
        for node in ("5", "6", "7"):
            del graph[node]
        graph["8"]["inputs"]["images"] = ["4", 0]
        graph["9"]["inputs"]["fps"] = ["3", 2]
    elif duration and frames is not None:
        # Use the next segment's first frame to interpolate across the join, then drop that shared frame.
        graph["11"] = {"class_type": "ImageFromBatch", "inputs": {
            "image": ["6", 0], "batch_index": 0, "length": frames,
        }}
        graph["8"]["inputs"]["images"] = ["11", 0]
    graph["10"]["inputs"]["filename_prefix"] = prefix
    # Mux the original audio once after joining the encoded video parts.
    del graph["9"]["inputs"]["audio"]
    return graph


def clip_info(source):
    with av.open(str(source)) as clip:
        if not clip.streams.video:
            raise ValueError("This file has no video stream.")
        stream = clip.streams.video[0]
        if not stream.width or not stream.height:
            raise ValueError("This video has no readable frame dimensions.")
        duration = stream.duration * stream.time_base if stream.duration else (clip.duration or 0) / av.time_base
        return {
            "width": stream.width, "height": stream.height, "duration": float(duration),
            "fps": float(stream.average_rate or stream.guessed_rate or 0),
            "hdr": stream.codec_context.color_trc in HDR_TRANSFERS,
        }


async def source_info(path):
    try:
        return await asyncio.to_thread(clip_info, path)
    except (FileNotFoundError, PermissionError) as error:
        raise web.HTTPNotFound(text="The original clip is unavailable.") from error
    except (OSError, ValueError, av.FFmpegError) as error:
        raise web.HTTPBadRequest(text="The original clip could not be read. Upload it again.") from error


def source_file(directory, name):
    if not isinstance(name, str) or not SOURCE_NAME.fullmatch(name):
        return None
    path = directory / name
    return path if path.is_file() and path.resolve().parent == directory.resolve() else None


def video_asset(path, inputs, modified):
    preset = VIDEO_MODES[RESULT_NAME.fullmatch(path.name)[1]]
    url = "/video/results/" + path.name
    try:
        metadata = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        metadata = {}
    source = source_file(inputs, metadata.get("source")) if isinstance(metadata, dict) else None
    source_name = metadata.get("source_name") if source else None
    return {"name": path.name, "url": url, "thumbnail": f"{url}/thumbnail?v={modified}",
            "mode": preset["label"], "badge": preset["badge"], "date": modified // 1_000_000,
            "source": source.name if source else None, "source_name": source_name, **clip_info(path)}


def video_history(directory, inputs, offset):
    results = []
    for path in directory.glob("Video_*.mp4"):
        if RESULT_NAME.fullmatch(path.name) and not path.is_symlink() and path.is_file():
            try:
                results.append((path.stat().st_mtime_ns, path))
            except OSError:
                continue
    results.sort(reverse=True)
    items = []
    for modified, path in results[offset:offset + HISTORY_PAGE_SIZE]:
        try:
            items.append(video_asset(path, inputs, modified))
        except (OSError, ValueError, av.FFmpegError):
            continue
    end = offset + HISTORY_PAGE_SIZE
    return {"items": items, "next": end if end < len(results) else None}


@lru_cache(maxsize=128)
def video_thumbnail(path, modified):
    with av.open(str(path)) as clip:
        frame = next(clip.decode(video=0), None)
        if frame is None:
            raise ValueError("No readable frame.")
        scale = min(320 / max(frame.width, frame.height), 1)
        image = frame.reformat(width=max(1, round(frame.width * scale)),
                               height=max(1, round(frame.height * scale)), format="rgb24").to_image()
        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=83)
        return buffer.getvalue()


def plan_parts(source, mode, record, rate):
    preset = VIDEO_MODES[mode]
    factor = preset["scale"]
    with av.open(str(source)) as clip:
        stream = clip.streams.video[0]
        stream.thread_type = "AUTO"
        # Bound decoded pixel count, especially when 4× makes each frame sixteen times bigger.
        max_frames = max(1, min(90, 160_000_000 // (stream.width * stream.height * factor ** 2 * rate)))
        parts = []
        start = 0.0
        tick = float(stream.time_base)
        frames = 0
        last_time = 0.0
        for frame in clip.decode(stream):
            if record["cancel_requested"]:
                return []
            timestamp = frame.time
            if timestamp is None or timestamp < last_time:
                raise ValueError("This video has unsupported frame timestamps.")
            if frames and frames % max_frames == 0:
                if timestamp <= last_time:
                    raise ValueError("This video has duplicate frame timestamps at a processing boundary.")
                # ComfyUI floors trim boundaries to stream ticks. Keep this frame on the new side.
                boundary = timestamp + tick / 4
                overlap = tick if rate > 1 else 0
                parts.append((start, boundary - start + overlap, max_frames * rate))
                start = boundary
            last_time = timestamp
            frames += 1
        if not frames:
            raise ValueError("No readable frames were found.")
    remaining = frames - max_frames * len(parts)
    # Frame generation interpolates between source frames, so the final frame has no trailing pair.
    return parts + [(start, 0, (remaining - 1) * rate + 1)]


def encoded_part(path, expected_frames, mode):
    with av.open(str(path)) as clip:
        stream = clip.streams.video[0]
        if stream.frames != expected_frames:
            raise ValueError(f"Expected {expected_frames} frames in a segment and got {stream.frames}.")
        if mode == "hdr" and (stream.codec_context.color_trc != 18 or stream.codec_context.color_primaries != 9
                              or stream.format.components[0].bits != 10):
            raise ValueError("The engine did not encode 10-bit BT.2020 HLG HDR.")
        return float(stream.duration * stream.time_base)


class VideoStudio:
    def __init__(self, models, inputs, outputs, engine, interrupt):
        self.models = ModelHub(models, MODEL_ENTRIES)
        self.inputs = inputs
        self.outputs = outputs
        self.engine = engine
        self.interrupt = interrupt
        self.jobs = {}
        self.tasks = {}
        self.export_processes = {}
        self.reserved_upload_bytes = 0
        self.lock = asyncio.Lock()
        self.thumbnails = asyncio.Semaphore(2)

    def register(self, app):
        app.add_routes([
            web.post("/video/upload", self.upload),
            web.get("/video/status", self.status), web.post("/video/jobs", self.submit),
            web.get("/video/jobs/{id}", self.job), web.post("/video/jobs/{id}/cancel", self.cancel),
            web.get("/video/history", self.history),
            web.get("/video/sources/{name}", self.source),
            web.get("/video/results/{name}", self.result), web.delete("/video/results/{name}", self.delete_result),
            web.get("/video/results/{name}/thumbnail", self.thumbnail),
            web.get("/video/models", self.model_status), web.post("/video/models/download", self.download_models),
        ])
        app.on_cleanup.append(self.cleanup)

    def check_upload_space(self, extra_bytes):
        if shutil.disk_usage(self.inputs).free < HEADROOM + self.reserved_upload_bytes + extra_bytes:
            raise web.HTTPInsufficientStorage(text="Free disk space for the source and output videos.")

    async def upload(self, request):
        suffix = Path(request.query.get("name", "")).suffix.lower()
        if suffix not in VIDEO_SUFFIXES:
            raise web.HTTPUnsupportedMediaType(text="Choose an MP4, MOV, M4V, MKV or WebM video.")
        target = self.inputs / f"video_{uuid4().hex}{suffix}"
        complete = False
        # Reservations cover only bytes still to write. Checks and writes run on the
        # event loop without yielding, including for streams without Content-Length.
        remaining = request.content_length or 0
        self.check_upload_space(remaining)
        self.reserved_upload_bytes += remaining
        try:
            with target.open("xb") as file:
                async for data in request.content.iter_chunked(1024 * 1024):
                    covered = min(remaining, len(data))
                    self.check_upload_space(len(data) - covered)
                    file.write(data)
                    file.flush()
                    remaining -= covered
                    self.reserved_upload_bytes -= covered
            info = await asyncio.to_thread(clip_info, target)
            complete = True
        except (ValueError, av.FFmpegError) as error:
            raise web.HTTPBadRequest(text="The uploaded file could not be read as video.") from error
        except OSError as error:
            if error.errno == errno.ENOSPC:
                raise web.HTTPInsufficientStorage(text="Free disk space for the source and output videos.") from error
            raise
        finally:
            self.reserved_upload_bytes -= remaining
            if not complete:
                target.unlink(missing_ok=True)
        return web.json_response({"source": target.name, **info})

    async def status(self, request):
        missing = {Path(entry["path"]).name for entry in self.models.missing()}
        ffmpeg = shutil.which("ffmpeg")
        try:
            relay, hdr, stats = await asyncio.gather(self.engine(request, "/object_info/RelayVSRConditioning"),
                                                     self.engine(request, "/object_info/RTXTrueHDR"),
                                                     self.engine(request, "/system_stats"))
        except (ClientError, TimeoutError, web.HTTPBadRequest):
            return web.json_response({"message": "Starting video engine…", "modes": {}, "presets": VIDEO_MODES})
        reasons = {}
        for mode, files in RELAY_FILES.items():
            needs = []
            if not relay:
                needs.append("the ComfyUI RelayVSR node")
            if missing.intersection(files):
                needs.append(f"the {VIDEO_MODES[mode]['label']} models")
            if needs:
                reasons[mode] = "Missing " + " and ".join(needs) + "."
        if hdr_unsupported(stats.get("devices", [])):
            reasons["hdr"] = "HDR video enhancement requires an NVIDIA RTX GPU."
        elif not hdr:
            reasons["hdr"] = "Missing the NVIDIA RTX HDR extension."
        if not ffmpeg:
            for mode in VIDEO_MODES:
                reasons[mode] = ("FFmpeg is missing from PATH. " + reasons.get(mode, "")).rstrip()
        modes = {mode: mode not in reasons for mode in VIDEO_MODES}
        message = ("All video modes available" if all(modes.values()) else
                   "Some video modes available" if any(modes.values()) else "No video modes available")
        presets = {**VIDEO_MODES, "hdr": hdr_preset(stats.get("devices", []))}
        return web.json_response({"message": message, "modes": modes, "reasons": reasons, "presets": presets})

    async def model_status(self, request):
        return web.json_response(self.models.status())

    async def download_models(self, request):
        if request.remote not in ("127.0.0.1", "::1"):
            raise web.HTTPForbidden(text="Only the server PC can download models.")
        self.models.start()
        return web.json_response(self.models.status())

    async def submit(self, request):
        try:
            data = await request.json()
        except (ValueError, UnicodeError) as error:
            raise web.HTTPBadRequest(text="Invalid video settings.") from error
        source = data.get("source") if isinstance(data, dict) else None
        mode = data.get("mode") if isinstance(data, dict) else None
        if not isinstance(mode, str) or mode not in VIDEO_MODES:
            raise web.HTTPBadRequest(text="Choose a source video and processing mode.")
        path = source_file(self.inputs, source)
        if path is None:
            raise web.HTTPNotFound(text="Upload the source video first.")
        name = data.get("source_name", "")
        if not isinstance(name, str):
            raise web.HTTPBadRequest(text="Invalid source name.")
        name = "".join(character for character in name[:255] if character.isprintable())
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise web.HTTPServiceUnavailable(text="FFmpeg is missing from PATH.")
        if any(Path(entry["path"]).name in RELAY_FILES.get(mode, ()) for entry in self.models.missing()):
            raise web.HTTPServiceUnavailable(text="Download the RelayVSR models first.")
        try:
            node = "RTXTrueHDR" if mode == "hdr" else "RelayVSRConditioning"
            if not await self.engine(request, f"/object_info/{node}"):
                raise web.HTTPServiceUnavailable(text="The ComfyUI video node is missing. See comfy.log.")
            fps_factor = VIDEO_MODES[mode]["fps_factor"]
            if mode == "hdr":
                stats = await self.engine(request, "/system_stats")
                if hdr_unsupported(stats["devices"]):
                    raise web.HTTPServiceUnavailable(text="HDR video enhancement requires an NVIDIA RTX GPU.")
                fps_factor = hdr_preset(stats["devices"])["fps_factor"]
        except (ClientError, TimeoutError) as error:
            raise web.HTTPServiceUnavailable(text="ComfyUI is still starting. See comfy.log.") from error
        info = await source_info(path)
        if info["hdr"]:
            raise web.HTTPBadRequest(text="These video modes expect an SDR source.")
        job_id = uuid4().hex
        record = {"state": "queued", "cancel_requested": False, "done": 0, "total": 0}
        self.jobs[job_id] = record
        task = asyncio.create_task(self.run(request, job_id, path, name, mode, ffmpeg, fps_factor))
        self.tasks[job_id] = task
        task.add_done_callback(lambda _: self.tasks.pop(job_id, None))
        return web.json_response({"id": job_id}, status=202)

    async def job(self, request):
        job_id = request.match_info["id"]
        record = self.jobs.get(job_id)
        if record is None:
            # Completed results remain available after restarting the app.
            if re.fullmatch(r"[0-9a-f]{32}", job_id):
                for mode in VIDEO_MODES:
                    path = self.outputs / "video" / f"Video_{mode}_{job_id}.mp4"
                    if path.is_file() and not path.is_symlink():
                        try:
                            asset = await asyncio.to_thread(video_asset, path, self.inputs, path.stat().st_mtime_ns)
                        except (OSError, ValueError, av.FFmpegError):
                            continue
                        return web.json_response({"state": "complete", "url": asset["url"], "asset": asset})
            raise web.HTTPNotFound(text="This video job is no longer available.")
        return web.json_response(record)

    async def cancel(self, request):
        job_id = request.match_info["id"]
        record = self.jobs.get(job_id)
        if record is None:
            raise web.HTTPNotFound()
        if record["state"] in ACTIVE:
            record["cancel_requested"] = True
            if record["state"] == "queued":
                # Don't wait for the previous full clip to finish to release this job.
                record["state"] = "cancelled"
                if task := self.tasks.get(job_id):
                    task.cancel()
            process = self.export_processes.get(job_id)
            if process is not None:
                self.stop_export(process)
        return web.json_response(record)

    @staticmethod
    def stop_export(process):
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()

    async def history(self, request):
        try:
            offset = max(0, int(request.query.get("offset", "0")))
        except ValueError as error:
            raise web.HTTPBadRequest(text="Invalid History offset.") from error
        return web.json_response(await asyncio.to_thread(video_history, self.outputs / "video", self.inputs, offset))

    async def source(self, request):
        path = source_file(self.inputs, request.match_info["name"])
        if path is None:
            raise web.HTTPNotFound(text="The original clip is unavailable.")
        if "info" in request.query:
            info = await source_info(path)
            return web.json_response({"source": path.name, **info})
        return web.FileResponse(path)

    def result_path(self, request):
        name = request.match_info["name"]
        directory = self.outputs / "video"
        path = directory / name
        if not RESULT_NAME.fullmatch(name) or not path.is_file() or path.resolve().parent != directory.resolve():
            raise web.HTTPNotFound()
        return path

    async def result(self, request):
        path = self.result_path(request)
        headers = {"Content-Disposition": f'attachment; filename="{path.name}"'} if "download" in request.query else {}
        return web.FileResponse(path, headers=headers)

    async def delete_result(self, request):
        path = self.result_path(request)
        try:
            path.unlink(missing_ok=True)
        except OSError as error:
            raise web.HTTPConflict(text="The video is in use. Try again in a moment.") from error
        self.jobs.pop(path.stem.rsplit("_", 1)[1], None)
        try:
            path.with_suffix(".json").unlink(missing_ok=True)
        except OSError:
            logging.warning("Could not remove metadata for deleted video %s", path.name)
        return web.Response(status=204)

    async def thumbnail(self, request):
        path = self.result_path(request)
        try:
            async with self.thumbnails:
                image = await asyncio.to_thread(video_thumbnail, path, path.stat().st_mtime_ns)
        except (OSError, av.FFmpegError, ValueError) as error:
            raise web.HTTPNotFound(text="Video preview unavailable.") from error
        return web.Response(body=image, content_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})

    async def cleanup(self, app):
        for job_id, task in self.tasks.items():
            # Signal plan_parts too, since cancelling to_thread does not stop its decoder.
            record = self.jobs.get(job_id)
            if record and record["state"] in ACTIVE:
                record["cancel_requested"] = True
            task.cancel()
        await asyncio.gather(*self.tasks.values(), return_exceptions=True)

    async def wait_for_part(self, request, prompt_id, record):
        interrupted = False
        missing_polls = 0
        while True:
            if record["cancel_requested"] and not interrupted:
                await self.interrupt(request, prompt_id)
                interrupted = True
            entry = (await self.engine(request, f"/history/{prompt_id}")).get(prompt_id)
            if entry is not None:
                if interrupted:
                    return None
                status = entry["status"]
                if status.get("status_str") != "success":
                    error = next((data.get("exception_message", "") for event, data in status.get("messages", [])
                                  if event == "execution_error"), "")
                    if "out of memory" in error.lower():
                        raise ValueError("The video job ran out of graphics memory. Try RelayVSR 2× or a smaller source size.")
                    raise RuntimeError(error or "ComfyUI did not complete the video segment.")
                return entry["outputs"]["10"]["images"][0]
            queue = await self.engine(request, "/queue")
            active = any(item[1] == prompt_id for key in ("queue_running", "queue_pending") for item in queue[key])
            if not active and interrupted:
                return None
            missing_polls = 0 if active else missing_polls + 1
            if missing_polls >= 8:
                raise RuntimeError("The segment disappeared from ComfyUI's queue.")
            await asyncio.sleep(1)

    async def run(self, request, job_id, source, source_name, mode, ffmpeg, fps_factor):
        record = self.jobs[job_id]
        try:
            async with self.lock:
                if record["cancel_requested"]:
                    return
                record["state"] = "preparing"
                parts = await asyncio.to_thread(plan_parts, source, mode, record, fps_factor)
                if record["cancel_requested"]:
                    return
                record.update(state="processing", total=len(parts))
                work = self.outputs / ".video-work"
                work.mkdir(parents=True, exist_ok=True)
                with TemporaryDirectory(prefix=f"{job_id}-", dir=work) as temporary:
                    folder = Path(temporary).resolve()
                    manifest = ["ffconcat version 1.0"]
                    for index, (start, duration, frames) in enumerate(parts):
                        if record["cancel_requested"]:
                            return
                        prefix = (folder.relative_to(self.outputs.resolve()) / f"part_{index:05}").as_posix()
                        graph = graph_for(source.name, mode, start, duration, prefix, frames, fps_factor)
                        response = await self.engine(request, "/prompt", {"prompt": graph})
                        saved = await self.wait_for_part(request, response["prompt_id"], record)
                        if saved is None or record["cancel_requested"]:
                            return
                        path = (self.outputs / saved["subfolder"] / saved["filename"]).resolve()
                        if path.parent != folder or path.suffix != ".mp4":
                            raise RuntimeError("ComfyUI returned an unexpected video path.")
                        seconds = await asyncio.to_thread(encoded_part, path, frames, mode)
                        if record["cancel_requested"]:
                            return
                        manifest.extend([f"file '{path.name}'", f"duration {seconds:.9f}"])
                        record["done"] = index + 1
                    record["state"] = "saving"
                    cut_list = folder / "join.ffconcat"
                    cut_list.write_text("\n".join(manifest) + "\n", encoding="ascii")
                    destination = self.outputs / "video" / f"Video_{mode}_{job_id}.mp4"
                    combined = folder / destination.name
                    process = await asyncio.create_subprocess_exec(
                        ffmpeg, "-nostdin", "-v", "error", "-f", "concat", "-safe", "1", "-i", str(cut_list),
                        "-i", str(source), "-map", "0:v:0", "-map", "1:a?", "-c:v", "copy", "-c:a", "aac",
                        "-b:a", "192k", "-movflags", "+faststart", str(combined),
                        stdout=subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                    self.export_processes[job_id] = process
                    try:
                        # A cancel request can arrive while the child is starting.
                        if record["cancel_requested"]:
                            self.stop_export(process)
                        _, errors = await process.communicate()
                    finally:
                        self.export_processes.pop(job_id, None)
                        self.stop_export(process)
                        await process.wait()
                    if record["cancel_requested"]:
                        return
                    if process.returncode:
                        raise RuntimeError(errors.decode(errors="replace").strip())
                    await asyncio.to_thread(encoded_part, combined, sum(part[2] for part in parts), mode)
                    if record["cancel_requested"]:
                        return
                    metadata = combined.with_suffix(".json")
                    metadata.write_text(json.dumps({"source": source.name, "source_name": source_name}), encoding="utf-8")
                    asset = await asyncio.to_thread(video_asset, combined, self.inputs, combined.stat().st_mtime_ns)
                    if record["cancel_requested"]:
                        return
                    # Publish the MP4 last so History never sees a result without its source metadata.
                    destination.parent.mkdir(exist_ok=True)
                    sidecar = destination.with_suffix(".json")
                    metadata.replace(sidecar)
                    try:
                        combined.replace(destination)
                    except OSError:
                        sidecar.unlink(missing_ok=True)
                        raise
                    record.update(state="complete", url=asset["url"], asset=asset)
        except Exception as error:
            logging.exception("Video job %s failed", job_id)
            message = str(error) if isinstance(error, ValueError) else "Video processing failed. See the app and ComfyUI logs."
            record.update(state="failed", message=message)
        finally:
            if record["cancel_requested"] and record["state"] != "complete":
                record["state"] = "cancelled"
