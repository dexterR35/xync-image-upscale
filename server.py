import asyncio
from collections import deque
from dataclasses import dataclass
import io
import json
import logging
import math
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time
import uuid
import webbrowser

from aiohttp import ClientError, ClientSession, ClientTimeout, web
from PIL import Image, ImageCms, ImageOps, PngImagePlugin, UnidentifiedImageError


ROOT = Path(__file__).resolve().parent
# ComfyUI's embedded Python omits the script directory from its import path.
sys.path.insert(0, str(ROOT))
import photo_edits
import previews
from image_exports import Exports, export_sizes
import rsfnet
from modelhub import ModelHub
import deblur
from quick_tunnel import QuickTunnel
from video_studio import VideoStudio
from workspace import workspace_page

COMFY = Path(sys.executable).resolve().parents[1]
DESKTOP_INSTANCE = os.environ.get("XYNC_INSTANCE")
GPU_SM = int(os.environ.get("XYNC_COMPUTE_CAPABILITY", "80")) if DESKTOP_INSTANCE else 80
PORT = int(os.environ["XYNC_PORT"]) if DESKTOP_INSTANCE else 8012
ENGINE_PORT = int(os.environ["XYNC_ENGINE_PORT"]) if DESKTOP_INSTANCE else 8191
URL = f"http://127.0.0.1:{PORT}"
UPSTREAM = f"http://127.0.0.1:{ENGINE_PORT}"
MODEL = "kandinsky-imagesr-2.0-bf16.safetensors"
INT8_MODEL = "kandinsky-imagesr-2.0-int8-convrot.safetensors"
INT8_PATH = COMFY / "ComfyUI" / "models" / "diffusion_models" / INT8_MODEL
SETUP = "Xync Upscale Setup" if DESKTOP_INSTANCE else "Install.bat"
ADD_DEBLUR = ("Run Xync Upscale Setup and select DeMoE deblur." if DESKTOP_INSTANCE
              else "Run Install.bat -IncludeDeMoE to enable Deblur.")
VAE = "ae.safetensors"
LOADER = "KandinskyImageSR2Loader"
UPSCALE = "KandinskyImageSR2Upscale"
MASKED = "KandinskyImageSR2MaskedDualUpscale"
ATTENTION = "ModelAttentionBackend"
DEBLUR_NODE = "XyncDeMoEDeblur"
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
COLOR_MODEL = ROOT / ".runtime" / "models" / "ddcolor_paper_tiny.onnx"
FACE_MODEL = ROOT / ".runtime" / "models" / "face_detection_yunet_2023mar.onnx"
RETOUCH_MODEL = ROOT / ".runtime" / "models" / "RSFNet_map_fivek_zas.pth"
# Local usage analytics: one JSON line per finished job. Never leaves this PC.
ANALYTICS = ROOT / "analytics.jsonl"
INPUT_NAME = re.compile(r"[0-9a-f]{32}\.(jpg|png|webp)")
PAGE_SIZE = 24
QUEUE_PER_CLIENT = 32
QUEUE_TOTAL = 512
QUEUE_ACTIVE = {"queued", "running"}
THUMBNAIL_PIXELS = 64_000_000
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' blob:; media-src 'self' blob:; object-src 'none'; "
                               "base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
    "X-Content-Type-Options": "nosniff",
    "Cross-Origin-Resource-Policy": "same-origin",
}
STATE = web.AppKey("studio", dict)
TUNNEL = web.AppKey("quick_tunnel", QuickTunnel)
EXPORTS = web.AppKey("exports", Exports)


@web.middleware
async def trusted_requests(request, handler):
    tunnel = request.app.get(TUNNEL)
    remote = tunnel is not None and tunnel.receives(request)
    if request.headers.get("Sec-Fetch-Site") in {"cross-site", "same-site"} and not (
            remote and request.method in {"GET", "HEAD"} and request.path == "/"
            and request.headers.get("Sec-Fetch-Mode") == "navigate"
            and request.headers.get("Sec-Fetch-Dest") == "document"):
        raise web.HTTPForbidden()
    if remote:
        # Tunnel visitors can upscale, cancel their jobs and download results, but cannot
        # stop the server, download models or delete saved images.
        if (handler in (shutdown, models_download, tunnel.details, delete_asset)
                or request.path == "/video/models/download"
                or (request.method == "DELETE" and request.path.startswith("/video/results/"))):
            raise web.HTTPForbidden(text="This action is only available on the server PC.")
        tunnel.authorize(request)
        return await handler(request)
    origin = request.headers.get("Origin")
    if request.host != f"127.0.0.1:{PORT}" or (origin and origin != URL):
        raise web.HTTPForbidden()
    return await handler(request)


async def secure_response(request, response):
    response.headers.update(SECURITY_HEADERS)
    if DESKTOP_INSTANCE and request.path == "/status":
        response.headers["X-Xync-Instance"] = DESKTOP_INSTANCE
        response.headers["Cache-Control"] = "no-store"
    tunnel = request.app.get(TUNNEL)
    if request.path == "/queue" or request.path.startswith(("/queue/", "/jobs/", "/update/")):
        response.headers["Cache-Control"] = "private, no-store"
    elif tunnel and tunnel.receives(request):
        response.headers["Cache-Control"] = "no-store"
    elif request.path in ("/", "/video") or request.path.startswith("/assets/"):
        # Always revalidate the app's own files so an update never shows a stale page or script.
        response.headers["Cache-Control"] = "no-cache"


