"""Install the pinned Python packages and tools listed in packages.json. Standard library only."""
import json
from pathlib import Path, PurePosixPath
import shutil
import tarfile
import zipfile

from modelhub import ModelHub

APP = Path(__file__).resolve().parent
RUNTIME = APP.parent / "runtime"
STAMPS = RUNTIME / ".packages"
DOWNLOADS = RUNTIME / ".downloads"
TARGETS = {
    "site-packages": RUNTIME / "Lib" / "site-packages",
    "preview-libs": APP / ".runtime" / "preview-libs",
    "av1gpu-0.13.0": APP / ".runtime" / "av1gpu-0.13.0",
}
# Build-time files and the video codec library are not needed to process images.
SKIP_SUFFIXES = (".lib", ".pdb", ".pyi", ".pyc")
SKIP_FOLDERS = ("torch/include/", "numpy/_core/include/", "cv2/opencv_videoio_ffmpeg")


def entries():
    return json.loads((APP / "packages.json").read_text(encoding="utf-8"))


def stamp(entry):
    return STAMPS / (entry["name"] + ".txt")


def installed(entry):
    try:
        return stamp(entry).read_text().strip() == entry["sha256"]
    except OSError:
        return False


def destination(entry, name):
    """Map an archive member to its path below the target folder, or None to skip it."""
    if entry.get("only") and not name.startswith(entry["only"]):
        return None
    name = name.removeprefix(entry.get("strip", ""))
    parts = PurePosixPath(name).parts
    if parts and parts[0].endswith(".data"):
        if len(parts) < 3 or parts[1] not in ("purelib", "platlib"):
            return None
        parts = parts[2:]
    name = "/".join(parts)
    if not parts or name.endswith(SKIP_SUFFIXES) or name.startswith(SKIP_FOLDERS):
        return None
    if ".." in parts or "\\" in name or ":" in name or name.startswith("/"):
        raise ValueError(f"Unsafe path in {entry['name']}: {name}")
    return name


def remove_previous(entry, root):
    """Delete the files recorded by another version, so stale modules cannot be imported."""
    for info in root.glob("*.dist-info"):
        project = info.name.removesuffix(".dist-info").rpartition("-")[0]
        if project.replace("_", "-").replace(".", "-").lower() != entry["name"]:
            continue
        record = info / "RECORD"
        if record.is_file():
            for line in record.read_text(encoding="utf-8").splitlines():
                path = (root / line.split(",")[0].strip('"')).resolve()
                if path.is_relative_to(root.resolve()):
                    path.unlink(missing_ok=True)
        shutil.rmtree(info, ignore_errors=True)


def members(path):
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            for item in archive.infolist():
                if not item.is_dir():
                    yield item.filename, item.file_size, lambda item=item: archive.open(item)
    else:
        with tarfile.open(path) as archive:
            for item in archive:
                if item.isfile():
                    yield item.name, item.size, lambda item=item: archive.extractfile(item)


def extract(entry, path, report):
    root = TARGETS[entry["dest"]]
    root.mkdir(parents=True, exist_ok=True)
    remove_previous(entry, root)
    written = 0
    for name, size, open_member in members(path):
        relative = destination(entry, name)
        if relative is None:
            continue
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        with open_member() as source, target.open("wb") as out:
            shutil.copyfileobj(source, out, 1024 * 1024)
        written += size
        report(written)


def install(report):
    """report(text, done, total) is called with bytes across every package."""
    todo = [entry for entry in entries() if not installed(entry)]
    total = sum(entry["size"] for entry in todo)
    finished = 0
    for entry in todo:
        archive = DOWNLOADS / (entry["name"] + ".archive")
        label = f"{entry['name']} {entry['version']}"
        hub = ModelHub(DOWNLOADS, [entry], target=lambda _: archive, present=lambda _: False)
        hub.start()
        while hub.thread and hub.thread.is_alive():
            report(f"Downloading {label}", finished + hub.state["done"], total)
            hub.thread.join(.4)
        if hub.state["state"] != "done":
            raise RuntimeError(f"{label}: {hub.state['message']}")
        finished += entry["size"]
        extract(entry, archive, lambda size: report(f"Installing {label} ({size / 1e6:.0f} MB)", finished, total))
        STAMPS.mkdir(parents=True, exist_ok=True)
        stamp(entry).write_text(entry["sha256"])
        archive.unlink()
    shutil.rmtree(DOWNLOADS, ignore_errors=True)
