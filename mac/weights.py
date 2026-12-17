"""Application Support model store. The app and its updater never own this directory."""
import asyncio
from dataclasses import dataclass
import hashlib
import json
import logging
from pathlib import Path
import shutil
import sys


@dataclass(frozen=True)
class Weight:
    name: str
    size: int
    sha: str
    url: str


def image_weights():
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    data = json.loads((root / "models.json").read_text(encoding="utf-8"))
    by_name = {Path(item["path"]).name: item for item in data}
    for name in ("kandinsky-imagesr-2.0-bf16.safetensors", "ae.safetensors"):
        item = by_name[name]
        yield Weight(name, item["size"], item["sha256"], item["url"])


CORE = tuple(image_weights())
# Same optional, pinned non-commercial component as Windows install.ps1.
BASE = "https://raw.githubusercontent.com/cidautai/DeMoE/b94965eff1889f99ed570cacd057d6501b1a1814/"
DEBLUR = (
    Weight("LICENSE", 20938, "47af901517d801751c0477a055c61ee18d571eddf73acc8d5423a83f56fcce57", BASE + "LICENSE"),
    Weight("DeMoE.py", 4722, "9052afa02cc8dc6e2d990ecf7356a0b4a994c85e5b6c8d665ddab9c73bf3030e", BASE + "archs/DeMoE.py"),
    Weight("arch_model.py", 3759, "1bbfa0bfcca0905b41b3bfd4cb7053b2c77ee6a2e6d34a320f494de34e15a8b6", BASE + "archs/arch_model.py"),
    Weight("arch_util.py", 2596, "4c1907331b1e74990b814030401c8435977116f46ddb1cbfca48cf6636f147d3", BASE + "archs/arch_util.py"),
    Weight("moeblocks.py", 2412, "c07ee117e413fd4ee9fbddfee63adb68bb3c220aa0da391250df6165441c372d", BASE + "archs/moeblocks.py"),
    Weight("DeMoE.pt", 80848778, "5b0aef148ffcb1a5572b4da6cbd33f86ed2e18639db28b46838aae46bcd011a5",
           "https://huggingface.co/Cidaut/DeMoE/resolve/af92959bafe437a32caefe312c5b897fdd5eab66/DeMoE.pt"),
)


def stamp(path):
    try:
        if path.is_symlink() or not path.is_file():
            return None
        s = path.stat()
    except (FileNotFoundError, PermissionError):
        return None
    return s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


async def verified(path, spec):
    initial = stamp(path)
    if initial is None or initial[1] != spec.size:
        return False
    checksum = hashlib.sha256()
    try:
        with path.open("rb") as source:
            while chunk := await asyncio.to_thread(source.read, 4 << 20):
                checksum.update(chunk)
    except FileNotFoundError:
        return False
    return initial == stamp(path) and checksum.hexdigest() == spec.sha


class Store:
    def __init__(self, path, specs):
        self.path = path
        self.specs = specs
        self.good = {}
        self.state = "idle"
        self.message = self.file = ""

    def missing(self):
        for spec in self.specs:
            saved = self.good.get(spec)
            if not saved or stamp(self.path / spec.name) != saved:
                yield spec

    def status(self):
        missing = list(self.missing())
        total = sum(s.size for s in self.specs)
        left = sum(s.size for s in missing)
        partial = 0
        for item in missing:
            st = stamp(self.path / (item.name + ".part"))
            if st:
                partial += min(st[1], item.size)
        return dict(state=self.state, missing=len(missing), missing_bytes=left-partial,
                    total=total, done=total-left+partial, file=self.file, message=self.message)

    async def scan(self):
        self.good.clear()
        self.state = "downloading"
        for spec in self.specs:
            self.file, self.message = spec.name, "Checking models…"
            path = self.path / spec.name
            try:
                if await verified(path, spec):
                    self.good[spec] = stamp(path)
            except OSError as error:
                # Leave unreadable weights unavailable for a user-initiated retry.
                # An optional DeMoE file must not prevent the Metal probe.
                logging.warning("Could not verify %s: %s", spec.name, error)
        self.file = self.message = ""
        self.state = "idle" if any(self.missing()) else "done"

    async def download(self):
        self.path.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.path.is_symlink():
            raise RuntimeError("The model folder cannot be a symbolic link.")
        self.state = "downloading"
        if shutil.disk_usage(self.path).free < self.status()["missing_bytes"] + (512 << 20):
            raise RuntimeError("Free some disk space for the models and retry.")
        for spec in list(self.missing()):
            self.file, self.message = spec.name, ""
            path = self.path / spec.name
            part = path.with_suffix(path.suffix + ".part")
            if path.is_symlink() or part.is_symlink() or (part.exists() and part.stat().st_nlink != 1):
                raise RuntimeError("Unsafe link in the model folder.")
            if not part.exists() or part.stat().st_size != spec.size:
                if part.exists() and part.stat().st_size > spec.size:
                    part.unlink()
                await self.transfer(spec, part)
            self.message = "Checking models…"
            if not await verified(part, spec):
                part.unlink(missing_ok=True)
                raise RuntimeError(f"Checksum failed for {spec.name}. Retry the download.")
            part.replace(path)
            self.good[spec] = stamp(path)
        self.file = self.message = ""
        self.state = "done"

    async def transfer(self, spec, part):
        # System curl uses the Mac's trust store, supports HTTP ranges and writes
        # directly to the partial file. -q must be first to ignore ~/.curlrc.
        for attempt in range(2):
            process = await asyncio.create_subprocess_exec(
                "/usr/bin/curl", "-q", "--fail", "--silent", "--show-error", "--location",
                "--proto", "=https", "--proto-redir", "=https", "--max-redirs", "8",
                "--connect-timeout", "25", "--speed-limit", "1024", "--speed-time", "90",
                "--max-filesize", str(spec.size), "--retry", "3", "--continue-at", "-",
                "--output", str(part), spec.url,
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL)
            try:
                code = await process.wait()
            finally:
                if process.returncode is None:
                    process.kill()
                    await process.wait()
            if code == 0:
                return
            if code in (33, 36) and not attempt:  # no HTTP Range support
                part.unlink(missing_ok=True)
                continue
            logging.warning("Model download %s failed (curl %s)", spec.name, code)
            raise RuntimeError(f"Could not download {spec.name} (curl {code}). Check your connection and retry.")