async def comfy(request, path, payload=None):
    session = request.app[STATE]["http"]
    async with session.request("GET" if payload is None else "POST", UPSTREAM + path, json=payload) as response:
        data = await response.json()
        if response.status >= 400:
            raise web.HTTPBadRequest(text="The local engine rejected the job. See comfy.log.")
        return data


async def engine_options(request):
    state = request.app[STATE]
    if "options" not in state:
        schemas = await asyncio.gather(*(comfy(request, f"/object_info/{node}")
                                         for node in (LOADER, UPSCALE, MASKED, ATTENTION)))
        loader, upscale, masked, attention = (
            schema.get(node, {}).get("input", {}).get("required", {})
            for schema, node in zip(schemas, (LOADER, UPSCALE, MASKED, ATTENTION))
        )
        if not loader or not upscale or not masked:
            raise web.HTTPServiceUnavailable(text="Upscale setup needs attention. See comfy.log.")
        state["options"] = {
            "precision": loader["compute_dtype"][1]["options"],
            "decode": upscale["vae_decode_mode"][1]["options"],
            "timestep": upscale["one_step_t_override"][1]["options"],
            "mask_timestep": masked["one_step_t_override_protect"][1]["options"],
            "attention": ["default"] + (attention["attention"][1]["options"] if attention else []),
        }
    return state["options"]


async def status(request):
    state = request.app[STATE]
    missing = any(Path(entry["path"]).name in (MODEL, VAE) for entry in MODEL_HUB.missing())
    try:
        # engine_options() also confirms the Kandinsky nodes loaded; its values are only needed by job_settings().
        stats, _ = await asyncio.gather(comfy(request, "/system_stats"), engine_options(request))
    except web.HTTPServiceUnavailable as error:
        return web.json_response({"ready": False, "message": error.text})
    except (ClientError, TimeoutError):
        engine = state.get("engine")
        message = "Engine stopped. See comfy.log." if engine and engine.poll() is not None else "Starting engine…"
        return web.json_response({"ready": False, "message": message})

    gpu = next((device for device in stats["devices"] if device["type"] == "cuda"), None)
    if gpu is None:
        return web.json_response({"ready": False, "message": "Local acceleration unavailable. See comfy.log."})
    message = f"Setup files are missing. Run {SETUP}." if missing else "Engine ready"
    return web.json_response({"ready": not missing, "message": message, "int8": GPU_SM >= 75 and INT8_PATH.is_file()})


def store_upload(data):
    filename = uuid.uuid4().hex
    try:
        with Image.open(io.BytesIO(data), formats=list(FORMATS)) as image:
            if max(image.size) >= MAX_EDGE:
                raise web.HTTPBadRequest(text="Reduce the image to under 25,000 pixels on each side before uploading.")
            if getattr(image, "is_animated", False):
                raise web.HTTPBadRequest(text="Choose a still image.")
            suffix = FORMATS[image.format]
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


def job_settings(payload, options):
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

    settings = {
        "checkpoint": choice("checkpoint", "bf16", ("bf16", "int8") if GPU_SM >= 75 and INT8_PATH.is_file() else ("bf16",)),
        "factor": choice("factor", "2", ("1", "2", "4")),
        "creativity": number("creativity", 4, 0, 8),
        "overlap": number("overlap", .25, 0, .75, integer=False),
        "tile_batch_size": number("tile_batch_size", 1, 1, 8),
        # Best-quality defaults; the UI no longer sends engine settings.
        "decode": choice("decode", "exact_stock_pixel_blend", options["decode"]),
        "precision": choice("precision", "auto" if GPU_SM < 80 else "bfloat16", options["precision"]),
        "attention": choice("attention", "default", options["attention"]),
        "timestep": choice("timestep", "auto", options["timestep"]),
        "exact_mode": choice("exact_mode", GPU_SM < 75, (False, True)),
    }
    if type(settings["exact_mode"]) is not bool:
        raise web.HTTPBadRequest(text="Invalid exact mode.")
    settings["chroma_denoise"] = payload.get("chroma_denoise", False)
    if type(settings["chroma_denoise"]) is not bool:
        raise web.HTTPBadRequest(text="Invalid color denoise option.")
    order = choice("deblur_order", "off", ("off", "before", "after"))
    if order != "off":
        if not deblur.available():
            raise web.HTTPServiceUnavailable(text=ADD_DEBLUR)
        settings["deblur_order"] = order
        settings["deblur_mode"] = choice("deblur_mode", "auto", ("auto", *deblur.MODES))
    mask = payload.get("mask")
    if mask is not None:
        if local_file(INPUT, mask, MASK_NAME) is None:
            raise web.HTTPBadRequest(text="Protection mask is missing.")
        settings.update(
            mask=mask,
            creativity_protect=number("creativity_protect", 2, 0, 8),
            feather_px=number("feather_px", 24, 0, 128),
            mask_timestep=choice("mask_timestep", "auto", options["mask_timestep"]),
        )
    return settings


