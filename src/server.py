import asyncio
from collections import Counter, deque
from dataclasses import dataclass
import io
import json
import logging
import math
import os
from pathlib import Path
import re
import sys
import time
import uuid
import tempfile
import zipfile

from aiohttp import web
from PIL import Image, ImageCms, ImageOps, PngImagePlugin, UnidentifiedImageError


ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import photo_edits
import previews
from image_exports import Exports, export_sizes
from modelhub import ModelHub
from updates import Updates
from provision import MODELS
from checks import check_runtime

DESKTOP_INSTANCE = os.environ.get("XYNC_INSTANCE")
PORT = int(os.environ["XYNC_PORT"]) if DESKTOP_INSTANCE else 8012
URL = f"http://127.0.0.1:{PORT}"
MODEL_DTYPE = "bfloat16"
SETUP = "Xync Upscale Setup"
MASK_NAME = re.compile(r"protect_[0-9a-f]{32}\.png")
MASK_EDGE = 1536
INPUT = ROOT / "input"
OUTPUT = ROOT / "output"
FORMATS = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp", "BMP": ".bmp", "AVIF": ".avif"}
MAX_UPLOAD = 30_000_000
MAX_EDGE = 25_000
EDIT_STEM = r"(?:Retouched|Restored|Colorized|Deblurred|Repaired|Background)_[0-9a-f]{32}"
ASSET_NAME = re.compile(rf"(?:Upscale_\d+_|{EDIT_STEM})\.png")
CUTOUT_NAME = re.compile(rf"(?:Upscale_\d+|{EDIT_STEM})_cutout_\d+_\.png")
BG_MODEL = "birefnet.safetensors"
COLOR_MODEL = MODELS / "ddcolor_paper_tiny.onnx"
FACE_MODEL = MODELS / "face_detection_yunet_2023mar.onnx"
# Local usage analytics: one JSON line per finished job. Never leaves this PC.
ANALYTICS = ROOT / "analytics.jsonl"
INPUT_NAME = re.compile(r"[0-9a-f]{32}\.(jpg|png|webp)")
PAGE_SIZE = 24
QUEUE_PER_CLIENT = 32
QUEUE_TOTAL = 512
QUEUE_ACTIVE = {"queued", "running"}
THUMBNAIL_PIXELS = 64_000_000
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' blob:; object-src 'none'; "
                               "base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
    "X-Content-Type-Options": "nosniff",
    "Cross-Origin-Resource-Policy": "same-origin",
}
STATE = web.AppKey("studio", dict)
EXPORTS = web.AppKey("exports", Exports)


@web.middleware
async def trusted_requests(request, handler):
    if request.remote not in ("127.0.0.1", "::1"):
        raise web.HTTPForbidden()
    if request.headers.get("Sec-Fetch-Site") in {"cross-site", "same-site"}:
        raise web.HTTPForbidden()
    origin = request.headers.get("Origin")
    if request.host != f"127.0.0.1:{PORT}" or (origin and origin != URL):
        raise web.HTTPForbidden()
    return await handler(request)


async def secure_response(request, response):
    response.headers.update(SECURITY_HEADERS)
    if DESKTOP_INSTANCE and request.path == "/status":
        response.headers["X-Xync-Instance"] = DESKTOP_INSTANCE
        response.headers["Cache-Control"] = "no-store"
    if request.path == "/queue" or request.path.startswith(("/queue/", "/jobs/")):
        response.headers["Cache-Control"] = "private, no-store"
    elif request.path == "/" or request.path.startswith("/assets/"):
        # Always revalidate the app's own files so an update never shows a stale page or script.
        response.headers["Cache-Control"] = "no-cache"


def active_jobs(state):
    return sum(item.active for item in state.get("image_queue", {}).values())


async def status(request):
    state = request.app[STATE]
    # The desktop window asks before closing while images are queued or running.
    active = active_jobs(state)

    def reply(**data):
        return web.json_response({**data, "active": active})

    missing = MODEL_HUB.missing()
    error = state.get("gpu_error")
    if error:
        return reply(ready=False, error=True, message=error)
    if not state.get("gpu"):
        return reply(ready=False, message="Checking NVIDIA GPU and image libraries…")
    if missing:
        return reply(ready=False, models=True, message="Download the image models to get started.")
    return reply(ready=True, message="Ready")


async def probe_gpu(state):
    try:
        state["gpu"] = await asyncio.to_thread(check_runtime)
    except Exception as error:
        logging.exception("GPU initialization failed")
        state["gpu_error"] = str(error)


def store_upload(data):
    filename = uuid.uuid4().hex
    try:
        with Image.open(io.BytesIO(data), formats=list(FORMATS)) as image:
            if max(image.size) >= MAX_EDGE:
                raise web.HTTPBadRequest(text="Reduce the image to under 25,000 pixels on each side before uploading.")
            # Phones store a depth map or second photo after the main JPEG. Pillow calls that MPO.
            fmt = "JPEG" if image.format == "MPO" else image.format
            if image.format != "MPO" and getattr(image, "is_animated", False):
                raise web.HTTPBadRequest(text="Choose a still image.")
            suffix = FORMATS[fmt]
            image.load()
            # PNG orientation can follow the image data, beyond the header
            # used for queue dimensions, previews and mask validation.
            oriented_png = (image.format == "PNG" and "exif" in image.info
                            and image.getexif().get(274) in range(2, 9))
            if (oriented_png or image.mode not in ("RGB", "RGBA")
                    or image.format in ("AVIF", "BMP") or "transparency" in image.info):
                pixels = ImageOps.exif_transpose(image)
                profile = pixels.info.get("icc_profile")
                if pixels.mode == "I;16":
                    grey, alpha = photo_edits.grayscale_16bit(pixels)
                    pixels = grey.convert("RGB")
                    if alpha is not None:
                        pixels.putalpha(alpha)
                elif pixels.mode == "CMYK" and profile:
                    try:
                        pixels = ImageCms.profileToProfile(pixels, io.BytesIO(profile), ImageCms.createProfile("sRGB"), outputMode="RGB")
                    except (ImageCms.PyCMSError, OSError, ValueError):
                        pixels = pixels.convert("RGB")
                        pixels.info.pop("icc_profile", None)
                else:
                    transparent = "A" in pixels.getbands() or "transparency" in pixels.info
                    converted = pixels.convert("RGBA" if transparent else "RGB")
                    if pixels.mode not in ("RGB", "RGBA", "P"):
                        converted.info.pop("icc_profile", None)
                    pixels = converted
                suffix = ".png"
            else:
                pixels = None
    except UnidentifiedImageError:
        raise web.HTTPBadRequest(text="Choose a valid PNG, JPEG, WebP, BMP or AVIF image.")
    except Image.DecompressionBombError:
        raise web.HTTPBadRequest(text="Reduce the image dimensions before uploading.")
    except (OSError, SyntaxError, ValueError):
        raise web.HTTPBadRequest(text="The uploaded image could not be read.")
    filename += suffix
    target = INPUT / filename
    try:
        if pixels is None:
            target.write_bytes(data)
        else:
            pixels.save(target, "PNG")
    except OSError as error:
        target.unlink(missing_ok=True)
        raise web.HTTPInsufficientStorage(text="Could not save your input. Check free disk space.") from error
    return filename


