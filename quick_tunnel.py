import asyncio
import base64
import re
import secrets
import subprocess

from aiohttp import web


TUNNEL_URL = re.compile(rb"https://[a-z0-9-]+\.trycloudflare\.com\b")


class QuickTunnel:
    username = "xync"

    def __init__(self, login=True):
        self.port = None
        self.url = None
        self.error = None
        # Without a login, anyone with the address can use the app. Shutdown, model downloads
        # and deleting results stay blocked for tunnel visitors either way (see server.trusted_requests).
        self.login = login
        self.password = secrets.token_urlsafe(24) if login else None
        self.authorization = None
        if login:
            credentials = f"{self.username}:{self.password}".encode("ascii")
            self.authorization = b"Basic " + base64.b64encode(credentials)

    def receives(self, request):
        address = request.transport.get_extra_info("sockname") if request.transport else None
        return address is not None and address[1] == self.port

    def authorize(self, request):
        origin = request.headers.get("Origin")
        if (not self.url or request.host != self.url.removeprefix("https://")
                or (origin and origin != self.url)):
            raise web.HTTPForbidden()
        if self.authorization is None:
            return
        authorization = request.headers.get("Authorization", "").encode("utf-8")
        if not secrets.compare_digest(authorization, self.authorization):
            raise web.HTTPUnauthorized(headers={"WWW-Authenticate": 'Basic realm="Xync Image Upscale"'})

    async def details(self, request):
        data = {"url": self.url, "error": self.error, "login": self.login}
        if self.url and self.login:
            data.update(username=self.username, password=self.password)
        return web.json_response(data, headers={"Cache-Control": "no-store"})

    async def run(self, log_path):
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            with log_path.open("wb") as log:
                process = await asyncio.create_subprocess_exec(
                    "cloudflared", "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{self.port}",
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    creationflags=flags,
                )
                try:
                    url = None
                    registered = False
                    async for line in process.stdout:
                        log.write(line)
                        log.flush()
                        if url is None and (match := TUNNEL_URL.search(line)):
                            url = match[0].decode("ascii")
                        if b"Registered tunnel connection" in line:
                            registered = True
                        if registered and url:
                            self.url = url
                    code = await process.wait()
                    self.error = f"cloudflared exited with code {code}. See {log_path}."
                finally:
                    self.url = None
                    if process.returncode is None:
                        try:
                            process.terminate()
                        except ProcessLookupError:
                            pass
                        await process.wait()
        except OSError as error:
            self.error = f"Could not start cloudflared: {error}"