def workflow(image, settings):
    masked = "mask" in settings
    inputs = {
        "image": ["1", 0], "model": ["2", 0], "vae": ["3", 0],
        "upscale_factor": int(settings["factor"]) if masked else settings["factor"],
        "overlap": settings["overlap"], "tile_batch_size": settings["tile_batch_size"],
        "vae_decode_mode": settings["decode"],
    }
    graph = {
        "1": {"class_type": "LoadImage", "inputs": {"image": image}},
        "2": {"class_type": LOADER, "inputs": {
            "model_name": INT8_MODEL if settings.get("checkpoint") == "int8" else MODEL,
            "compute_dtype": settings["precision"],
            "fast_gelu_fusion": False, "exact_mode": settings["exact_mode"]}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": VAE}},
        "4": {"class_type": MASKED if masked else UPSCALE, "inputs": inputs},
        "5": {"class_type": "SaveImage", "inputs": {"images": ["4", 0], "filename_prefix": "Upscale"}},
    }
    if masked:
        graph["6"] = {"class_type": "LoadImageMask", "inputs": {"image": settings["mask"], "channel": "red"}}
        inputs.update(
            protect_mask=["6", 0], creativity_base=settings["creativity"],
            creativity_protect=settings["creativity_protect"], feather_px=settings["feather_px"],
            one_step_t_override_base=settings["timestep"], one_step_t_override_protect=settings["mask_timestep"],
        )
    else:
        inputs.update(creativity=settings["creativity"], one_step_t_override=settings["timestep"])
    if settings["attention"] != "default":
        graph["7"] = {"class_type": ATTENTION, "inputs": {"model": ["2", 0], "attention": settings["attention"]}}
        inputs["model"] = ["7", 0]
    if settings.get("chroma_denoise"):
        graph["9"] = {"class_type": "XyncChromaDenoise", "inputs": {"image": ["1", 0]}}
        inputs["image"] = ["9", 0]
    if order := settings.get("deblur_order"):
        graph["8"] = {"class_type": DEBLUR_NODE, "inputs": {
            "image": inputs["image"] if order == "before" else ["4", 0], "blur_type": settings["deblur_mode"],
        }}
        if order == "before":
            inputs["image"] = ["8", 0]
        else:
            graph["5"]["inputs"]["images"] = ["8", 0]
    if settings.get("source_alpha"):
        graph["10"] = {"class_type": "JoinImageWithAlpha", "inputs": {
            "image": graph["5"]["inputs"]["images"], "alpha": ["1", 1]}}
        graph["5"]["inputs"]["images"] = ["10", 0]
    return graph


def has_alpha(path):
    with Image.open(path) as image:
        return "A" in image.getbands() or "transparency" in image.info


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
        settings = job_settings(payload, await engine_options(request))
        settings["source_alpha"] = await asyncio.to_thread(has_alpha, source)
        if "mask" in settings:
            check_mask_aspect(source, INPUT / settings["mask"])
        graph = workflow(image, settings)
        prompt = {
            "prompt": graph,
            "extra_data": {"extra_pnginfo": {"upscale_studio": {"notes": notes.strip(), "source_name": source_name}}},
        }
        details = {
            "source_name": source_name, "image": image, "source_size": [width, height],
            "notes": notes.strip(), **{key: settings.get(key) for key in
                ("factor", "checkpoint", "creativity", "chroma_denoise", "deblur_order", "deblur_mode")},
        } if client else {}
        prompt_id = await enqueue_prompt(request, prompt, source, client, **details)
    except FileNotFoundError:
        raise web.HTTPNotFound(text="The source image is no longer available.")
    except (ClientError, TimeoutError):
        raise web.HTTPServiceUnavailable(text="Could not reach ComfyUI. See comfy.log.")
    track_start(request, prompt_id, kind="upscale", factor=settings["factor"],
                creativity=settings["creativity"], masked="mask" in settings, in_w=width, in_h=height)
    return web.json_response({"id": prompt_id})


@dataclass
class QueueItem:
    client: str | None
    data: dict
    source: Path
    missing_since: float | None = None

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


async def enqueue_prompt(request, prompt, source, client=None, **details):
    # Track legacy and cutout prompts too, without exposing them in a browser's queue.
    # Only the server knows the owner. Never put the client key in PNG metadata.
    state = request.app[STATE]
    async with state.setdefault("submit_lock", asyncio.Lock()):
        if not source.is_file():
            raise web.HTTPNotFound(text="The source image is no longer available.")
        records = state.setdefault("image_queue", {})
        evict = await eviction_candidate(request, records, client)
        result = await comfy(request, "/prompt", prompt)
        prompt_id = result["prompt_id"]
        if evict is not None:
            records.pop(evict, None)
            state.get("jobs", {}).pop(evict, None)
        records[prompt_id] = QueueItem(client, {
            "id": prompt_id, "created": int(time.time() * 1000), "started": None,
            "state": "queued", "ahead": 0, "cancel_requested": False, **details,
        }, source)
        return prompt_id


async def eviction_candidate(request, records, client):
    # Prefer the client's oldest completed entry. A tab may have gone away
    # without polling, so confirm stale entries against the engine if necessary.
    candidates = [job for job in records.values() if job.client == client]
    if client is None or len(candidates) < QUEUE_PER_CLIENT:
        if len(records) < QUEUE_TOTAL:
            return
        candidates = list(records.values())
    oldest = next((job for job in candidates if not job.active), None)
    if oldest is None:
        # A missing queue entry can be a transient gap. Use the same history
        # check and grace period as polling, including final analytics.
        await refresh_queue(request, candidates, stop_on_terminal=True)
        oldest = next((job for job in candidates if not job.active), None)
        if oldest is None:
            raise web.HTTPTooManyRequests(text="The queue is full. Wait for a job to finish.")
    return oldest.data["id"]


def queue_position(queue, prompt_id):
    """Number of jobs ahead of a pending prompt, or None if it is not pending.

    Queue items are [number, prompt_id, ...]; ComfyUI runs the lowest number first.
    Only a count is returned, never other people's jobs.
    """
    running = queue.get("queue_running", [])
    pending = queue.get("queue_pending", [])
    mine = next((item[0] for item in pending if item[1] == prompt_id), None)
    if mine is None:
        return None
    return len(running) + sum(1 for item in pending if item[0] < mine)


def job_result(request, prompt_id, entry):
    details = entry["status"]
    if any(event == "execution_interrupted" for event, _ in details.get("messages", [])):
        track_finish(request, prompt_id, "cancelled", entry)
        return {"state": "cancelled", "message": "Upscale cancelled."}
    if details["status_str"] == "error":
        failure = next((data for event, data in details["messages"] if event == "execution_error"), {})
        error = failure.get("exception_message", "ComfyUI stopped the upscale.")
        out_of_memory = re.search(r"out of memory|cuda error:.*memory", error, re.IGNORECASE)
        message = ("Ran out of graphics memory. Use one tile at a time or try a lower scale."
                   if out_of_memory else "Upscaling failed. See comfy.log.")
        if failure.get("node_type") == DEBLUR_NODE:
            message = ("Deblur ran out of graphics memory. Try Deblur Before upscale or use a lower scale."
                       if out_of_memory else "Deblur failed during upscale. See comfy.log.")
        track_finish(request, prompt_id, "failed", entry, error="out_of_memory" if out_of_memory else "error")
        return {"state": "failed", "message": message}
    images = entry["outputs"].get("5", {}).get("images", [])
    if not images:
        track_finish(request, prompt_id, "failed", entry, error="no_image")
        return {"state": "failed", "message": "ComfyUI returned no image."}
    filename = images[0]["filename"]
    path = local_file(OUTPUT, filename, ASSET_NAME) or local_file(OUTPUT, filename, CUTOUT_NAME)
    if path is None:
        raise web.HTTPNotFound()
    track_finish(request, prompt_id, "complete", entry, output=path)
    width, height = image_size(path)
    return {"state": "complete", "name": filename, "url": "/library/" + filename,
            "width": width, "height": height}


async def job_update(request, prompt_id, queue, item):
    # Read the queue *before* history. A prompt finishing between the two
    # snapshots should never be mistaken for a cancelled/vanished prompt.
    if any(row[1] == prompt_id for row in queue["queue_running"]):
        return {"state": "running", "ahead": 0}
    ahead = queue_position(queue, prompt_id)
    if ahead is not None:
        return {"state": "queued", "ahead": ahead}
    history = await comfy(request, "/history/" + prompt_id)
    if prompt_id in history:
        return job_result(request, prompt_id, history[prompt_id])
    if item.data["cancel_requested"]:
        track_finish(request, prompt_id, "cancelled", None)
        return {"state": "cancelled"}
    # Allow a brief publication gap. A successfully queried engine with no
    # queue or history entry must not show a permanent "running" indicator.
    now = time.monotonic()
    if item.missing_since is None:
        item.missing_since = now
    if now - item.missing_since < 15:
        return None
    track_finish(request, prompt_id, "failed", None, error="evicted")
    return {"state": "failed", "message": "The engine no longer lists this job. Check History for the result."}


async def refresh_queue(request, items, *, stop_on_terminal=False):
    state = request.app[STATE]
    async with state.setdefault("queue_refresh", asyncio.Lock()):
        pending = [item for item in items if item.active]
        if not pending:
            return
        engine = state.get("engine")
        if engine is not None and engine.poll() is not None:
            for item in pending:
                track_finish(request, item.data["id"], "failed", None, error="engine_stopped")
                item.data.update(state="failed", ahead=0, cancel_requested=False,
                                 message="The engine stopped. Check History or restart Xync.")
            return
        try:
            queue = await comfy(request, "/queue")
            for item in pending:
                try:
                    update = await job_update(request, item.data["id"], queue, item)
                except web.HTTPNotFound:
                    track_finish(request, item.data["id"], "failed", None, error="result_removed")
                    update = {"state": "failed", "message": "This result was removed from History."}
                if update:
                    item.missing_since = None
                    if update["state"] == "running" and item.data["started"] is None:
                        item.data["started"] = int(time.time() * 1000)
                    if update["state"] not in QUEUE_ACTIVE:
                        item.data.update(ahead=0, cancel_requested=False)
                    item.data.update(update)
                    if stop_on_terminal and not item.active:
                        break
        except (ClientError, TimeoutError):
            raise web.HTTPServiceUnavailable(text="ComfyUI disconnected. See comfy.log.")


async def image_queue(request):
    owner = queue_client(request)
    records = request.app[STATE].get("image_queue", {})
    items = [item for item in reversed(records.values()) if item.client == owner]
    await refresh_queue(request, items)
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
    await refresh_queue(request, [item])
    return web.json_response(item.data)


async def cancel(request):
    item = queue_item(request, allow_unkeyed=True)
    prompt_id = request.match_info["id"]
    if not item.active:
        return web.json_response(item.data)
    await cancel_prompt(request, prompt_id)
    if item.active:
        item.data["cancel_requested"] = True
    return web.json_response({"state": "cancelling"})


async def cancel_prompt(request, prompt_id):
    session = request.app[STATE]["http"]
    try:
        # Remove it if it is still waiting, then interrupt it only if it is the job running now,
        # so cancelling never stops another person's upscale.
        for path, payload in (("/queue", {"delete": [prompt_id]}), ("/interrupt", {"prompt_id": prompt_id})):
            async with session.post(UPSTREAM + path, json=payload) as response:
                if response.status >= 400:
                    raise web.HTTPBadGateway(text="The engine could not cancel the upscale.")
    except (ClientError, TimeoutError):
        raise web.HTTPServiceUnavailable(text="ComfyUI disconnected. See comfy.log.")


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
    stamps = {}
    for event, data in (entry or {}).get("status", {}).get("messages", []):
        if isinstance(data, dict) and isinstance(data.get("timestamp"), (int, float)):
            stamps.setdefault(event, data["timestamp"] / 1000)
            stamps["last"] = data["timestamp"] / 1000
    start = stamps.get("execution_start")
    record = {
        "time": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(meta["submitted"])),
        "status": status,
        **{key: value for key, value in meta.items() if key != "submitted"},
        "queue_s": max(0.0, round(start - meta["submitted"], 2)) if start else None,
        "run_s": round(stamps["last"] - start, 2) if start and "last" in stamps else None,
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
    try:
        stats = await comfy(request, "/system_stats")
        gpu = next((d for d in stats["devices"] if d["type"] == "cuda"), None)
        summary["gpu"] = {"name": re.sub(r"^cuda:\d+\s*", "", gpu["name"].split(" : ")[0]), "vram_gb": round(gpu["vram_total"] / 2**30, 1)} if gpu else None
    except (ClientError, TimeoutError, KeyError, web.HTTPException):
        summary["gpu"] = None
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
        if input_name or input_asset:
            source = input_name
            source_name = edit.get("source_name", "")
            factor, creativity = None, None
    except (AttributeError, ValueError, TypeError):
        input_asset = None
    deblur_order = deblur_mode = None
    try:
        node = graph["8"]
        mode = node["inputs"]["blur_type"]
        if node["class_type"] == DEBLUR_NODE and mode in ("auto", *deblur.MODES):
            if graph["4"]["inputs"]["image"] == ["8", 0]:
                deblur_order, deblur_mode = "before", mode
            elif (graph["5"]["inputs"]["images"] == ["8", 0]
                  or graph.get("10", {}).get("inputs", {}).get("image") == ["8", 0]):
                deblur_order, deblur_mode = "after", mode
    except (AttributeError, KeyError, TypeError):
        pass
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
        "chroma_denoise": isinstance(graph.get("9"), dict) and graph["9"].get("class_type") == "XyncChromaDenoise",
        "deblur_order": deblur_order,
        "deblur_mode": deblur_mode,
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
                # History can show a completed result before the next queue poll.
                await refresh_queue(request, related)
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


def render_photo(path, base, mode, settings, preview, strength, face_color=0, cleanup=45, color_intensity=100):
    with Image.open(base) as image:
        if image.width * image.height > THUMBNAIL_PIXELS:
            raise ValueError("Photo editing supports images up to 64 megapixels.")
        if preview:
            image.thumbnail((1440, 1440), Image.Resampling.LANCZOS)
        if mode in ("retouch", "regions"):
            if strength or mode == "regions":
                edited = rsfnet.render(image, base, RETOUCH_MODEL, strength / 100, regions=mode == "regions")
            else:
                # Keep the working pixels independent of the file and restore alpha after edits.
                edited = image if settings else image.convert("RGB")
        else:
            edited = photo_edits.restore(image, COLOR_MODEL, mode == "colorized", cleanup, color_intensity)
        if settings and mode != "regions":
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
        if mode in ("retouch", "regions") and "icc_profile" in image.info:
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


def render_deblur(path, input_file, mode, source_name):
    with Image.open(path) as image:
        if image.width * image.height > THUMBNAIL_PIXELS:
            raise ValueError("Deblur supports images up to 64 megapixels.")
        restored, selected = deblur.restore(image, mode)
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("upscale_studio", json.dumps({
        "deblur_source" if input_file else "source_asset": path.name,
        "source_name": source_name,
        "deblur_mode": mode,
        "deblur_expert": selected,
    }))
    return {**save_photo(restored, "Deblurred", metadata), "deblur_expert": selected}


async def deblur_request(request):
    try:
        payload = await request.json()
    except ValueError:
        raise web.HTTPBadRequest(text="Invalid deblur request.")
    if not isinstance(payload, dict) or payload.get("mode") not in ("auto", *deblur.MODES):
        raise web.HTTPBadRequest(text="Choose a valid blur type.")
    if not deblur.available():
        raise web.HTTPServiceUnavailable(text=ADD_DEBLUR)
    input_file = "image" in payload
    source_name = payload.get("source_name", "")
    if not isinstance(source_name, str):
        raise web.HTTPBadRequest(text="Invalid source name.")
    async with request.app[STATE]["photo_lock"]:
        if input_file:
            source = local_file(INPUT, payload.get("image"), INPUT_NAME)
        else:
            name = payload.get("asset")
            source = local_file(OUTPUT, name, ASSET_NAME) or local_file(OUTPUT, name, CUTOUT_NAME)
        if source is None:
            raise web.HTTPNotFound(text="Choose an image to deblur.")
        try:
            item = await asyncio.to_thread(render_deblur, source, input_file, payload["mode"], source_name[:255])
        except Image.DecompressionBombError:
            raise web.HTTPBadRequest(text="Deblur supports images up to 64 megapixels.")
        except ValueError as error:
            raise web.HTTPBadRequest(text=str(error))
        except Exception:
            logging.exception("Deblur failed")
            raise web.HTTPInternalServerError(text="Deblur could not process this image. See server.err.log.")
    return web.json_response(item)


async def deblur_example(request):
    mode = request.match_info["mode"]
    mode = "global_motion" if mode == "auto" else mode
    if mode not in deblur.MODES:
        raise web.HTTPNotFound()
    path = deblur.DIRECTORY / (mode + ".png")
    if not path.is_file():
        raise web.HTTPNotFound(text=ADD_DEBLUR)
    return web.FileResponse(path)


async def photo(request):
    try:
        payload = await request.json()
    except ValueError:
        raise web.HTTPBadRequest(text="Invalid photo edit.")
    if not isinstance(payload, dict):
        raise web.HTTPBadRequest(text="Invalid photo edit.")
    mode, preview = payload.get("mode"), payload.get("preview", False)
    if (mode not in ("retouch", "regions", "restored", "colorized") or type(preview) is not bool
            or (mode == "regions" and not preview)):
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
    strength = payload.get("strength", 0)
    if type(strength) is not int or not 0 <= strength <= 100:
        raise web.HTTPBadRequest(text="Invalid RSFNet strength.")
    face_color = payload.get("face_color", 0)
    if type(face_color) is not int or not 0 <= face_color <= 100:
        raise web.HTTPBadRequest(text="Invalid face color strength.")
    if face_color and (mode == "retouch" or (mode == "colorized" and color_intensity)) and not FACE_MODEL.is_file():
        raise web.HTTPServiceUnavailable(text=f"Run {SETUP} for face color correction, or set Face color to 0%.")
    if (mode == "regions" or (mode == "retouch" and strength)) and not RETOUCH_MODEL.is_file():
        raise web.HTTPServiceUnavailable(text="Run Xync Upscale Setup and select RSFNet retouch." if DESKTOP_INSTANCE
                                         else "Run Install.bat -IncludeRSFNet to enable automatic retouch.")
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
                                             strength, face_color, cleanup, color_intensity)
        except Image.DecompressionBombError:
            raise web.HTTPBadRequest(text="Photo editing supports images up to 64 megapixels.")
        except ValueError as error:
            raise web.HTTPBadRequest(text=str(error))
        except ImportError:
            raise web.HTTPServiceUnavailable(text=f"Photo editing dependencies are missing. Run {SETUP}.")
        except Exception:
            logging.exception("Photo edit failed")
            raise web.HTTPInternalServerError(text="Could not process this photo. See server.err.log.")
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
    if not (COMFY / "ComfyUI" / "models" / "background_removal" / BG_MODEL).is_file():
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
    # BiRefNet makes a foreground mask; JoinImageWithAlpha expects ComfyUI's inverted mask convention.
    graph = {
        "1": {"class_type": "LoadImage", "inputs": {"image": f"{path.name} [output]"}},
        "2": {"class_type": "LoadBackgroundRemovalModel", "inputs": {"bg_removal_name": BG_MODEL}},
        "3": {"class_type": "RemoveBackground", "inputs": {"bg_removal_model": ["2", 0], "image": ["1", 0]}},
        "4": {"class_type": "InvertMask", "inputs": {"mask": ["3", 0]}},
        "6": {"class_type": "JoinImageWithAlpha", "inputs": {"image": ["1", 0], "alpha": ["4", 0]}},
        "5": {"class_type": "SaveImage", "inputs": {"images": ["6", 0], "filename_prefix": path.stem.rstrip("_") + "_cutout"}},
    }
    # Intersect the subject mask with existing opacity; segmentation cannot make
    # a previously transparent pixel visible. Both mask inputs use foreground=1.
    # LoadImage returns a 64x64 empty mask for opaque files; only combine real alpha.
    try:
        with PngImagePlugin.PngImageFile(path) as header:
            transparent = "A" in header.getbands() or "transparency" in header.info
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as error:
        raise web.HTTPNotFound(text="This photo is no longer available.") from error
    if transparent:
        graph["7"] = {"class_type": "InvertMask", "inputs": {"mask": ["1", 1]}}
        graph["8"] = {"class_type": "MaskComposite", "inputs": {
            "destination": ["3", 0], "source": ["7", 0], "x": 0, "y": 0, "operation": "multiply"}}
        graph["4"]["inputs"]["mask"] = ["8", 0]
    try:
        prompt_id = await enqueue_prompt(request, {"prompt": graph}, path)
    except (ClientError, TimeoutError):
        raise web.HTTPServiceUnavailable(text="Could not reach ComfyUI. See comfy.log.")
    width, height = image_size(path)
    track_start(request, prompt_id, kind="cutout", in_w=width, in_h=height)
    return web.json_response({"id": prompt_id, "item": item})