async def upload(request):
    if request.content_length is not None and request.content_length >= MAX_UPLOAD:
        raise web.HTTPRequestEntityTooLarge(max_size=MAX_UPLOAD, actual_size=request.content_length,
                                            text="Reduce the file to under 30 MB before uploading.")
    data = bytearray()
    async for chunk in request.content.iter_chunked(65536):
        if len(data) + len(chunk) >= MAX_UPLOAD:
            raise web.HTTPRequestEntityTooLarge(max_size=MAX_UPLOAD, actual_size=len(data) + len(chunk),
                                                text="Reduce the file to under 30 MB before uploading.")
        data.extend(chunk)
    filename = await asyncio.to_thread(store_upload, data)
    return web.json_response({"image": filename})


async def upload_mask(request):
    if request.content_length is None or request.content_length > 4 * 1024 * 1024:
        raise web.HTTPBadRequest(text="Protection mask is too large.")
    data = await request.read()
    try:
        with Image.open(io.BytesIO(data), formats=["PNG"]) as image:
            if image.mode != "RGBA" or max(image.size) > MASK_EDGE:
                raise web.HTTPBadRequest(text="Invalid protection mask.")
            channel = image.getchannel("A")
            if not channel.getbbox():
                raise web.HTTPBadRequest(text="Paint a protection mask first.")
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise web.HTTPBadRequest(text="The protection mask could not be read.")
    filename = f"protect_{uuid.uuid4().hex}.png"
    try:
        channel.save(INPUT / filename)
    except OSError as error:
        (INPUT / filename).unlink(missing_ok=True)
        raise web.HTTPInsufficientStorage(text="Could not save your protection mask.") from error
    return web.json_response({"mask": filename})


def job_settings(payload):
    def choice(key, default, choices):
        value = payload.get(key, default)
        if value not in choices:
            raise web.HTTPBadRequest(text=f"Invalid {key.replace('_', ' ')}.")
        return value

    def number(key, default, minimum, maximum, integer=True):
        value = payload.get(key, default)
        types = (int,) if integer else (int, float)
        if type(value) not in types or not minimum <= value <= maximum:
            raise web.HTTPBadRequest(text=f"Invalid {key.replace('_', ' ')}.")
        return value

    if payload.get("checkpoint", "bf16") != "bf16" or payload.get("precision", MODEL_DTYPE) != MODEL_DTYPE:
        raise web.HTTPBadRequest(text="Image upscaling requires Kandinsky BF16. Reload the workspace.")
    settings = {
        "checkpoint": "bf16",
        "factor": choice("factor", "2", ("1", "2", "4")),
        "creativity": number("creativity", 4, 0, 8),
        "overlap": number("overlap", .25, 0, .75, integer=False),
    }
    settings["chroma_denoise"] = payload.get("chroma_denoise", False)
    if type(settings["chroma_denoise"]) is not bool:
        raise web.HTTPBadRequest(text="Invalid color denoise option.")
    mask = payload.get("mask")
    if mask is not None:
        if local_file(INPUT, mask, MASK_NAME) is None:
            raise web.HTTPBadRequest(text="Protection mask is missing.")
        settings.update(
            mask=mask,
            creativity_protect=number("creativity_protect", 2, 0, 8),
            feather_px=number("feather_px", 24, 0, 128),
        )
    return settings


def oriented_size(image):
    # Calling getexif() on a PNG without eXIf would decode the entire image.
    if "exif" in image.info and image.getexif().get(274) in (5, 6, 7, 8):
        return image.height, image.width
    return image.size


def check_mask_aspect(source, mask):
    try:
        with Image.open(source) as image, Image.open(mask, formats=["PNG"]) as protected:
            width, height = oriented_size(image)
            scale = max(protected.size) / max(width, height)
            if abs(protected.width - width * scale) > 1 or abs(protected.height - height * scale) > 1:
                raise web.HTTPBadRequest(text="The mask must match the source image shape.")
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise web.HTTPBadRequest(text="The source image or mask could not be read.")


async def submit(request):
    client = queue_client(request, optional=True)
    if request.content_type != "application/json":
        raise web.HTTPUnsupportedMediaType(text="Expected JSON settings.")
    if request.content_length is None or request.content_length > 16384:
        raise web.HTTPBadRequest(text="Upscale settings are too large.")
    try:
        payload = await request.json()
    except (ValueError, UnicodeError):
        raise web.HTTPBadRequest(text="Invalid upscale settings.")
    if not isinstance(payload, dict):
        raise web.HTTPBadRequest(text="Invalid upscale settings.")
    job = prepare_upscale(payload)
    ids = await submit_images(request, client, [job])
    return web.json_response({"id": ids[0]})


def prepare_upscale(payload):
    image = payload.get("image")
    notes = payload.get("notes", "")
    source_name = payload.get("source_name", "")
    if not isinstance(source_name, str) or len(source_name) > 255:
        raise web.HTTPBadRequest(text="Invalid source name.")
    source_name = "".join(ch for ch in source_name if ch.isprintable()).strip()
    source = local_file(INPUT, image, INPUT_NAME)
    if source is None or not isinstance(notes, str) or len(notes) > 1000:
        raise web.HTTPBadRequest(text="Invalid input image or notes.")
    width, height = image_size(source)
    factor = payload.get("factor", "2")
    if not width or not height or factor not in ("1", "2", "4"):
        raise web.HTTPBadRequest(text="Invalid source image or upscale factor.")
    if max(width, height) * int(factor) >= MAX_EDGE:
        raise web.HTTPBadRequest(text="The result would reach 25,000 pixels. Lower the upscale factor or reduce the source dimensions.")
    try:
        settings = job_settings(payload)
        if "mask" in settings:
            check_mask_aspect(source, INPUT / settings["mask"])
        prompt = {"kind": "upscale", "settings": settings, "source_name": source_name, "notes": notes.strip()}
        details = {
            "source_name": source_name, "image": image, "source_size": [width, height],
            "notes": notes.strip(), **{key: settings.get(key) for key in
                ("factor", "checkpoint", "creativity", "chroma_denoise")},
        }
        return prompt, source, details
    except FileNotFoundError:
        raise web.HTTPNotFound(text="The source image is no longer available.")


