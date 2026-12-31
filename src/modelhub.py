"""Download, resume and verify packages and image models."""
import hashlib
import shutil
import threading
import time
import urllib.request
from pathlib import Path

CHUNK = 4 * 1024 * 1024
SPACE_CHECK_BYTES = 64 * 1024 * 1024
HEADROOM = 1024 ** 3  # keep 1 GB free on the disk


class Paused(Exception):
    pass


class ModelHub:
    def __init__(self, models_dir, entries, target=None, present=None):
        """target(entry) -> Path to write; present(entry) -> bool. Both default to <models_dir>/<path>."""
        self.models_dir = Path(models_dir)
        self.entries = entries
        self._target = target or (lambda entry: self.models_dir / entry["path"])
        self._present = present or self._default_present
        self.lock = threading.Lock()
        self.thread = None
        self.stopping = threading.Event()
        self.state = {"state": "idle", "file": None, "done": 0, "total": 0, "message": ""}

    def _default_present(self, entry):
        path = Path(self._target(entry))
        try:
            return path.is_file() and (not entry.get("size") or path.stat().st_size == entry["size"])
        except OSError:
            return False

    def _remaining(self, entry, *, disk=False):
        size = entry.get("size") or 0
        target = Path(self._target(entry))
        partial = target.with_name(target.name + ".download")
        try:
            saved = partial.stat().st_size
        except OSError:
            return size
        # An oversized partial will be truncated and downloaded again in place.
        if saved > size:
            return 0 if disk else size
        return size - saved

    def missing(self):
        return [entry for entry in self.entries if not self._present(entry)]

    def status(self):
        missing = self.missing()
        with self.lock:
            state = dict(self.state)
        if state["state"] == "done" and missing:
            state["state"] = "idle"
        return {
            **state,
            "models": [{"name": Path(e["path"]).name, "size": e.get("size"), "present": e not in missing} for e in self.entries],
            "missing": len(missing),
            "missing_bytes": sum(self._remaining(e) for e in missing),
        }

    def _disk_requirements(self, todo):
        # Check the destination volume of each model.
        volumes = {}
        for entry in todo:
            directory = Path(self._target(entry)).absolute().parent
            while not directory.exists() and directory != directory.parent:
                directory = directory.parent
            device = directory.stat().st_dev
            needed = volumes.get(device, (directory, 0))[1] + self._remaining(entry, disk=True)
            volumes[device] = (directory, needed)
        for directory, need in volumes.values():
            yield need, shutil.disk_usage(directory).free

    def start(self):
        with self.lock:
            if self.thread and self.thread.is_alive():
                return
            todo = self.missing()
            if not todo:
                self.state = {"state": "done", "file": None, "done": 0, "total": 0, "message": "All models are installed."}
                return
            try:
                for need, free in self._disk_requirements(todo):
                    if need and free < need + HEADROOM:
                        self.state = {"state": "error", "file": None, "done": 0, "total": need,
                                      "message": f"Not enough disk space: needs {need / 1e9:.1f} GB, {free / 1e9:.1f} GB free."}
                        return
            except OSError as error:
                self.state = {"state": "error", "file": None, "done": 0, "total": 0,
                              "message": f"Could not check free disk space: {error}"}
                return
            # _download counts whole files, including the bytes saved before a restart.
            total = sum(e.get("size") or 0 for e in todo)
            self.stopping.clear()
            self.state = {"state": "downloading", "file": None, "done": 0, "total": total, "message": ""}
            self.thread = threading.Thread(target=self._run, args=(todo,), daemon=True)
            self.thread.start()

    def pause(self):
        """Stop after the current chunk and keep the partial file for the next start."""
        self.stopping.set()
        if self.thread:
            self.thread.join(10)

    def _set(self, **changes):
        with self.lock:
            self.state.update(changes)

    def _run(self, todo):
        finished = 0
        try:
            for entry in todo:
                target = Path(self._target(entry))
                self._set(file=target.name)
                finished += self._download(entry, target, finished)
            self._set(state="done", file=None, message="All models are installed.")
        except Paused:
            self._set(state="idle", file=None, message="")
        except Exception as error:  # noqa: BLE001 - report any failure to the page, never crash the server
            self._set(state="error", message=str(error))

    def _download(self, entry, target, finished):
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + ".download")
        offset = part.stat().st_size if part.is_file() else 0
        expected = entry.get("size")
        if expected and offset > expected:
            offset = 0
        if not expected or offset != expected:
            request = urllib.request.Request(entry["url"], headers={"User-Agent": "xync-model-download"})
            if offset:
                request.add_header("Range", f"bytes={offset}-")
            with urllib.request.urlopen(request, timeout=60) as response:
                if offset and response.status != 206:
                    offset = 0  # server ignored the resume request: start over
                mode = "ab" if offset else "wb"
                last = 0.0
                with part.open(mode) as out:
                    done = offset
                    next_check = done + SPACE_CHECK_BYTES
                    while chunk := response.read(CHUNK):
                        if self.stopping.is_set():
                            raise Paused
                        if expected and done + len(chunk) > expected:
                            raise ValueError(f"{target.name}: download exceeds the expected size. Try again.")
                        if done >= next_check:
                            needed = expected - done if expected else len(chunk)
                            if shutil.disk_usage(target.parent).free < HEADROOM + needed:
                                raise OSError("Not enough disk space. Free some space and try again to resume.")
                            next_check = done + SPACE_CHECK_BYTES
                        out.write(chunk)
                        done += len(chunk)
                        if time.monotonic() - last > 0.5:
                            self._set(done=finished + done)
                            last = time.monotonic()
        size = part.stat().st_size
        if entry.get("size") and size != entry["size"]:
            raise ValueError(f"{target.name}: downloaded {size} bytes, expected {entry['size']}. Try again to resume.")
        sha = (entry.get("sha256") or "").lower()
        if len(sha) == 64:
            self._set(message=f"Checking {target.name}…")
            digest = hashlib.sha256()
            with part.open("rb") as data:
                while block := data.read(CHUNK):
                    digest.update(block)
            if digest.hexdigest() != sha:
                part.unlink()
                raise ValueError(f"{target.name} failed its SHA-256 check and was deleted. Try again.")
        part.replace(target)
        self._set(message="", done=finished + size)
        return size