class UpdateGate:
    """Reserve an idle desktop session before the native host exits for an update."""

    def __init__(self, video):
        self.video = video
        self.active = set()
        self.generation = 0
        self.reserved = False

    @web.middleware
    async def track(self, request, handler):
        writing = request.method not in ("GET", "HEAD") or "download" in request.query
        if writing and request.path not in ("/shutdown", "/update/prepare", "/update/release"):
            if self.reserved:
                raise web.HTTPConflict(text="Xync is preparing an update. Try again after it restarts.")
            # aiohttp sends FileResponse data after the handler returns. Keep
            # downloads active until the entire request task is finished.
            task = asyncio.current_task()
            self.active.add(task)
            task.add_done_callback(self.active.discard)
            self.generation += 1
        return await handler(request)

    async def busy(self, request):
        export = request.app[EXPORTS].active
        if (self.reserved or self.active or self.video.tasks or self.video.export_processes
                or (export and not export.done())
                or any(hub.thread and hub.thread.is_alive() for hub in (MODEL_HUB, self.video.models))):
            return True
        # A terminated private engine has no running work. If it is still
        # starting or times out, fail closed and let the user retry.
        engine = request.app[STATE].get("engine")
        if engine is not None and engine.poll() is not None:
            return False
        generation = self.generation
        try:
            queue = await asyncio.wait_for(comfy(request, "/queue"), timeout=2)
        except (ClientError, TimeoutError, ValueError, web.HTTPException):
            return True
        # The raw queue includes cutouts, untracked prompts and all tabs.
        # Any submission since we asked for it invalidates this snapshot,
        # even if its HTTP response has already finished.
        return (generation != self.generation or self.reserved or not isinstance(queue, dict)
                or queue.get("queue_running") != [] or queue.get("queue_pending") != [])

    async def status(self, request):
        return web.json_response({"busy": await self.busy(request)})

    async def reserve(self, request):
        token = request.headers.get("X-Xync-Instance", "")
        if (request.remote not in ("127.0.0.1", "::1") or not DESKTOP_INSTANCE
                or not secrets.compare_digest(token.encode(), DESKTOP_INSTANCE.encode())):
            raise web.HTTPForbidden()
        if request.path == "/update/release":
            self.generation += 1  # Invalidate any concurrently polling prepare call.
            self.reserved = False
            return web.json_response({"released": True})
        if await self.busy(request):
            return web.json_response({"ready": False}, status=409)
        # No await between confirming idle and blocking new work.
        self.reserved = True
        return web.json_response({"ready": True})