async def submit_images(request, client, jobs):
    state = request.app[STATE]
    batch = uuid.uuid4().hex if len(jobs) > 1 else None
    ids = []
    async with state.setdefault("submit_lock", asyncio.Lock()):
        records = state.setdefault("image_queue", {})
        owned = sum(item.active and item.client == client for item in records.values())
        total = sum(item.active for item in records.values())
        if owned + len(jobs) > QUEUE_PER_CLIENT or total + len(jobs) > QUEUE_TOTAL:
            raise web.HTTPTooManyRequests(text="Wait for a job to finish before adding this batch.")
        if any(not source.is_file() for _, source, _ in jobs):
            raise web.HTTPNotFound(text="An input image is no longer available.")
        for prompt, source, details in jobs:
            if batch:
                details["batch"] = batch
                prompt["batch"] = batch
            ident = enqueue(request, prompt, source, client, **(details if client else {}))
            width, height = details["source_size"]
            track_start(request, ident, kind="upscale", factor=details["factor"], creativity=details["creativity"],
                        masked="mask" in prompt["settings"], in_w=width, in_h=height)
            ids.append(ident)
    return ids


async def submit_batch(request):
    client = queue_client(request)
    if request.content_type != "multipart/form-data":
        raise web.HTTPBadRequest(text="Expected image files.")
    reader = await request.multipart()
    uploaded = []
    jobs = []
    try:
        first = await reader.next()
        if first is None or first.name != "settings":
            raise web.HTTPBadRequest(text="Missing batch settings.")
        raw = bytearray()
        while chunk := await first.read_chunk(16384):
            if len(raw) + len(chunk) > 16384:
                raise web.HTTPBadRequest(text="Batch settings are too large.")
            raw.extend(chunk)
        options = json.loads(raw)
        if not isinstance(options, dict) or options.get("mask"):
            raise web.HTTPBadRequest(text="Paint protection masks on individual images.")
        async for part in reader:
            if part.name != "image" or len(jobs) >= 10:
                raise web.HTTPBadRequest(text="Choose up to 10 images per batch.")
            buffer = bytearray()
            while chunk := await part.read_chunk(256 * 1024):
                if len(buffer) + len(chunk) >= MAX_UPLOAD:
                    raise web.HTTPBadRequest(text="Each image must be under 30 MB.")
                buffer.extend(chunk)
            name = await asyncio.to_thread(store_upload, buffer)
            uploaded.append(INPUT / name)
            jobs.append(prepare_upscale({**options, "image": name, "source_name": part.filename or name}))
        if not jobs:
            raise web.HTTPBadRequest(text="Choose images to upscale.")
        ids = await submit_images(request, client, jobs)
        uploaded.clear()
        return web.json_response({"ids": ids, "batch": jobs[0][0].get("batch")})
    except (ValueError, UnicodeError) as error:
        raise web.HTTPBadRequest(text="Invalid batch data.") from error
    finally:
        for path in uploaded:
            path.unlink(missing_ok=True)


def write_archive(stream, files):
    with zipfile.ZipFile(stream, "w", allowZip64=True) as archive:
        for index, path in enumerate(files, 1):
            info = asset_info(path)
            label = (info or {}).get("source_name") or path.name
            stem = re.sub(r"[^\w .-]", "_", Path(label).stem)[:100]
            archive.write(path, f"{index:02d}-{stem}.png")


async def archive(request):
    names = list(dict.fromkeys(request.query.getall("name", [])))
    if not 1 <= len(names) <= 100:
        raise web.HTTPBadRequest(text="Select 1 to 100 images.")
    files = [local_file(OUTPUT, name, ASSET_NAME) for name in names]
    if None in files:
        raise web.HTTPNotFound(text="A selected image was removed. Refresh History.")
    with tempfile.TemporaryFile(dir=ROOT / ".runtime" / "temp") as stream:
        try:
            await asyncio.to_thread(write_archive, stream, files)
        except OSError as error:
            raise web.HTTPConflict(text="Cannot create the ZIP. Check available disk space and refresh History.") from error
        response = web.StreamResponse(headers={
            "Content-Type": "application/zip", "Content-Length": str(stream.tell()),
            "Content-Disposition": 'attachment; filename="Xync-images.zip"', "Cache-Control": "no-store"})
        stream.seek(0)
        await response.prepare(request)
        while chunk := await asyncio.to_thread(stream.read, 1024 * 1024):
            await response.write(chunk)
        await response.write_eof()
        return response


@dataclass
class QueueItem:
    client: str | None
    data: dict
    source: Path


    @property
    def active(self):
        return self.data["state"] in QUEUE_ACTIVE


def queue_client(request, optional=False):
    client = request.headers.get("X-Xync-Client")
    if client is None and optional:
        return None
    if not client or not re.fullmatch(r"[a-f0-9]{32}", client):
        raise web.HTTPBadRequest(text="Missing or invalid queue key.")
    return client


def queue_item(request, allow_unkeyed=False):
    prompt_id = request.match_info["id"]
    if not re.fullmatch(r"[0-9a-f-]{36}", prompt_id):
        raise web.HTTPNotFound()
    item = request.app[STATE].get("image_queue", {}).get(prompt_id)
    if not item or (item.client is None and not allow_unkeyed):
        raise web.HTTPNotFound()
    if item.client is not None and item.client != queue_client(request):
        raise web.HTTPNotFound()
    return item


def enqueue(request, prompt, source, client=None, **details):
    state = request.app[STATE]
    if not source.is_file():
        raise web.HTTPNotFound(text="The source image is no longer available.")
    records = state.setdefault("image_queue", {})
    evict = eviction_candidate(request, records, client)
    prompt_id = str(uuid.uuid4())
    if evict is not None:
        records.pop(evict, None)
    records[prompt_id] = QueueItem(client, {
        "id": prompt_id, "created": int(time.time() * 1000), "started": None,
        "state": "queued", "ahead": 0, "cancel_requested": False, **details,
    }, source)
    item = records[prompt_id]
    item.data["ahead"] = sum(other.active for other in records.values()) - 1
    if mask := prompt.get("settings", {}).get("mask"):
        state["masks"][mask] += 1
    task = asyncio.create_task(run_image(request, item, prompt))
    state["tasks"].add(task)
    task.add_done_callback(state["tasks"].discard)
    return prompt_id



