"""Exercise the actual packaged inference executable, queue and live PNG download.

On hosted Macs without GPU access, the same shader is compiled independently
as a SIMD test. Production always requires a successful Metal computation.
"""
import asyncio
import io
from pathlib import Path
import tempfile
import sys
import socket
import uuid

import aiohttp
from aiohttp import web
from PIL import Image

from mac.backend import create_app
from mac.engine import MetalEngine, REFERENCE
from mac.launch import secure


class DiagnosticEngine(MetalEngine):
    async def _invoke(self, directory, w, h, factor, progress, mode="--reference"):
        return await super()._invoke(directory, w, h, factor, progress, mode)


async def probe(root, resources, native_metal):
    engine = MetalEngine(resources) if native_metal else DiagnosticEngine(resources)
    engine.ready = True
    data = bytes((37*i+19)%256 for i in range(8*6*3))
    fixture = Image.frombytes("RGB", (8,6), data)
    fixture.putalpha(183)
    payload = io.BytesIO()
    fixture.save(payload, format="PNG")
    app = create_app(root, engine)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = secure(app, sock.getsockname()[1])
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        try:
            await web.SockSite(runner, sock).start()
            base = url.split("/start/")[0]
            key = {"X-Xync-Client": uuid.uuid4().hex}
            async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True), headers=key) as http:
                assert (await http.get(base+"/status")).status == 403
                assert (await http.get(url)).status == 200
                assert (await http.get(url)).status == 403
                assert (await http.get(base+"/library", headers={"Origin": "https://example.com"})).status == 403
                upload = await http.post(base+"/upload", data=payload.getvalue())
                name = (await upload.json())["image"]
                for factor in ("1","2","4"):
                    response = await http.post(base+"/jobs", json={"factor":factor,"image":name})
                    response.raise_for_status()
                async with asyncio.timeout(90):
                    while True:
                        jobs = (await (await http.get(base+"/queue")).json())["jobs"]
                        assert len(jobs)==3
                        if not any(j["state"] in {"queued","running"} for j in jobs):
                            break
                        await asyncio.sleep(.1)
                for job in jobs:
                    assert job["state"]=="complete", job
                    factor = int(job["factor"])
                    async with http.get(base+job["url"]+"?download=1") as png:
                        png.raise_for_status()
                        image = Image.open(io.BytesIO(await png.read()))
                        assert image.size==(8*factor,6*factor) and image.getchannel("A").getextrema()==(183,183)
                        pixels = image.convert("RGB").tobytes()
                        if factor==4:
                            assert max(abs(a-b) for a,b in zip(pixels[::29],REFERENCE))<=3
                        if factor==2:
                            ref = [15,90,120,110,110,130,170,88,123,166,84,127,151,66,47,148,110,
                                   101,118,172,98,117,149,128,103,106,164,92,76,158,92,150,153,105]
                            assert max(abs(a-b) for a,b in zip(pixels[::17],ref))<=3
                        print("PASS", "Metal" if native_metal else "SIMD reference", factor,
                              "x image, alpha, queue and PNG export", flush=True)
        finally:
            await runner.cleanup()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as test:
        asyncio.run(probe(Path(test), Path(sys.argv[1]), "--metal" in sys.argv))