async def shutdown(request):
    # Only this PC may stop the server, even once it is shared on the network.
    if request.remote not in ("127.0.0.1", "::1"):
        raise web.HTTPForbidden(text="Only the server PC can stop the server.")
    stop = request.app[STATE].get("stop")
    if stop is None:
        raise web.HTTPServiceUnavailable(text="The server is still starting.")
    # Answer first, then stop: run() cleans up and stops the engine too.
    asyncio.get_running_loop().call_later(0.3, stop.set)
    return web.json_response({"stopping": True})


# "Download models": ComfyUI models go to the shared ComfyUI folder; "app" models to .runtime/models.
def model_target(entry):
    if entry.get("app"):
        return ROOT / ".runtime" / "models" / Path(entry["path"]).name
    return COMFY / "ComfyUI" / "models" / entry["path"]


MODEL_HUB = ModelHub(COMFY / "ComfyUI" / "models", json.loads((ROOT / "models.json").read_text(encoding="utf-8")),
                     target=model_target)


async def models_status(request):
    return web.json_response(MODEL_HUB.status())


async def models_download(request):
    if request.remote not in ("127.0.0.1", "::1"):
        raise web.HTTPForbidden(text="Only the server PC can download models.")
    MODEL_HUB.start()
    return web.json_response(MODEL_HUB.status())