def eviction_candidate(request, records, client):
    candidates = [job for job in records.values() if job.client == client]
    if client is None or len(candidates) < QUEUE_PER_CLIENT:
        if len(records) < QUEUE_TOTAL:
            return
        candidates = records.values()
    for item in candidates:
        if not item.active:
            return item.data["id"]
    raise web.HTTPTooManyRequests(text="The queue is full. Wait for a job to finish.")


async def run_image(request, item, job):
    state = request.app[STATE]
    data = item.data

    def check():
        if data["cancel_requested"] or state["stop"].is_set():
            raise InterruptedError()

    def process():
        import engine
        try:
            return engine.render(item.source, OUTPUT, job, check)
        finally:
            engine.torch.cuda.empty_cache()

    path = None
    async with state["gpu_lock"]:
        if not item.active:
            remove_mask(state, job)
            return
        try:
            check()
            data.update(state="running", started=int(time.time()*1000), ahead=0)
            path = await asyncio.to_thread(process)
            width, height = image_size(path)
            data.update(state="complete", name=path.name, url="/library/" + path.name, width=width, height=height)
        except InterruptedError:
            data.update(state="cancelled", message="Processing cancelled.")
        except Exception as error:
            logging.exception("Image processing failed")
            message = "Processing failed. See engine.log."
            if "out of memory" in str(error).lower():
                message = "GPU memory is full. Close other GPU applications and retry."
            data.update(state="failed", message=message)
        data["cancel_requested"] = False
        track_finish(request, data["id"], data["state"], data, output=path)
        refresh_positions(state)
        remove_mask(state, job)


def remove_mask(state, job):
    """Each upscale uploads its own mask, so delete it with the job unless another job shares it."""
    mask = job.get("settings", {}).get("mask")
    masks = state["masks"]
    if mask:
        masks[mask] -= 1
        if not masks[mask]:
            del masks[mask]
            try:
                (INPUT / mask).unlink(missing_ok=True)
            except OSError:
                pass  # The next start removes it.


def remove_leftovers(uploads):
    """Delete masks and uploads from earlier sessions that no saved result uses."""
    if not uploads:
        return
    used = set()
    for path in OUTPUT.glob("*.png"):
        try:
            with PngImagePlugin.PngImageFile(path) as image:
                for key in ("prompt", "upscale_studio"):
                    used.update(match[0] for match in INPUT_NAME.finditer(str(image.info.get(key, ""))))
        except FileNotFoundError:
            continue
        except (OSError, SyntaxError, ValueError):
            logging.warning("Kept unused uploads because %s could not be read.", path.name)
            return
    for path in uploads:
        if path.name not in used:
            try:
                path.unlink(missing_ok=True)
                (previews.THUMBNAILS / (path.name + ".webp")).unlink(missing_ok=True)
            except OSError:
                pass  # Try again at the next start.


def refresh_positions(state):
    active = (job for job in state["image_queue"].values() if job.active)
    for position, job in enumerate(active):
        job.data["ahead"] = position


async def image_queue(request):
    owner = queue_client(request)
    records = request.app[STATE].get("image_queue", {})
    items = [item for item in reversed(records.values()) if item.client == owner]
    return web.json_response({"jobs": [item.data for item in items if item.data["id"] in records]})


async def queue_source(request):
    item = queue_item(request)
    path = local_file(INPUT, item.data["image"], INPUT_NAME)
    if path is None:
        raise web.HTTPNotFound()
    if request.match_info["kind"] == "source":
        return web.FileResponse(path)
    try:
        async with request.app[STATE]["thumbnails"]:
            data = await asyncio.to_thread(previews.thumbnail, path, path.stat().st_mtime_ns)
    except (OSError, previews.pyvips.Error):
        raise web.HTTPNotFound(text="Could not read the image preview.")
    return web.Response(body=data, content_type="image/webp")


async def dismiss_job(request):
    item = queue_item(request)
    if item.active:
        raise web.HTTPConflict(text="Cancel the job before dismissing it.")
    request.app[STATE]["image_queue"].pop(request.match_info["id"])
    return web.json_response({"dismissed": True})


async def job(request):
    item = queue_item(request, allow_unkeyed=True)
    return web.json_response(item.data)


async def cancel(request):
    item = queue_item(request, allow_unkeyed=True)
    prompt_id = request.match_info["id"]
    if not item.active:
        return web.json_response(item.data)
    if item.data["state"] == "queued":
        item.data.update(state="cancelled", ahead=0, message="Cancelled before processing.")
        track_finish(request, prompt_id, "cancelled", item.data)
        refresh_positions(request.app[STATE])
        return web.json_response(item.data)
    item.data["cancel_requested"] = True
    return web.json_response({"state": "cancelling"})


def image_size(path):
    try:
        with Image.open(path) as image:  # reads the header only
            return oriented_size(image)
    except Image.DecompressionBombError:
        # Very large results (e.g. 4x of a 17 MP image) exceed Pillow's safety limit; read the PNG header directly.
        try:
            with PngImagePlugin.PngImageFile(path) as image:
                return image.size
        except (OSError, SyntaxError, ValueError):
            return None, None
    except (OSError, SyntaxError, ValueError):
        return None, None


def track_start(request, prompt_id, **meta):
    request.app[STATE].setdefault("jobs", {})[prompt_id] = {"submitted": time.time(), **meta}


def track_finish(request, prompt_id, status, entry, output=None, error=None):
    """Append one analytics record the first time a job reaches a final state."""
    meta = request.app[STATE].get("jobs", {}).pop(prompt_id, None)
    if meta is None:
        return  # already recorded, or submitted before this server started
    start = (entry.get("started") or 0) / 1000
    record = {
        "time": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(meta["submitted"])),
        "status": status,
        **{key: value for key, value in meta.items() if key != "submitted"},
        "queue_s": max(0.0, round(start - meta["submitted"], 2)) if start else None,
        "run_s": round(time.time() - start, 2) if start else None,
    }
    if error:
        record["error"] = error
    try:
        if output is not None:
            out_w, out_h = image_size(output)
            record.update(out_w=out_w, out_h=out_h, bytes=output.stat().st_size,
                          out_mp=round(out_w * out_h / 1e6, 2) if out_w else None)
        with ANALYTICS.open("a", encoding="utf-8") as log:
            log.write(json.dumps(record) + "\n")
    except OSError:
        pass  # analytics must never break an upscale


