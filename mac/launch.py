"""Private loopback session shared only with this launch's WKWebView."""
import asyncio
import logging
import os
from pathlib import Path
import secrets
import signal
import socket
import sys

# Strict Metal inference, including when started with a shell fallback setting.
os.environ["PYTORCH_ENABLE_MPS_FALLBACK"] = "0"

from aiohttp import web
from mac.backend import create_app
from mac.engine import KandinskyEngine


def secure(app, port):
    bootstrap = secrets.token_hex(32)
    key = secrets.token_hex(32)
    origin = f"http://127.0.0.1:{port}"

    @web.middleware
    async def authorize(request, handler):
        nonlocal bootstrap
        if request.host != f"127.0.0.1:{port}" or request.headers.get("Origin", origin) != origin:
            raise web.HTTPForbidden()
        if bootstrap and request.method == "GET" and request.path == "/start/" + bootstrap:
            bootstrap = None
            response = web.HTTPFound("/")
            response.set_cookie("xync", key, httponly=True, samesite="Strict", path="/")
            raise response
        if request.path.startswith("/start/") or not secrets.compare_digest(
                request.cookies.get("xync", "").encode(), key.encode()):
            raise web.HTTPForbidden()
        return await handler(request)

    async def protect(request, response):
        response.headers.update({
            "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                                       "img-src 'self' data: blob:; connect-src 'self' blob:; "
                                       "base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
        })

    app.middlewares.insert(0, authorize)
    app.on_response_prepare.append(protect)
    return origin + "/start/" + bootstrap


async def serve(engine, root):
    root.mkdir(exist_ok=True, parents=True, mode=0o700)
    app = create_app(root, engine)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        url = secure(app, listener.getsockname()[1])
        runner = web.AppRunner(app, access_log=None, shutdown_timeout=2)
        await runner.setup()
        try:
            await web.SockSite(runner, listener).start()
            stop = asyncio.Event()
            loop = asyncio.get_running_loop()
            loop.add_signal_handler(signal.SIGTERM, stop.set)
            loop.add_signal_handler(signal.SIGINT, stop.set)
            # Either a normal quit or an unexpected host crash closes this pipe.
            loop.add_reader(sys.stdin.fileno(), stop.set)
            print(url, flush=True)
            test = asyncio.create_task(engine.start())
            try:
                await stop.wait()
            finally:
                loop.remove_reader(sys.stdin.fileno())
                test.cancel()
                await asyncio.gather(test, return_exceptions=True)
        finally:
            await engine.close()
            await runner.cleanup()


if __name__ == "__main__":
    os.umask(0o077)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if sys.argv[1:]:
        from mac.worker import main
        raise SystemExit(main(sys.argv[1]))
    directory = Path.home() / "Library/Application Support/Xync Upscale for Mac"
    asyncio.run(serve(KandinskyEngine(directory), directory))
