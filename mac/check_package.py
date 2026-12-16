"""Opt-in end-to-end render on Metal using the actual packaged XyncEngine.

Requires about 9 GB free. The first run downloads both standard weights via
the same resumable store as the Models button. No files enter the app bundle.
"""
import asyncio
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from PIL import Image, ImageChops, ImageStat

from mac.weights import CORE, Store


async def prepare(directory):
    store = Store(directory, CORE)
    await store.scan()
    if any(store.missing()):
        print(f"Downloading {store.status()['missing_bytes']} bytes", flush=True)
        await store.download()
    if any(store.missing()):
        raise RuntimeError("The installed weights failed verification.")
    print("PASS both Windows-compatible model hashes", flush=True)


def check(exe, models):
    started = time.monotonic()
    subprocess.run([exe, "--probe"], check=True, timeout=100)
    asyncio.run(prepare(models))
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        source = root / "input.png"
        destination = root / "output.png"
        # One 1024px output tile. Exercise the app's standard Balanced 2× job.
        x = Image.linear_gradient("L").resize((512, 512))
        y = x.transpose(Image.Transpose.ROTATE_90)
        image = Image.merge("RGBA", (x, y, ImageChops.difference(x, y), x))
        image.save(source)
        request = dict(models=str(models), source=str(source), destination=str(destination),
                       factor=2, creativity=4, chroma_denoise=True)
        subprocess.run([exe, "--render"], input=json.dumps(request), text=True, timeout=950, check=True)
        with Image.open(destination, formats=("PNG",)) as output:
            assert output.size == (1024, 1024) and output.mode == "RGBA"
            assert output.getchannel("A").tobytes() == x.resize(output.size, Image.Resampling.LANCZOS).tobytes()
            result = output.convert("RGB")
            assert min(ImageStat.Stat(result).stddev) > 5
            assert result.tobytes() != image.convert("RGB").resize(output.size, Image.Resampling.BICUBIC).tobytes()
        print(f"PASS packaged Metal Kandinsky 512×512 → 1024×1024, chroma, alpha ({time.monotonic()-started:.1f}s)",
              flush=True)


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