def summarize_analytics(records, output_dir):
    def avg(values):
        values = [v for v in values if isinstance(v, (int, float))]
        return round(sum(values) / len(values), 2) if values else None

    upscales = [r for r in records if r.get("kind") == "upscale"]
    cutouts = [r for r in records if r.get("kind") == "cutout"]
    done = [r for r in upscales if r.get("status") == "complete"]
    by_factor = {}
    for factor in ("1", "2", "4"):
        rows = [r for r in done if r.get("factor") == factor]
        measured = [r for r in rows if r.get("out_mp") and (r.get("run_s") or 0) > 0]
        megapixels = sum(r["out_mp"] for r in measured)
        seconds = sum(r["run_s"] for r in measured)
        by_factor[factor] = {
            "count": len(rows), "avg_run_s": avg(r.get("run_s") for r in rows),
            "avg_out_mp": avg(r.get("out_mp") for r in rows),
            "mp_per_s": round(megapixels / seconds, 2) if seconds else None,
        }
    days = {}
    for r in records:
        if r.get("status") == "complete" and r.get("kind") in ("upscale", "cutout"):
            days.setdefault(r["time"][:10], {"upscale": 0, "cutout": 0})[r["kind"]] += 1
    file_sizes = []
    for path in output_dir.glob("*.png"):
        try:
            file_sizes.append(path.stat().st_size)
        except FileNotFoundError:
            continue
    finished = [r for r in upscales if r.get("status") in ("complete", "failed")]
    cut_done = [r for r in cutouts if r.get("status") == "complete"]
    return {
        "since": records[0].get("time") if records else None,
        "totals": {
            "upscales": len(done),
            "failed": sum(r.get("status") == "failed" for r in upscales),
            "cancelled": sum(r.get("status") == "cancelled" for r in upscales),
            "success_rate": round(len(done) / len(finished) * 100, 1) if finished else None,
            "cutouts": len(cut_done),
            "output_mp": round(sum(r.get("out_mp") or 0 for r in done), 1),
            "gpu_minutes": round(sum(r.get("run_s") or 0 for r in records) / 60, 1),
            "avg_queue_s": avg(r.get("queue_s") for r in done),
        },
        "by_factor": by_factor,
        "cutout": {"count": len(cut_done), "avg_run_s": avg(r.get("run_s") for r in cut_done)},
        "by_day": [{"day": day, **counts} for day, counts in sorted(days.items())[-14:]],
        "recent": records[-15:][::-1],
        "storage": {"files": len(file_sizes), "bytes": sum(file_sizes)},
    }


def read_analytics():
    try:
        with ANALYTICS.open("rb") as log:
            lines = deque(log, maxlen=5000)
    except OSError:
        lines = []
    records = []
    for line in lines:
        try:
            record = json.loads(line)
            if not isinstance(record, dict) or not isinstance(record.get("time"), str):
                continue
            for key in ("run_s", "queue_s", "out_mp"):
                value = record.get(key)
                if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
                    record[key] = None
            records.append(record)
        except (ValueError, OverflowError):
            continue
    return summarize_analytics(records, OUTPUT)


async def analytics(request):
    summary = await asyncio.to_thread(read_analytics)
    summary["gpu"] = request.app[STATE].get("gpu")
    return web.json_response(summary)


def local_file(directory, name, pattern):
    if not isinstance(name, str) or not pattern.fullmatch(name):
        return None
    path = directory / name
    try:
        if path.resolve(strict=True).parent == directory.resolve(strict=True) and path.is_file():
            return path
    except (OSError, RuntimeError):
        pass
    return None


def asset_info(path):
    try:
        # Read only the PNG header and metadata, even for images too large to decode for a thumbnail.
        with PngImagePlugin.PngImageFile(path) as image:
            width, height = image.size
            encoded_graph = image.info.get("prompt", "{}")
            encoded_notes = image.info.get("upscale_studio", "{}")
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        return None
    try:
        graph = json.loads(encoded_graph)
        notes = json.loads(encoded_notes)
        source = graph["1"]["inputs"]["image"]
        upscale = graph["4"]["inputs"]
        factor = str(upscale["upscale_factor"])
        creativity = upscale.get("creativity", upscale.get("creativity_base"))
        source_name = notes.get("source_name", "")
        notes = notes.get("notes", "")
    except (AttributeError, TypeError, ValueError, KeyError):
        source, factor, creativity, notes, source_name = None, None, None, "", ""
        graph = {}
    try:
        edit = json.loads(encoded_notes)
        input_name = edit.get("source_image") or edit.get("deblur_source")
        input_asset = edit.get("source_asset")
        if edit.get("kind") == "upscale":
            settings = edit["settings"]
            factor, creativity = settings["factor"], settings["creativity"]
            source = input_name
            source_name, notes = edit["source_name"], edit["notes"]
        elif input_name or input_asset:
            source = input_name
            source_name = edit.get("source_name", "")
            factor, creativity = None, None
    except (KeyError, AttributeError, ValueError, TypeError):
        edit, input_asset = {}, None
    source_path = (local_file(INPUT, source, INPUT_NAME) or local_file(OUTPUT, input_asset, ASSET_NAME)
                   or local_file(OUTPUT, input_asset, CUTOUT_NAME))
    try:
        source_size = previews.dimensions(source_path) if source_path else None
    except (OSError, previews.pyvips.Error):
        source_size = None
    return {
        "name": path.name, "width": width, "height": height,
        "kind": path.stem.split("_", 1)[0].lower(),
        "thumbnail": True, "source_size": source_size,
        "source": source if local_file(INPUT, source, INPUT_NAME) else None,
        "source_asset": input_asset if (
            local_file(OUTPUT, input_asset, ASSET_NAME) or local_file(OUTPUT, input_asset, CUTOUT_NAME)
        ) else None,
        "factor": factor if factor in ("1", "2", "4") else None,
        "creativity": creativity if type(creativity) is int and 0 <= creativity <= 8 else None,
        "notes": notes[:1000] if isinstance(notes, str) else "",
        "source_name": source_name[:255] if isinstance(source_name, str) else "",
        "cutout": latest_cutout(path),
        "chroma_denoise": bool(isinstance(edit, dict) and isinstance(edit.get("settings"), dict) and edit["settings"].get("chroma_denoise")),
    }


