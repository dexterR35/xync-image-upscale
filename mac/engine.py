"""Kandinsky-only Mac engine. Manage weights outside the signed application."""
import asyncio
import json
import logging
from pathlib import Path
import sys

from mac.weights import Store, CORE, DEBLUR


class KandinskyEngine:
    def __init__(self, directory: Path):
        self.stores = (Store(directory / "models", CORE), Store(directory / "models" / "demoe", DEBLUR))
        self.device = ""
        self.problem = ""
        self.checking = True
        self.download = None

    @property
    def downloading(self):
        return self.download is not None and not self.download.done()

    @property
    def ready(self):
        return bool(self.device) and not any(self.stores[0].missing())

    @property
    def deblur_available(self):
        return not any(self.stores[1].missing())

    @property
    def message(self):
        if self.problem:
            return self.problem
        core = self.stores[0]
        if self.checking:
            return "Checking Metal and installed models…"
        if core.state == "error":
            return core.message
        if core.state == "downloading":
            return core.message or "Downloading " + core.file
        if not self.ready:
            return "Click Download models to install Kandinsky ImageSR 2.0 and FLUX VAE."
        return self.device + " · Kandinsky ImageSR 2.0"

    def models(self, deblur=False):
        result = self.stores[deblur].status()
        if self.checking or (self.downloading and result["state"] != "downloading" and result["missing"]):
            result.update(state="downloading", message="Checking models…")
        return result

    def request_download(self, deblur=False):
        store = self.stores[deblur]
        if self.problem:
            return dict(self.models(deblur), state="error", message=self.problem)
        if not self.checking and not self.downloading and any(store.missing()):
            store.state = "downloading"
            self.download = asyncio.create_task(self._download(store))
        return self.models(deblur)

    async def _download(self, store):
        try:
            await store.download()
        except Exception as exc:
            logging.exception("Model download failed")
            store.state = "error"
            store.message = str(exc) if isinstance(exc, RuntimeError) else "Cannot save model. Check disk space and permissions."

    async def close(self):
        if self.download is not None:
            self.download.cancel()
            await asyncio.gather(self.download, return_exceptions=True)

    async def start(self):
        try:
            for store in self.stores:
                await store.scan()
            self.device = await asyncio.wait_for(self._worker("--probe"), 100)
            if not self.device:
                raise RuntimeError("Metal failed to confirm readiness.")
            logging.info("Kandinsky backend ready on %s", self.device)
        except Exception as exc:
            logging.exception("Kandinsky startup failed")
            self.problem = str(exc) if isinstance(exc, RuntimeError) else "Kandinsky startup failed. See View → Show Engine Log."
            self.device = ""
        finally:
            self.checking = False

    async def _worker(self, action, settings=None, progress=None):
        cmd = [sys.executable]
        if not getattr(sys, "frozen", False):
            cmd += ["-m", "mac.launch"]
        child = await asyncio.create_subprocess_exec(*cmd, action, stdin=asyncio.subprocess.PIPE,
                                                     stdout=asyncio.subprocess.PIPE)
        error, device = "", ""
        try:
            if settings:
                child.stdin.write(json.dumps(settings, default=str).encode("utf-8"))
                await child.stdin.drain()
            child.stdin.close()
            async for line in child.stdout:
                tag, _, value = line.decode("utf-8", "replace").strip().partition(" ")
                if tag == "READY":
                    device = value
                elif tag == "PROGRESS" and progress is not None:
                    progress(int(value))
                elif tag == "ERROR":
                    error = value
            code = await child.wait()
            if code or error:
                raise RuntimeError(error or f"Kandinsky stopped (exit {code}). See View → Show Engine Log.")
            return device
        finally:
            if child.returncode is None:
                try:
                    child.kill()
                except ProcessLookupError:
                    pass
                await child.wait()

    async def run(self, source, destination, factor, progress, *, creativity=4, mask=None,
                  creativity_protect=2, feather_px=24, chroma_denoise=False,
                  deblur_mode=None, deblur_order=None):
        if not self.ready:
            raise RuntimeError(self.message)
        if deblur_order and not self.deblur_available:
            raise RuntimeError("Download the optional DeMoE model first.")
        await self._worker("--render", dict(
            models=self.stores[0].path, demoe=self.stores[1].path, source=source,
            destination=destination, factor=factor, creativity=creativity, mask=mask,
            creativity_protect=creativity_protect, feather_px=feather_px,
            chroma_denoise=chroma_denoise, deblur_order=deblur_order, deblur_mode=deblur_mode,
        ), progress)