async def index(request):
    return web.Response(text=workspace_page(video=request.path == "/video", desktop=bool(DESKTOP_INSTANCE)),
                        content_type="text/html")


def create_app(tunnel=None):
    app = web.Application(client_max_size=MAX_UPLOAD, middlewares=[trusted_requests])
    app[EXPORTS] = Exports()
    app.on_cleanup.append(app[EXPORTS].cleanup)
    app.on_response_prepare.append(secure_response)
    app.add_routes([web.get("/", index), web.get("/video", index), web.get("/status", status), web.post("/upload", upload),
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
                    web.post("/library/{name}/photo", photo), web.post("/deblur", deblur_request),
                    web.get("/deblur/examples/{mode}", deblur_example),
                    web.delete("/library/{name}", delete_asset),
                    web.post("/shutdown", shutdown),
                    web.get("/analytics", analytics),
                    web.get("/models", models_status), web.post("/models/download", models_download),
                    web.static("/assets", ROOT / "web")])
    video = VideoStudio(COMFY / "ComfyUI" / "models", INPUT, OUTPUT, comfy, cancel_prompt)
    video.register(app)
    if DESKTOP_INSTANCE and tunnel is None:
        gate = UpdateGate(video)
        app.middlewares.append(gate.track)
        app.add_routes([web.get("/update/status", gate.status),
                        web.post("/update/prepare", gate.reserve),
                        web.post("/update/release", gate.reserve)])
    if tunnel:
        app[TUNNEL] = tunnel
        app.router.add_get("/quick-tunnel", tunnel.details)
    return app