def latest_cutout(path):
    cutouts = [p.name for p in OUTPUT.glob(path.stem.rstrip("_") + "_cutout_*_.png") if CUTOUT_NAME.fullmatch(p.name)]
    return max(cutouts, default=None)


def read_library(offset):
    files = (local_file(OUTPUT, path.name, ASSET_NAME) for path in OUTPUT.iterdir())
    entries = []
    for path in files:
        if path:
            try:
                entries.append((path.stat().st_mtime_ns, path.name, path))
            except FileNotFoundError:
                pass
    ordered = [path for _, _, path in sorted(entries, reverse=True)]
    page = ordered[offset:offset + PAGE_SIZE]
    return {"items": [item for path in page if (item := asset_info(path))],
            "next": offset + PAGE_SIZE if offset + PAGE_SIZE < len(ordered) else None}


async def library(request):
    offset = request.query.get("offset", "0")
    if not re.fullmatch(r"[0-9]{1,8}", offset):
        raise web.HTTPBadRequest(text="Invalid asset page.")
    return web.json_response(await asyncio.to_thread(read_library, int(offset)))


async def asset_file(request):
    kind = request.match_info.get("kind", "")
    path = local_file(OUTPUT, request.match_info["name"], ASSET_NAME)
    if path is None and not kind.startswith("source"):
        path = local_file(OUTPUT, request.match_info["name"], CUTOUT_NAME)
    if path is None:
        raise web.HTTPNotFound()
    if kind.startswith("source"):
        info = await asyncio.to_thread(asset_info, path)
        source = None
        if info:
            source = (local_file(INPUT, info["source"], INPUT_NAME)
                      or local_file(OUTPUT, info["source_asset"], ASSET_NAME)
                      or local_file(OUTPUT, info["source_asset"], CUTOUT_NAME))
        if source is None:
            raise web.HTTPNotFound()
        path = source
    if kind in ("preview", "source-preview", "thumbnail"):
        crop = request.query.get("region")
        if crop is not None and (kind == "thumbnail" or not re.fullmatch(r"[0-9]{1,6}(,[0-9]{1,6}){3}", crop)):
            raise web.HTTPBadRequest(text="Invalid detail crop.")
        width = request.query.get("width")
        if width is not None and (crop is None or not re.fullmatch(r"[1-9][0-9]{0,4}", width)):
            raise web.HTTPBadRequest(text="Invalid detail width.")
        try:
            stat = path.stat()
            etag = f'"v2-{path.name}-{stat.st_mtime_ns}-{stat.st_size}-{kind}-{crop or ""}-{width or ""}"'
            headers = {"Cache-Control": "private, no-cache", "ETag": etag}
            if request.headers.get("If-None-Match") == etag:
                return web.Response(status=304, headers=headers)
            async with request.app[STATE]["thumbnails"]:
                if crop is not None:
                    data = await asyncio.to_thread(previews.region, path, tuple(map(int, crop.split(","))),
                                                   int(width) if width else None)
                else:
                    render = previews.thumbnail if kind == "thumbnail" else previews.overview
                    data = await asyncio.to_thread(render, path, stat.st_mtime_ns)
        except ValueError as error:
            raise web.HTTPBadRequest(text=str(error))
        except (OSError, previews.pyvips.Error):
            raise web.HTTPNotFound(text="Could not read the image preview.")
        return web.Response(body=data, content_type="image/webp" if kind == "thumbnail" else "image/png",
                            headers=headers)

    response = web.FileResponse(path)
    if request.query.get("download") == "1":
        response.headers["Content-Disposition"] = f'attachment; filename="{path.name}"'
    return response


async def export_asset(request):
    name = request.match_info["name"]
    path = local_file(OUTPUT, name, ASSET_NAME) or local_file(OUTPUT, name, CUTOUT_NAME)
    if path is None:
        raise web.HTTPNotFound(text="This result is no longer in History.")
    sizes = await asyncio.to_thread(export_sizes, path)
    if request.method == "GET":
        return web.json_response(sizes)
    fmt = request.match_info["format"]
    mode = request.query.get("mode", "adaptive")
    if mode not in ("adaptive", "quality"):
        raise web.HTTPBadRequest(text="Unknown export quality.")
    return request.app[EXPORTS].start(path, fmt, sizes[fmt], mode)


def remove_asset(path, source, active_sources):
    """Permanently delete an upscale, its background-removed copies, and its source if nothing else uses it."""
    previews.decoded.cache_clear()  # release the in-memory copy before deleting its file
    targets = [path] + [p for p in OUTPUT.glob(path.stem.rstrip("_") + "_cutout_*_.png") if CUTOUT_NAME.fullmatch(p.name)]
    for target in targets:
        target.unlink(missing_ok=True)
        try:
            (previews.THUMBNAILS / (target.name + ".webp")).unlink(missing_ok=True)
        except OSError:
            pass
    if source and source not in active_sources:
        others = (local_file(OUTPUT, p.name, ASSET_NAME) for p in OUTPUT.iterdir())
        if not any(other and (item := asset_info(other)) and item["source"] == source for other in others):
            (INPUT / source).unlink(missing_ok=True)
            try:
                (previews.THUMBNAILS / (source + ".webp")).unlink(missing_ok=True)
            except OSError:
                pass
    previews.thumbnail.cache_clear()
    previews.overview.cache_clear()
    return [target.name for target in targets]


async def delete_asset(request):
    path = local_file(OUTPUT, request.match_info["name"], ASSET_NAME)
    if path is None:
        raise web.HTTPNotFound()
    try:
        state = request.app[STATE]
        async with state["photo_lock"], state.setdefault("submit_lock", asyncio.Lock()):
            records = state.get("image_queue", {})
            info = await asyncio.to_thread(asset_info, path)
            source = info["source"] if info else None
            related = [job for job in records.values() if job.active and
                       (job.source == path or job.source.name == source)]
            if related:
                if any(job.active and job.source == path for job in related):
                    raise web.HTTPConflict(text="Wait for background removal to finish before deleting this photo.")
            active_sources = {job.source.name for job in records.values() if job.active}
            removed = await asyncio.to_thread(remove_asset, path, source, active_sources)
            for prompt_id, item in list(records.items()):
                if item.data.get("name") in removed:
                    del records[prompt_id]
    except OSError:
        raise web.HTTPConflict(text="The file is in use. Try again in a moment.")
    return web.json_response({"deleted": removed})


def save_photo(image, label, metadata):
    output = OUTPUT / f"{label}_{uuid.uuid4().hex}.png"
    temporary = output.with_suffix(".part")
    try:
        image.save(temporary, format="PNG", pnginfo=metadata)
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    return asset_info(output)


