"""Local image service for the Mac beta. The window owns the server lifetime."""
import asyncio
import io
import json
import logging
import re
import sqlite3
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from aiohttp import web
from PIL import Image, ImageCms, ImageOps

from photo_edits import grayscale_16bit


MAX_UPLOAD = 30_000_000
MASK_BYTES = 4 * 1024 * 1024
MASK_EDGE = 1536
SOURCE_PIXELS = 16_000_000
RESULT_PIXELS = 64_000_000
MAX_SIDE = 25_000
MAX_QUEUE = 32
PAGE = 24
FORMATS = ("PNG", "JPEG", "WEBP", "BMP", "AVIF")
SOURCE = re.compile(r"[0-9a-f]{32}\.png")
MASK = re.compile(r"protect_[0-9a-f]{32}\.png")
RESULT = re.compile(r"Upscale_[0-9a-f]{32}\.png")
DEBLUR_MODES = ("auto", "defocus", "global_motion", "local_motion", "synth_global_motion", "low_light")
UPSCALE_SETTINGS = ("checkpoint", "creativity", "chroma_denoise", "mask", "creativity_protect",
                    "feather_px", "deblur_order", "deblur_mode")


def _client(request):
    key = request.headers.get("X-Xync-Client", "")
    if not re.fullmatch(r"[a-f0-9]{32}", key):
        raise web.HTTPBadRequest(text="Missing or invalid queue key.")
    return key


def _file(folder, name, pattern):
    if not isinstance(name, str) or not pattern.fullmatch(name):
        raise web.HTTPNotFound()
    path = folder / name
    if path.is_symlink() or not path.is_file():
        raise web.HTTPNotFound(text="This image is no longer available.")
    return path


def _normalize(data, path):
    """Apply orientation once and keep private photo metadata out of the result."""
    try:
        with Image.open(io.BytesIO(data), formats=FORMATS) as image:
            if max(image.size) >= MAX_SIDE or image.width * image.height > SOURCE_PIXELS:
                raise web.HTTPBadRequest(text="Use a source up to 16 MP and under 25,000 pixels per side.")
            if getattr(image, "is_animated", False):
                raise web.HTTPBadRequest(text="Choose a still image.")
            pixels = ImageOps.exif_transpose(image)
            profile = pixels.info.get("icc_profile")
            alpha = None
            if pixels.mode == "I;16":
                pixels, alpha = grayscale_16bit(pixels)
            elif "transparency" in pixels.info or pixels.mode == "P":
                pixels = pixels.convert("RGBA" if "transparency" in pixels.info else "RGB")
            mode = "RGBA" if "A" in pixels.getbands() else "RGB"
            if profile:
                try:
                    pixels = ImageCms.profileToProfile(
                        pixels, io.BytesIO(profile), ImageCms.createProfile("sRGB"), outputMode=mode)
                except (ImageCms.PyCMSError, OSError, TypeError, ValueError):
                    pass  # Fall back to the decoded pixels for a damaged profile.
            if pixels.mode != mode:
                pixels = pixels.convert(mode)
            if alpha is not None:
                pixels.putalpha(alpha)
            pixels.info.clear()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
        raise web.HTTPBadRequest(text="Choose a valid PNG, JPEG, WebP, BMP or AVIF image.") from error
    try:
        pixels.save(path, format="PNG", compress_level=2)
    except OSError as error:
        path.unlink(missing_ok=True)
        raise web.HTTPInsufficientStorage(text="Could not save your input. Check free disk space.") from error


def _save_mask(data, path):
    # The brush paints in RGBA. Only its coverage goes into the model, never the display colour.
    try:
        with Image.open(io.BytesIO(data), formats=("PNG",)) as image:
            if image.mode != "RGBA" or max(image.size) > MASK_EDGE or image.is_animated:
                raise web.HTTPBadRequest(text="Invalid protection mask.")
            alpha = image.getchannel("A")
            if not alpha.getbbox():
                raise web.HTTPBadRequest(text="Paint a protection mask first.")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise web.HTTPBadRequest(text="The protection mask could not be read.")
    try:
        alpha.save(path)
    except OSError:
        path.unlink(missing_ok=True)
        raise web.HTTPInsufficientStorage(text="Could not save your protection mask.")


def _mask_preview(path):
    with Image.open(path, formats=("PNG",)) as alpha:
        brush = Image.new("RGBA", alpha.size, "#ff51b8")
        brush.putalpha(alpha)
        data = io.BytesIO()
        brush.save(data, format="PNG")
        return data.getvalue()


