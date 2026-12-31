"""Install packages, test the GPU and import existing models. The app downloads missing models."""
import hashlib
import importlib
import json
import os
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import packages

APP = Path(__file__).resolve().parent
MODELS = APP.parent / "models"
STATUS = APP / "setup-status.txt"


def report(text, done=0, total=0):
    """Setup polls this file: progress in thousandths, text, process ID."""
    if total:
        text += f"    {done / 1e9:.2f} of {total / 1e9:.2f} GB"
    try:
        STATUS.write_text(f"{done * 1000 // total if total else 0}\n{text}\n{os.getpid()}\n", encoding="ascii", errors="replace")
    except OSError:
        pass  # Setup is reading the file. The next report replaces it.


def verify(path, entry):
    if not path.is_file() or path.stat().st_size != entry["size"]:
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == entry["sha256"]


def import_models(source):
    """Copy verified weights from an earlier installation."""
    if not source or not source.is_dir() or source.parent == source:
        return
    entries = json.loads((APP / "models.json").read_text())
    for entry in entries:
        target = MODELS / entry["path"]
        report("Importing " + target.name)
        if verify(target, entry):
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        for candidate in source.rglob(target.name):
            if candidate == target or candidate.stat().st_size != entry["size"]:
                continue
            partial = target.with_suffix(".import")
            try:
                shutil.copyfile(candidate, partial)
                if verify(partial, entry):
                    partial.replace(target)
                    break
            finally:
                partial.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        (APP / "setup-error.log").unlink(missing_ok=True)
        report("Checking installed packages")
        packages.install(report)
        importlib.invalidate_caches()  # site-packages may not have existed at startup
        report("Testing the graphics card")
        from checks import check_runtime
        check_runtime()
        import_models(Path(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1] else None)
    except Exception as error:
        (APP / "setup-error.log").write_text(str(error), encoding="utf-8")
        raise
    finally:
        STATUS.unlink(missing_ok=True)