def render_photo(path, base, mode, settings, preview, face_color=0, cleanup=45, color_intensity=100):
    with Image.open(base) as image:
        if image.width * image.height > THUMBNAIL_PIXELS:
            raise ValueError("Photo editing supports images up to 64 megapixels.")
        if preview:
            image.thumbnail((1440, 1440), Image.Resampling.LANCZOS)
        if mode == "retouch":
            edited = image if settings else image.convert("RGB")
        else:
            edited = photo_edits.restore(image, COLOR_MODEL, mode == "colorized", cleanup, color_intensity)
        if settings:
            if mode == "restored" or (mode == "colorized" and not color_intensity):
                settings = {key: value for key, value in settings.items() if key not in ("warmth", "saturation")}
            edited = photo_edits.retouch(edited, settings)
        if mode == "colorized":
            face_color *= min(1, color_intensity / 100)
        if face_color and mode in ("retouch", "colorized"):
            faces = photo_edits.face_regions(base, base.stat().st_mtime_ns, FACE_MODEL)
            photo_edits.improve_face_color(edited, faces, face_color / 100)
        if "A" in image.getbands() or "transparency" in image.info:
            edited.putalpha(image.convert("RGBA").getchannel("A"))
        if mode == "retouch" and "icc_profile" in image.info:
            edited.info["icc_profile"] = image.info["icc_profile"]
    if preview:
        data = io.BytesIO()
        edited.save(data, format="PNG", compress_level=1)
        return data.getvalue()
    with PngImagePlugin.PngImageFile(path) as source:
        metadata = PngImagePlugin.PngInfo()
        for key in ("prompt", "upscale_studio"):
            if isinstance(source.info.get(key), str):
                metadata.add_text(key, source.info[key])
    return save_photo(edited, "Retouched" if mode == "retouch" else mode.title(), metadata)


async def photo(request):
    try:
        payload = await request.json()
    except ValueError:
        raise web.HTTPBadRequest(text="Invalid photo edit.")
    if not isinstance(payload, dict):
        raise web.HTTPBadRequest(text="Invalid photo edit.")
    mode, preview = payload.get("mode"), payload.get("preview", False)
    if mode not in ("retouch", "restored", "colorized") or type(preview) is not bool:
        raise web.HTTPBadRequest(text="Invalid photo edit.")
    settings = payload.get("settings", {})
    if not isinstance(settings, dict) or any(
        name not in photo_edits.ADJUSTMENTS or type(value) is not int or not -100 <= value <= 100
        for name, value in settings.items()
    ):
        raise web.HTTPBadRequest(text="Invalid retouch settings.")
    cleanup, color_intensity = payload.get("cleanup", 45), payload.get("color_intensity", 100)
    if type(cleanup) is not int or not 0 <= cleanup <= 100:
        raise web.HTTPBadRequest(text="Scan cleanup must be between 0 and 100.")
    if type(color_intensity) is not int or not 0 <= color_intensity <= 150:
        raise web.HTTPBadRequest(text="Color intensity must be between 0 and 150.")
    if mode == "colorized" and color_intensity and not COLOR_MODEL.is_file():
        raise web.HTTPServiceUnavailable(text=f"DDColor is missing. Run {SETUP} to enable colorization.")
    face_color = payload.get("face_color", 0)
    if type(face_color) is not int or not 0 <= face_color <= 100:
        raise web.HTTPBadRequest(text="Invalid face color strength.")
    if face_color and (mode == "retouch" or (mode == "colorized" and color_intensity)) and not FACE_MODEL.is_file():
        raise web.HTTPServiceUnavailable(text=f"Run {SETUP} for face color correction, or set Face color to 0%.")
    async with request.app[STATE]["photo_lock"]:
        path = local_file(OUTPUT, request.match_info["name"], ASSET_NAME)
        if path is None:
            raise web.HTTPNotFound(text="This photo is no longer in History.")
        base_name = payload.get("base", path.name)
        base = path
        if base_name != path.name:
            base = local_file(OUTPUT, base_name, CUTOUT_NAME)
            if base is None or not base.name.startswith(path.stem.rstrip("_") + "_cutout_"):
                raise web.HTTPNotFound(text="This background-removed copy is unavailable.")
        try:
            result = await asyncio.to_thread(render_photo, path, base, mode, settings, preview,
                                             face_color, cleanup, color_intensity)
        except Image.DecompressionBombError:
            raise web.HTTPBadRequest(text="Photo editing supports images up to 64 megapixels.")
        except ValueError as error:
            raise web.HTTPBadRequest(text=str(error))
        except ImportError:
            raise web.HTTPServiceUnavailable(text=f"Photo editing dependencies are missing. Run {SETUP}.")
        except Exception:
            logging.exception("Photo edit failed")
            raise web.HTTPInternalServerError(text="Could not process this photo. See engine.log.")
    if preview:
        return web.Response(body=result, content_type="image/png")
    return web.json_response(result)


def background_parent(source, name):
    # One stable parent per upload, so a retry opens the same History entry.
    path = OUTPUT / f"Background_{source.stem}.png"
    if not path.exists():
        temporary = path.with_suffix(".part")
        try:
            with Image.open(source) as image:
                pixels = ImageOps.exif_transpose(image)
                metadata = PngImagePlugin.PngInfo()
                metadata.add_text("upscale_studio", json.dumps({"source_image": source.name, "source_name": name}))
                mode = "RGBA" if "A" in pixels.getbands() or "transparency" in pixels.info else "RGB"
                pixels.convert(mode).save(temporary, format="PNG", pnginfo=metadata)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
    return path


async def cutout(request):
    if not (MODELS / "background_removal" / BG_MODEL).is_file():
        raise web.HTTPServiceUnavailable(text=f"Background removal model is missing. Run {SETUP}.")
    if "name" in request.match_info:
        path = local_file(OUTPUT, request.match_info["name"], ASSET_NAME)
        if path is None:
            raise web.HTTPNotFound()
    else:
        try:
            payload = await request.json()
        except ValueError:
            raise web.HTTPBadRequest(text="Invalid background removal request.")
        if not isinstance(payload, dict) or not isinstance(payload.get("source_name", ""), str):
            raise web.HTTPBadRequest(text="Invalid source image.")
        source = local_file(INPUT, payload.get("image"), INPUT_NAME)
        if not source:
            raise web.HTTPBadRequest(text="Choose an image to remove its background.")
        async with request.app[STATE]["photo_lock"]:
            path = await asyncio.to_thread(background_parent, source, payload.get("source_name", "")[:255])
    item = await asyncio.to_thread(asset_info, path)
    if item is None:
        raise web.HTTPNotFound(text="This photo is no longer available.")
    if item["cutout"]:
        return web.json_response({"item": item, "url": "/library/" + item["cutout"]})
    async with request.app[STATE].setdefault("submit_lock", asyncio.Lock()):
        prompt_id = enqueue(request, {"kind": "cutout"}, path)
    width, height = image_size(path)
    track_start(request, prompt_id, kind="cutout", in_w=width, in_h=height)
    return web.json_response({"id": prompt_id, "item": item})


