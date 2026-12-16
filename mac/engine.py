"""Run the native Metal helper. All models and shaders are part of the signed app."""
import asyncio
import logging
from pathlib import Path
import tempfile

from PIL import Image

# RGB sample of an 8x6 deterministic test ramp after the original PyTorch network.
# Each value is one byte, sampled at a 29 byte stride from the 4x result.
REFERENCE = bytes([
    17,120,156,64,164,150,85,172,151,95,98,104,96,151,101,109,150,88,105,103,
    111,136,85,107,142,85,124,137,73,103,102,100,129,0,125,125,43,125,149,99,
    156,129,111,144,123,123,120,118,130,136,106,122,174,64,133,151,89,142,115,124,
    143,74,108,179,52,119,219,54,130,91,97,154,73,122,159,102,182,137,55,47,
])


async def _blocking(fn, *args):
    # Avoid racing temporary file removal against a thread that is still encoding PNG.
    work = asyncio.create_task(asyncio.to_thread(fn, *args))
    try:
        return await asyncio.shield(work)
    except asyncio.CancelledError:
        await work
        raise


def _prepare(path, raw):
    with Image.open(path, formats=("PNG",)) as image:
        raw.write_bytes(image.convert("RGB").tobytes())
        return image.size, image.getchannel("A") if "A" in image.getbands() else None


def _save(raw, destination, width, height, alpha):
    if raw.stat().st_size != width * height * 3:
        raise RuntimeError("The Metal engine returned incomplete pixels.")
    image = Image.frombytes("RGB", (width, height), raw.read_bytes())
    if alpha:
        image.putalpha(alpha.resize(image.size, Image.Resampling.LANCZOS))
    image.save(destination, format="PNG", compress_level=3)


class MetalEngine:
    def __init__(self, resources: Path):
        self.home = resources
        self.ready = False
        self.message = "Checking Metal and Real-ESRGAN…"

    async def _invoke(self, directory, w, h, factor, progress, mode="--metal"):
        proc = await asyncio.create_subprocess_exec(
            self.home / "XyncMetal", mode, self.home / "general.bin", self.home / "Xync.metallib",
            directory / "in.rgb", directory / "out.rgb", str(w), str(h), str(factor),
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE)
        async def errors():
            return (await proc.stderr.read()).decode("utf-8", "replace").strip()
        stderr = asyncio.create_task(errors())
        device = ""
        try:
            async for line in proc.stdout:
                msg = line.decode("utf-8", "replace").strip()
                if msg.startswith("DEVICE "):
                    device = msg[7:]
                elif msg.startswith("TILE "):
                    _, done, total = msg.split()
                    progress(3 + 92 * int(done) // int(total))
            code = await proc.wait()
            reason = await stderr
            if reason:
                logging.info("Metal helper: %s", reason[:3000])
            if code or not device:
                if "No Metal GPU" in reason:
                    raise RuntimeError("No compatible Metal GPU was detected. Check System Information → Graphics/Displays.")
                raise RuntimeError("Metal could not process the image. See View → Show Engine Log.")
            return device
        finally:
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                await proc.wait()
            await stderr

    async def self_test(self, mode="--metal"):
        with tempfile.TemporaryDirectory(prefix="xync-check-") as tmp:
            directory = Path(tmp)
            (directory / "in.rgb").write_bytes(bytes((i*37+19) % 256 for i in range(8*6*3)))
            gpu = await asyncio.wait_for(self._invoke(directory, 8, 6, 4, lambda _: None, mode), timeout=45)
            data = (directory / "out.rgb").read_bytes()
            if len(data) != 8*6*3*16 or max(abs(a-b) for a,b in zip(data[::29], REFERENCE)) > 3:
                raise RuntimeError("The test upscale did not match the reference image. Check the engine log.")
            return gpu

    async def start(self):
        try:
            name = await self.self_test()
        except Exception as exc:
            logging.exception("Metal startup check failed")
            self.message = str(exc) if isinstance(exc, RuntimeError) else "Metal startup failed. See View → Show Engine Log."
        else:
            logging.info("PASS Metal inference on %s", name)
            self.message = f"Metal · {name}"
            self.ready = True

    async def run(self, source, destination, factor, progress):
        if not self.ready:
            raise RuntimeError(self.message)
        with tempfile.TemporaryDirectory(prefix="xync-render-") as tmp:
            work = Path(tmp)
            progress(0)
            (w, h), alpha = await _blocking(_prepare, source, work / "in.rgb")
            progress(3)
            await self._invoke(work, w, h, factor, progress)
            await _blocking(_save, work / "out.rgb", destination, w*factor, h*factor, alpha)
            progress(99)