async def run():
    if not (COMFY / "ComfyUI" / "custom_nodes" / "ComfyUI-Kandinsky-ImageSR2" / "__init__.py").is_file():
        raise RuntimeError("Install NidAll/ComfyUI-Kandinsky-ImageSR2 in ComfyUI/custom_nodes.")
    for directory in (INPUT, OUTPUT, ROOT / ".runtime" / "user", ROOT / ".runtime" / "temp"):
        directory.mkdir(parents=True, exist_ok=True)
    node_paths = ROOT / ".runtime" / "comfy_node_paths.yaml"
    node_paths.write_text(json.dumps({"xync": {"custom_nodes": str(ROOT / "comfy_nodes")}}), encoding="utf-8")

    tunnel = (QuickTunnel(login=os.environ.get("UPSCALE_TUNNEL_LOGIN") != "0")
              if not DESKTOP_INSTANCE and os.environ.get("UPSCALE_QUICK_TUNNEL") == "1" else None)
    app = create_app(tunnel)
    async with ClientSession(timeout=ClientTimeout(total=15), trust_env=False) as http:
        state = app[STATE] = {"http": http, "thumbnails": asyncio.Semaphore(2), "photo_lock": asyncio.Lock()}
        runner = web.AppRunner(app)
        await runner.setup()
        tunnel_task = None
        try:
            await web.TCPSite(runner, "127.0.0.1", PORT).start()
            try:
                _, writer = await asyncio.open_connection("127.0.0.1", ENGINE_PORT)
            except OSError:
                pass
            else:
                writer.close()
                await writer.wait_closed()
                raise RuntimeError(f"Port {ENGINE_PORT} is already in use.")
            with (ROOT / "comfy.log").open("wb") as log:
                state["engine"] = subprocess.Popen(
                    [sys.executable, "-s", "ComfyUI/main.py", "--windows-standalone-build",
                     "--listen", "127.0.0.1", "--port", str(ENGINE_PORT), "--disable-auto-launch",
                     "--offline", "--disable-assets", "--database-url", "sqlite:///:memory:",
                     "--extra-model-paths-config", str(node_paths),
                     "--disable-all-custom-nodes", "--whitelist-custom-nodes", "ComfyUI-Kandinsky-ImageSR2",
                     "xync_deblur", "ComfyUI_Nvidia_VFX_Nodes",
                     "--input-directory", str(INPUT), "--output-directory", str(OUTPUT),
                     "--user-directory", str(ROOT / ".runtime" / "user"),
                     "--temp-directory", str(ROOT / ".runtime" / "temp")],
                    cwd=COMFY, env={**os.environ, "AIOHTTP_NOSENDFILE": "1"},
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
            print(f"Xync-image-upscale is running at {URL}. Press Ctrl+C to stop.", flush=True)
            if tunnel:
                await web.TCPSite(runner, "127.0.0.1", 0).start()
                tunnel.port = next(port for _, port in runner.addresses if port != PORT)
                tunnel_task = asyncio.create_task(tunnel.run(ROOT / ".runtime" / "cloudflared.log"))
            if not DESKTOP_INSTANCE and os.environ.get("UPSCALE_SKIP_BROWSER") != "1":
                await asyncio.to_thread(webbrowser.open_new, URL)
            # Runs until Ctrl+C or POST /shutdown (Stop Server.bat or the app's Stop button).
            state["stop"] = asyncio.Event()
            await state["stop"].wait()
            print("Stopping Xync-image-upscale...", flush=True)
        finally:
            if tunnel_task:
                tunnel_task.cancel()
                await asyncio.gather(tunnel_task, return_exceptions=True)
            await runner.cleanup()
            engine = state.get("engine")
            if engine and engine.poll() is None:
                engine.terminate()
                engine.wait()


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass
    except (OSError, RuntimeError) as error:
        sys.exit(str(error))
