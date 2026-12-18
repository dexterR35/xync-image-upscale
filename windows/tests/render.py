"""Exercise an installed desktop backend with a synthetic image and temporary media."""
import asyncio
import io
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import uuid

import aiohttp
from PIL import Image, ImageStat


async def verify(app, temporary):
    with socket.socket() as frontend, socket.socket() as backend:
        for sock in (frontend, backend):
            sock.bind(("127.0.0.1", 0))
        os.environ.update(XYNC_INSTANCE=uuid.uuid4().hex, XYNC_PORT=str(frontend.getsockname()[1]),
                          XYNC_ENGINE_PORT=str(backend.getsockname()[1]))
    sys.path.insert(0, str(app))
    import server
    if server.ROOT != app:
        raise RuntimeError("The test did not load the installed application.")
    server.INPUT = temporary / "input"
    server.OUTPUT = temporary / "output"
    server.ANALYTICS = temporary / "analytics.jsonl"

    task = asyncio.create_task(server.run())
    try:
        async with aiohttp.ClientSession(base_url=server.URL, raise_for_status=True) as http:
            async def api(method, path, **kwargs):
                async with http.request(method, path, **kwargs) as result:
                    if path == "/status" and result.headers.get("X-Xync-Instance") != server.DESKTOP_INSTANCE:
                        raise RuntimeError("Unexpected server on test port.")
                    return await result.json()

            async with asyncio.timeout(240):
                while True:
                    if task.done():
                        await task
                        raise RuntimeError("Test server exited during startup.")
                    try:
                        status = await api("GET", "/status")
                        if status["ready"]:
                            break
                        if not status["message"].startswith("Starting"):
                            raise RuntimeError(status["message"])
                    except aiohttp.ClientConnectorError:
                        pass
                    await asyncio.sleep(1)

            if "--queue-ui" in sys.argv:
                # Drive the installed workspace through a private WebView2 profile.
                runner = Path(__file__).parent / "queue" / "Test-Queue.ps1"
                child = await asyncio.create_subprocess_exec(
                    "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(runner),
                    "-LiveOrigin", server.URL, *(["-KeepRun"] if "--snapshots" in sys.argv else []),
                )
                if await child.wait():
                    raise RuntimeError("The live queue navigation test failed.")
                results = list(server.OUTPUT.glob("Upscale_*.png"))
                if len(results) != 1:
                    raise RuntimeError("The queue should produce exactly one result across page loads.")
                with Image.open(results[0]) as image:
                    if image.size != (384, 256) or max(ImageStat.Stat(image.convert("RGB")).stddev) < 1:
                        raise RuntimeError("Expected a nonblank 384x256 output.")
                print("PASS one real 4x render across image, video, back and reload", flush=True)
                await api("POST", "/shutdown")
                await asyncio.wait_for(task, 30)
                return

            print("Engine ready. Checking models and rendering a 2x test image.", flush=True)
            test = Image.new("RGB", (192, 128))
            test.putdata([(x, y * 2, (x ^ y) % 256) for y in range(128) for x in range(192)])
            payload = io.BytesIO()
            test.save(payload, format="PNG")
            uploaded = await api("POST", "/upload", data=payload.getvalue())
            job = await api("POST", "/jobs", json={"image": uploaded["image"], "factor": "2"})
            async with asyncio.timeout(300):
                while True:
                    result = await api("GET", "/jobs/" + job["id"])
                    if result["state"] == "complete":
                        break
                    if result["state"] in ("failed", "cancelled"):
                        raise RuntimeError(result.get("message", "Render failed."))
                    await asyncio.sleep(1)

            with Image.open(server.OUTPUT / result["name"]) as image:
                if image.size != (384, 256) or max(ImageStat.Stat(image.convert("RGB")).stddev) < 1:
                    raise RuntimeError("Unexpected dimensions or empty output.")
                loader = json.loads(image.info["prompt"])["2"]["inputs"]
                if loader["model_name"] != "kandinsky-imagesr-2.0-bf16.safetensors" or loader["compute_dtype"] != "bfloat16":
                    raise RuntimeError("The completed prompt did not use the Kandinsky BF16 configuration.")
                print("PASS Kandinsky BF16, 192x128 -> 384x256, nonblank PNG.", flush=True)
            await api("POST", "/shutdown")
            await asyncio.wait_for(task, 30)
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="xync-render-") as directory:
        asyncio.run(verify(Path(sys.argv[1]).resolve(), Path(directory)))