def _settings(options, folder, size, deblur_available):
    def integer(key, default, limit):
        n = options.get(key, default)
        if type(n) is not int or not 0 <= n <= limit:
            raise web.HTTPBadRequest(text=f"Invalid {key.replace('_', ' ')}.")
        return n

    if options.keys() - {"image", "source_name", "notes", "factor", *UPSCALE_SETTINGS}:
        raise web.HTTPBadRequest(text="Unsupported image settings.")
    if options.get("checkpoint", "bf16") != "bf16":
        raise web.HTTPBadRequest(text="This Mac version requires the Kandinsky BF16 checkpoint.")
    chroma = options.get("chroma_denoise", False)
    if type(chroma) is not bool:
        raise web.HTTPBadRequest(text="Invalid color denoise option.")
    settings = {"checkpoint": "bf16", "creativity": integer("creativity", 4, 8), "chroma_denoise": chroma}
    if "mask" in options:
        path = _file(folder, options["mask"], MASK)
        try:
            with Image.open(path, formats=("PNG",)) as alpha:
                scale = max(alpha.size) / max(size)
                if (alpha.mode != "L" or max(alpha.size) > MASK_EDGE
                        or any(abs(actual - source * scale) > 1 for actual, source in zip(alpha.size, size))):
                    raise web.HTTPBadRequest(text="The mask must match the source image shape.")
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            raise web.HTTPBadRequest(text="The protection mask could not be read.")
        settings.update(mask=path.name, creativity_protect=integer("creativity_protect", 2, 8),
                        feather_px=integer("feather_px", 24, 128))
    elif "creativity_protect" in options or "feather_px" in options:
        raise web.HTTPBadRequest(text="Paint a protection mask first.")
    order, mode = options.get("deblur_order", "off"), options.get("deblur_mode", "auto")
    if order not in ("off", "before", "after") or mode not in DEBLUR_MODES or (
            order == "off" and "deblur_mode" in options):
        raise web.HTTPBadRequest(text="Invalid deblur settings.")
    if order != "off":
        if not deblur_available:
            raise web.HTTPServiceUnavailable(text="Download DeMoE under Deblur with upscale first.")
        settings.update(deblur_order=order, deblur_mode=mode)
    return settings


def _check_output(path, width, height):
    with Image.open(path, formats=("PNG",)) as image:
        if image.size != (width, height):
            raise RuntimeError("The engine returned an unexpected image size.")
        image.verify()


def _preview(path, thumbnail, region, width):
    try:
        with Image.open(path, formats=("PNG",)) as image:
            if image.width * image.height > RESULT_PIXELS:
                raise web.HTTPBadRequest(text="Image exceeds the preview limit.")
            if region is not None:
                x, y, w, h = map(int, region.split(","))
                if not w or not h or x + w > image.width or y + h > image.height:
                    raise web.HTTPBadRequest(text="The detail area is outside the image.")
                pixels = image.crop((x, y, x + w, y + h))
                if width and int(width) < w:
                    pixels = pixels.resize((int(width), max(1, round(h * int(width) / w))), Image.Resampling.LANCZOS)
            else:
                side = 256 if thumbnail else 3072
                image.thumbnail((side, side), Image.Resampling.LANCZOS)
                pixels = image
            data = io.BytesIO()
            pixels.save(data, format="PNG", compress_level=2)
            return data.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError) as error:
        raise web.HTTPNotFound(text="Could not read the image preview.") from error


@dataclass
class Job:
    owner: str
    data: dict

    @property
    def active(self):
        return self.data["state"] in ("queued", "running")


