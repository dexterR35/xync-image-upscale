"""On-demand downloads of completed studio PNGs."""
import asyncio
from functools import partial
import logging
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import uuid

from aiohttp import web
from PIL import PngImagePlugin

import previews


ROOT = Path(__file__).resolve().parent
AV1GPU = ROOT / ".runtime" / "av1gpu-0.13.0" / "av1gpu.exe"
WEBP_EDGE = 16383


def export_sizes(path):
    # Only called with validated studio output paths. Read IHDR even for 22K results.
    with PngImagePlugin.PngImageFile(path) as image:
        width, height = image.size
    sizes = {}
    for fmt in ("avif", "webp"):
        w, h = width, height
        edge = max(w, h)
        if fmt == "webp" and edge > WEBP_EDGE:
            w = max(1, round(width * WEBP_EDGE / edge))
            h = max(1, round(height * WEBP_EDGE / edge))
        sizes[fmt] = {"width": w, "height": h, "bytes": max(1024, 990000 * w * h // (3840 * 2160))}
    return sizes


def write_avif(source, output, quality):
    if not AV1GPU.is_file():
        raise ValueError("Run Xync Upscale Setup to repair the AVIF encoder.")
    run = subprocess.run(
        [str(AV1GPU), "--preset", "slow", "--tune", "iq", "--depth", "10",
         "--alpha-quality", "100", "--quality", str(quality), str(source), str(output)],
        capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if run.returncode:
        logging.error("AVIF encoder failed: %s", run.stderr[-2000:].decode(errors="replace"))
        raise ValueError("GPU AVIF export failed. Check free GPU memory and the server log.")


def choose_encoding(write, output, budget, mode):
    if mode == "quality":
        write(output, 95)
        return output.read_bytes()
    # Keep the best measured candidate while searching the quality scale.
    low, high = 0, 100
    best = None
    while low <= high:
        quality = (low + high) // 2
        write(output, quality)
        if output.stat().st_size <= budget:
            best = output.read_bytes()
            low = quality + 1
        else:
            high = quality - 1
    if best is None:
        raise ValueError("This image exceeds its size target even at minimum quality. Choose High quality to export it.")
    return best


def encode(path, fmt, spec, mode):
    with TemporaryDirectory(prefix="upscale-export-") as directory:
        output = Path(directory) / ("result." + fmt)
        if fmt == "avif":
            with PngImagePlugin.PngImageFile(path) as header:
                profiled = "icc_profile" in header.info
            if profiled:  # The encoder drops color profiles, so give it sRGB pixels.
                converted = Path(directory) / "avif-source.png"
                previews.save_srgb(path, converted)
                path = converted
            return choose_encoding(partial(write_avif, path), output, spec["bytes"], mode)
        size = spec["width"], spec["height"]
        with PngImagePlugin.PngImageFile(path) as header:
            oversized = header.size != size
        if oversized:
            resized = Path(directory) / "webp-source.png"
            previews.resize_for_webp(path, resized, size)
            path = resized
        with PngImagePlugin.PngImageFile(path) as source:
            pixels = source
            transparent = "A" in source.getbands() or "transparency" in source.info
            mode_needed = "RGBA" if transparent else "RGB"
            if source.mode != mode_needed:
                pixels = source.convert(mode_needed)

            def write(filename, quality):
                pixels.save(filename, "WEBP", quality=quality, method=6, alpha_quality=100,
                            icc_profile=source.info.get("icc_profile", b""))

            return choose_encoding(write, output, spec["bytes"], mode)


class Exports:
    """Keep long encodes outside HTTP request timeouts and bound concurrent memory use."""
    def __init__(self):
        self.active = None
        self.jobs = {}

    def start(self, path, fmt, spec, mode):
        if self.active and not self.active.done():
            raise web.HTTPConflict(text="Another export is running. Try again when it finishes.")
        token = uuid.uuid4().hex
        job = {"state": "encoding", "filename": path.stem + "." + fmt}
        self.jobs[token] = job

        async def run():
            try:
                job["data"] = await asyncio.to_thread(encode, path, fmt, spec, mode)
                job.update(state="ready", size=len(job["data"]))
            except ValueError as error:
                job.update(state="failed", message=str(error))
            except Exception:
                logging.exception("Export failed for %s", path.name)
                job.update(state="failed", message="Export failed. Check the server log.")
            finally:
                asyncio.get_running_loop().call_later(300, self.jobs.pop, token, None)

        # Keep at most two prior downloads available for retries.
        while len(self.jobs) > 3:
            del self.jobs[next(iter(self.jobs))]
        self.active = asyncio.create_task(run())
        return web.json_response({"id": token}, status=202)

    async def get(self, request):
        job = self.jobs.get(request.match_info["id"])
        if job is None:
            raise web.HTTPNotFound(text="This export expired. Export the image again.")
        if request.query.get("download") == "1" and job["state"] == "ready":
            filename = job["filename"]
            return web.Response(body=job["data"], content_type="image/" + filename.rsplit(".", 1)[1],
                                headers={"Content-Disposition": f'attachment; filename="{filename}"',
                                         "Cache-Control": "no-store"})
        return web.json_response({k: v for k, v in job.items() if k != "data"},
                                 headers={"Cache-Control": "no-store"})

    async def cleanup(self, app):
        if self.active:
            await self.active
        self.jobs.clear()