async def edit_source(request):
    data = await request.json()
    source = local_file(INPUT, data.get("image"), INPUT_NAME)
    if not source:
        raise web.HTTPBadRequest(text="Choose an image to edit.")
    async with request.app[STATE]["photo_lock"]:
        path = await asyncio.to_thread(background_parent, source, str(data.get("name", ""))[:255])
    return web.json_response(await asyncio.to_thread(asset_info, path))


async def shutdown(request):
    if request.remote not in ("127.0.0.1", "::1"):
        raise web.HTTPForbidden(text="Only the server PC can stop the server.")
    stop = request.app[STATE].get("stop")
    if stop is None:
        raise web.HTTPServiceUnavailable(text="The server is still starting.")
    # Answer first, then stop: run() cleans up and stops the engine too.
    asyncio.get_running_loop().call_later(0.3, stop.set)
    return web.json_response({"stopping": True})


MODEL_HUB = ModelHub(MODELS, json.loads((ROOT / "models.json").read_text(encoding="utf-8")))


async def models_status(request):
    return web.json_response(await asyncio.to_thread(MODEL_HUB.status))


async def models_download(request):
    MODEL_HUB.start()
    return await models_status(request)


async def models_pause(request):
    await asyncio.to_thread(MODEL_HUB.pause)
    return await models_status(request)


UPDATES = Updates()


async def updates_status(request):
    data = await asyncio.to_thread(UPDATES.status)
    return web.json_response({**data, "active": active_jobs(request.app[STATE])})


async def updates_check(request):
    await asyncio.to_thread(UPDATES.check)
    return await updates_status(request)


async def updates_download(request):
    if UPDATES.hub:
        await asyncio.to_thread(UPDATES.hub.start)
    return await updates_status(request)


async def updates_pause(request):
    if UPDATES.hub:
        await asyncio.to_thread(UPDATES.hub.pause)
    return await updates_status(request)


async def updates_install(request):
    if active_jobs(request.app[STATE]):
        raise web.HTTPConflict(text="Wait for your images to finish, then update.")
    version = await asyncio.to_thread(UPDATES.verified)
    if version is None:
        raise web.HTTPConflict(text="The update file is damaged or missing. Download it again.")
    return web.json_response({"version": version})


async def index(request):
    return web.Response(text=(ROOT / "web/index.html").read_text(encoding="utf-8"),
                        content_type="text/html")


def create_app():
    app = web.Application(client_max_size=MAX_UPLOAD, middlewares=[trusted_requests])
    app[EXPORTS] = Exports()
    app.on_cleanup.append(app[EXPORTS].cleanup)
    app.on_response_prepare.append(secure_response)
    app.add_routes([web.get("/", index), web.post("/edit-source", edit_source), web.get("/status", status), web.post("/upload", upload),
                    web.post("/batches", submit_batch), web.get("/archive.zip", archive),
                    web.post("/mask", upload_mask), web.post("/jobs", submit), web.get("/jobs/{id}", job), web.post("/jobs/{id}/cancel", cancel),
                    web.get("/queue", image_queue), web.get("/queue/{id}/{kind:source|thumbnail}", queue_source),
                    web.delete("/queue/{id}", dismiss_job),
                    web.get("/library", library), web.get("/library/{name}", asset_file),
                    web.get("/library/{name}/{kind:source|source-preview|thumbnail|preview}", asset_file),
                    web.get("/library/{name}/export", export_asset, allow_head=False),
                    web.post("/library/{name}/export/{format:avif|webp}", export_asset),
                    web.get("/exports/{id}", app[EXPORTS].get),
                    web.post("/library/{name}/cutout", cutout),
                    web.post("/cutout", cutout),
                    web.post("/library/{name}/photo", photo),
                    web.delete("/library/{name}", delete_asset),
                    web.post("/shutdown", shutdown),
                    web.get("/models", models_status), web.post("/models/download", models_download),
                    web.post("/models/pause", models_pause),
                    web.get("/updates", updates_status), web.post("/updates/check", updates_check),
                    web.post("/updates/download", updates_download), web.post("/updates/pause", updates_pause),
                    web.post("/updates/install", updates_install),
                    web.get("/analytics", analytics),
                    web.static("/assets", ROOT / "web")])
    return app


async def run():
    for directory in (INPUT, OUTPUT, ROOT / ".runtime" / "temp"):
        directory.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=ROOT / "engine.log", level=logging.WARNING)
    app = create_app()
    state = app[STATE] = {"thumbnails": asyncio.Semaphore(2), "photo_lock": asyncio.Lock(),
                          "stop": asyncio.Event(), "tasks": set(), "gpu_lock": asyncio.Lock(), "masks": Counter()}
    # List the files before accepting uploads, so this session's images are never removed.
    uploads = [path for path in INPUT.iterdir() if INPUT_NAME.fullmatch(path.name) or MASK_NAME.fullmatch(path.name)]
    runner = web.AppRunner(app)
    await runner.setup()
    watcher = asyncio.get_running_loop().create_future()
    try:
        await web.TCPSite(runner, "127.0.0.1", PORT).start()
        cleanup = asyncio.create_task(asyncio.to_thread(remove_leftovers, uploads))
        state["tasks"].add(cleanup)
        watcher = asyncio.create_task(UPDATES.watch())
        await probe_gpu(state)
        if os.environ.get("XYNC_PARENT"):
            import psutil
            parent = int(os.environ["XYNC_PARENT"])
            while psutil.pid_exists(parent) and not state["stop"].is_set():
                await asyncio.sleep(.5)
        else:
            await state["stop"].wait()
    finally:
        state["stop"].set()
        watcher.cancel()
        await runner.cleanup()
        await asyncio.gather(*state["tasks"], return_exceptions=True)


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass
    except (OSError, RuntimeError) as error:
        sys.exit(str(error))