class Studio:
    def __init__(self, root, engine):
        self.engine = engine
        self.root = root
        self.inputs = root / "input"
        self.outputs = root / "output"
        self.jobs = {}
        self.worker = None
        self.closing = False
        self.updating = False
        self.active_requests = set()
        self.decode = asyncio.Semaphore(2)
        self.session_sources = set()

    async def lifetime(self, app):
        for folder in (self.inputs, self.outputs):
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.root / "history.sqlite3")
        try:
            with self.db:
                self.db.execute("""CREATE TABLE IF NOT EXISTS history (
                    name TEXT PRIMARY KEY, source TEXT NOT NULL, metadata TEXT NOT NULL)""")
                self.db.execute("CREATE INDEX IF NOT EXISTS by_source ON history(source)")
            yield
        finally:
            self.closing = True
            if self.worker:
                self.worker.cancel()
                await asyncio.gather(self.worker, return_exceptions=True)
            # Retain originals needed by saved comparisons, including across launches.
            for name in self.session_sources:
                self.remove_unused_source(name)
            self.db.close()

    def remove_unused_source(self, name):
        if SOURCE.fullmatch(name) and not self.db.execute(
                "SELECT 1 FROM history WHERE source = ? LIMIT 1", (name,)).fetchone():
            (self.inputs / name).unlink(missing_ok=True)
        if MASK.fullmatch(name) and not self.db.execute(
                "SELECT 1 FROM history WHERE json_extract(metadata, '$.mask') = ? LIMIT 1", (name,)).fetchone():
            (self.inputs / name).unlink(missing_ok=True)

    @web.middleware
    async def track(self, request, handler):
        writing = request.method not in ("GET", "HEAD") or "download" in request.query
        if writing and request.path not in ("/update/prepare", "/update/release"):
            if self.updating:
                raise web.HTTPConflict(text="Xync is preparing an update. Try again after it restarts.")
            # Include aiohttp's response streaming, not just the handler.
            task = asyncio.current_task()
            self.active_requests.add(task)
            task.add_done_callback(self.active_requests.discard)
        return await handler(request)

    async def prepare_update(self, request):
        # Checking and reserving must happen in one event-loop turn.
        if (self.updating or self.closing or self.active_requests or self.worker is not None or self.engine.downloading
                or any(job.active for job in self.jobs.values())):
            return web.json_response({"ready": False}, status=409)
        self.updating = True
        return web.json_response({"ready": True})

    async def release_update(self, request):
        self.updating = False
        return web.json_response({"released": True})

    async def status(self, request):
        return web.json_response({"ready": self.engine.ready, "message": self.engine.message,
                                  "int8": False, "deblur_available": self.engine.deblur_available})

    async def models(self, request):
        deblur = request.path.startswith("/deblur-model")
        if request.method == "POST":
            if deblur and request.headers.get("X-Xync-DeMoE-Use") != "noncommercial":
                raise web.HTTPBadRequest(text="Confirm non-commercial use before downloading DeMoE.")
            status = self.engine.request_download(deblur=deblur)
        else:
            status = self.engine.models(deblur=deblur)
        return web.json_response(status)

    async def upload_mask(self, request):
        if not 0 < (request.content_length or 0) <= MASK_BYTES:
            raise web.HTTPBadRequest(text="Protection mask is missing or too large.")
        name = f"protect_{uuid.uuid4().hex}.png"
        async with self.decode:
            await asyncio.to_thread(_save_mask, await request.read(), self.inputs / name)
        self.session_sources.add(name)
        return web.json_response({"mask": name})

    async def upload(self, request):
        if request.content_length is not None and request.content_length >= MAX_UPLOAD:
            raise web.HTTPRequestEntityTooLarge(max_size=MAX_UPLOAD, actual_size=request.content_length)
        async with self.decode:
            data = await request.read()
            if len(data) >= MAX_UPLOAD:
                raise web.HTTPRequestEntityTooLarge(max_size=MAX_UPLOAD, actual_size=len(data))
            name = uuid.uuid4().hex + ".png"
            await asyncio.to_thread(_normalize, data, self.inputs / name)
        self.session_sources.add(name)
        return web.json_response({"image": name})

    async def submit(self, request):
        owner = _client(request)
        if not self.engine.ready:
            raise web.HTTPServiceUnavailable(text=self.engine.message)
        if request.content_type != "application/json" or not 0 < (request.content_length or 0) <= 16_384:
            raise web.HTTPBadRequest(text="Expected JSON settings.")
        try:
            options = await request.json()
        except (ValueError, RecursionError):
            raise web.HTTPBadRequest(text="Invalid settings.")
        if not isinstance(options, dict) or options.get("factor") not in ("1", "2", "4"):
            raise web.HTTPBadRequest(text="Choose 1×, 2× or 4×.")
        factor = options["factor"]
        name, notes = options.get("source_name", ""), options.get("notes", "")
        if not isinstance(name, str) or len(name) > 255 or not isinstance(notes, str) or len(notes) > 1000:
            raise web.HTTPBadRequest(text="Invalid source name or notes.")
        source = _file(self.inputs, options.get("image"), SOURCE)
        with Image.open(source, formats=("PNG",)) as image:
            w, h = image.size
        settings = _settings(options, self.inputs, (w, h), self.engine.deblur_available)
        if max(w, h) * int(factor) >= MAX_SIDE or w * h * int(factor)**2 > RESULT_PIXELS:
            raise web.HTTPBadRequest(text="Choose a smaller scale. Results can be up to 64 MP and under 25,000 pixels per side.")
        if len(self.jobs) >= MAX_QUEUE:
            oldest = next((key for key, job in self.jobs.items() if not job.active), None)
            if oldest is None:
                raise web.HTTPTooManyRequests(text="The queue is full. Wait for a job to finish.")
            del self.jobs[oldest]
        key = uuid.uuid4().hex
        self.session_sources.add(source.name)
        if "mask" in settings:
            self.session_sources.add(settings["mask"])
        self.jobs[key] = Job(owner, {
            **settings,
            "id": key, "image": source.name, "factor": factor, "source_size": [w, h],
            "source_name": "".join(ch for ch in name if ch.isprintable()).strip() or "Image",
            "notes": notes.strip(), "state": "queued", "cancel_requested": False,
            "created": time.time_ns() // 1_000_000, "started": None,
        })
        self.start_next()
        return web.json_response({"id": key})

    def start_next(self):
        # A single inference process owns GPU memory. Cancelled processes must
        # finish releasing it before we start the next job.
        if self.worker or self.closing:
            return
        for job in self.jobs.values():
            if job.data["state"] == "queued":
                job.data.update(state="running", started=time.time_ns() // 1_000_000)
                self.worker = asyncio.create_task(self.render(job.data))
                self.worker.add_done_callback(lambda task: self.finished(task, job))
                return

    def finished(self, task, job):
        # Also handles a cancellation delivered before render() first ran.
        if task.cancelled():
            job.data.update(state="cancelled", cancel_requested=False)
        elif error := task.exception():
            logging.error("Upscale failed", exc_info=error)
            message = str(error) if isinstance(error, RuntimeError) else "Could not save the image. Check disk space and try again."
            job.data.update(state="failed", message=message, cancel_requested=False)
        self.worker = None
        self.start_next()

    async def render(self, data):
        def progress(value):
            if data["state"] == "running":
                data["progress"] = min(99, max(0, int(value)))

        source = self.inputs / data["image"]
        result = self.outputs / f"Upscale_{data['id']}.png"
        temp = self.outputs / f".{data['id']}.png"
        width, height = (n * int(data["factor"]) for n in data["source_size"])
        try:
            settings = {key: data[key] for key in UPSCALE_SETTINGS if key in data}
            params = {key: value for key, value in settings.items() if key != "checkpoint"}
            if "mask" in params:
                params["mask"] = _file(self.inputs, params["mask"], MASK)
            await self.engine.run(source, temp, int(data["factor"]), progress, **params)
            await asyncio.to_thread(_check_output, temp, width, height)
            if self.closing or data["cancel_requested"]:
                raise asyncio.CancelledError
            item = {key: data[key] for key in ("source_name", "source_size", "notes", "factor")}
            item.update(settings)
            item.update(name=result.name, kind="upscale", width=width, height=height,
                        source=source.name, url="/library/" + result.name)
            temp.replace(result)
            try:
                with self.db:
                    self.db.execute("INSERT INTO history VALUES (?, ?, ?)", (result.name, source.name, json.dumps(item)))
            except sqlite3.Error:
                result.unlink(missing_ok=True)
                raise
            data.update(item, state="complete", progress=100)
        finally:
            temp.unlink(missing_ok=True)

    def job(self, request):
        owner = _client(request)
        job = self.jobs.get(request.match_info["id"])
        if not job or job.owner != owner:
            raise web.HTTPNotFound(text="This job is no longer in the queue.")
        return job

    def snapshot(self):
        ahead = 0
        for job in self.jobs.values():
            if job.active:
                job.data["ahead"] = ahead
                ahead += 1

    async def queue(self, request):
        owner = _client(request)
        self.snapshot()
        ordered = [job.data for job in self.jobs.values() if job.owner == owner]
        return web.json_response({"jobs": ordered[::-1]})

    async def inspect_job(self, request):
        self.snapshot()
        return web.json_response(self.job(request).data)

    async def cancel(self, request):
        data = self.job(request).data
        if data["state"] == "queued":
            data["state"] = "cancelled"
        elif data["state"] == "running" and not data["cancel_requested"]:
            data["cancel_requested"] = True
            self.worker.cancel()
        return web.json_response(data)

    async def dismiss(self, request):
        job = self.job(request)
        if job.active:
            raise web.HTTPConflict(text="Cancel the upscale before dismissing it.")
        del self.jobs[job.data["id"]]
        return web.json_response({"dismissed": True})

    async def queue_source(self, request):
        data = self.job(request).data
        if request.match_info["kind"] == "mask":
            return await self.serve_mask(data.get("mask"))
        path = _file(self.inputs, data["image"], SOURCE)
        return await self.serve_image(request, path)

    async def serve_mask(self, name):
        path = _file(self.inputs, name, MASK)
        async with self.decode:
            data = await asyncio.to_thread(_mask_preview, path)
        return web.Response(body=data, content_type="image/png")

    async def library(self, request):
        offset = request.query.get("offset", "0")
        if not re.fullmatch(r"[0-9]{1,8}", offset):
            raise web.HTTPBadRequest(text="Invalid history page.")
        # Users can open the output folder in Finder and move a result elsewhere.
        # Skip missing files while preserving the database offset for the next page.
        rows = self.db.execute("SELECT name, metadata FROM history ORDER BY rowid DESC LIMIT -1 OFFSET ?",
                               (int(offset),))
        items = []
        for index, (name, metadata) in enumerate(rows, start=int(offset)):
            try:
                _file(self.outputs, name, RESULT)
            except web.HTTPNotFound:
                continue
            if len(items) == PAGE:
                return web.json_response({"items": items, "next": index})
            items.append(json.loads(metadata))
        return web.json_response({"items": items, "next": None})

    async def asset(self, request):
        name = request.match_info["name"]
        row = self.db.execute("SELECT source, metadata FROM history WHERE name = ?", (name,)).fetchone()
        if not row:
            raise web.HTTPNotFound()
        if request.method == "DELETE":
            path = _file(self.outputs, name, RESULT)
            with self.db:
                self.db.execute("DELETE FROM history WHERE name = ?", (name,))
                path.unlink()
            for key, job in list(self.jobs.items()):
                if job.data.get("name") == name:
                    del self.jobs[key]
            for key, filename in (("image", row[0]), ("mask", json.loads(row[1]).get("mask"))):
                if filename and not any(job.data.get(key) == filename for job in self.jobs.values()):
                    self.remove_unused_source(filename)
            return web.json_response({"deleted": True})
        if request.match_info.get("kind") == "mask":
            return await self.serve_mask(json.loads(row[1]).get("mask"))
        if request.match_info.get("kind", "").startswith("source"):
            path = _file(self.inputs, row[0], SOURCE)
        else:
            path = _file(self.outputs, name, RESULT)
        return await self.serve_image(request, path)

    async def serve_image(self, request, path):
        kind = request.match_info.get("kind", "")
        if kind in ("preview", "source-preview", "thumbnail"):
            region = request.query.get("region")
            width = request.query.get("width")
            if region is not None and (kind == "thumbnail" or not re.fullmatch(r"[0-9]{1,6}(,[0-9]{1,6}){3}", region)):
                raise web.HTTPBadRequest(text="Invalid preview region.")
            if width is not None and (region is None or not re.fullmatch(r"[1-9][0-9]{0,4}", width)):
                raise web.HTTPBadRequest(text="Invalid preview size.")
            async with self.decode:
                data = await asyncio.to_thread(_preview, path, kind == "thumbnail", region, width)
            return web.Response(body=data, content_type="image/png")
        response = web.FileResponse(path)
        if request.query.get("download") == "1":
            response.headers["Content-Disposition"] = f'attachment; filename="{path.name}"'
        return response


async def index(request):
    from mac import ui
    return web.Response(text=ui.page(), content_type="text/html")


async def asset(request):
    from mac import ui
    name = request.match_info["name"]
    mime = {".js": "application/javascript", ".css": "text/css"}.get(Path(name).suffix)
    if not mime:
        raise web.HTTPNotFound()
    try:
        return web.Response(body=ui.asset(name), content_type=mime)
    except FileNotFoundError:
        raise web.HTTPNotFound()


def create_app(root: Path, engine) -> web.Application:
    studio = Studio(root, engine)
    app = web.Application(client_max_size=MAX_UPLOAD, middlewares=[studio.track])
    app.cleanup_ctx.append(studio.lifetime)
    app.add_routes([
        web.get("/", index), web.get("/assets/{name}", asset),
        web.get("/status", studio.status), web.post("/upload", studio.upload), web.post("/mask", studio.upload_mask),
        web.get("/models", studio.models), web.post("/models/download", studio.models),
        web.get("/deblur-model", studio.models), web.post("/deblur-model/download", studio.models),
        web.post("/update/prepare", studio.prepare_update), web.post("/update/release", studio.release_update),
        web.post("/jobs", studio.submit), web.get("/jobs/{id}", studio.inspect_job),
        web.post("/jobs/{id}/cancel", studio.cancel), web.get("/queue", studio.queue),
        web.get("/queue/{id}/{kind:source|thumbnail|mask}", studio.queue_source), web.delete("/queue/{id}", studio.dismiss),
        web.get("/library", studio.library), web.get("/library/{name}", studio.asset),
        web.get("/library/{name}/{kind:source|source-preview|thumbnail|preview|mask}", studio.asset),
        web.delete("/library/{name}", studio.asset),
    ])
    return app
