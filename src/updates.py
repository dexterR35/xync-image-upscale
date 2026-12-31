"""Find, download and verify new versions published on GitHub. The desktop window runs the installer."""
import asyncio
import json
import logging
from pathlib import Path
import re
import threading
import urllib.request

from modelhub import ModelHub

ROOT = Path(__file__).resolve().parent
FOLDER = ROOT / ".runtime" / "update"
LAST_VERSION = ROOT / ".runtime" / "last-version.txt"
FEED = "https://api.github.com/repos/dexterR35/xync-image-upscale/releases?per_page=30"
DOWNLOADS = "https://github.com/dexterR35/xync-image-upscale/releases/download/"
SETUP = "Xync-Upscale-Setup-x64.exe"
INTERVAL = 6 * 3600
# A release sets its level with a hidden line in its description: <!-- update: required -->
LEVELS = ("optional", "recommended", "required")
LEVEL = re.compile(r"<!--\s*update:\s*(optional|recommended|required)\s*-->", re.I)


def parse(text):
    match = re.fullmatch(r"v?(\d{1,4})\.(\d{1,4})\.(\d{1,4})", str(text).strip())
    return tuple(map(int, match.groups())) if match else None


CURRENT = (ROOT / "version.txt").read_text(encoding="ascii").strip()


def notes(body):
    """The bullet points of a release description as plain text."""
    items = []
    for line in body.splitlines():
        if match := re.match(r"\s*[-*]\s+(.+)", line):
            text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", match[1])
            items.append(re.sub(r"\*\*|`", "", text).strip()[:300])
    return items[:12]


def setup_file(release, version):
    """The installer's download entry, or None if GitHub has no usable file or checksum for it."""
    for asset in release.get("assets") or []:
        digest, url, size = asset.get("digest") or "", asset.get("browser_download_url") or "", asset.get("size")
        if (asset.get("name") == SETUP and url.startswith(DOWNLOADS) and type(size) is int and size > 0
                and re.fullmatch(r"sha256:[0-9a-f]{64}", digest)):
            return {"path": f"Xync-Upscale-Setup-{version}.exe", "url": url, "size": size, "sha256": digest[7:]}
    return None


def newest(releases, current):
    """The latest installable release. Its level covers every version the user skipped."""
    newer = []
    for release in releases:
        number = parse(release.get("tag_name"))
        if number and number > parse(current) and not release.get("draft") and not release.get("prerelease"):
            newer.append((number, release))
    newer.sort(key=lambda item: item[0], reverse=True)
    for number, release in newer:
        version = ".".join(map(str, number))
        if entry := setup_file(release, version):
            passed = [(n, r) for n, r in newer if n <= number]
            found = [LEVEL.search(r.get("body") or "") for _, r in passed]
            level = max((LEVELS.index(match[1].lower()) for match in found if match), default=0)
            return {"version": version, "level": LEVELS[level], "size": entry["size"], "entry": entry,
                    "notes": [{"version": ".".join(map(str, n)), "items": notes(r.get("body") or "")}
                              for n, r in passed[:5]]}
    return None


class Updates:
    def __init__(self):
        self.lock = threading.Lock()
        self.available = None
        self.hub = None
        self.checked = False
        self.error = ""
        self.whats_new = None

    def remember_version(self):
        """Return True on the first start after an update."""
        try:
            previous = LAST_VERSION.read_text(encoding="ascii").strip()
        except OSError:
            previous = ""
        if previous != CURRENT:
            LAST_VERSION.parent.mkdir(parents=True, exist_ok=True)
            LAST_VERSION.write_text(CURRENT, encoding="ascii")
        return bool(parse(previous)) and parse(previous) < parse(CURRENT)

    def busy(self):
        return bool(self.hub and self.hub.thread and self.hub.thread.is_alive())

    def check(self, updated=False):
        with self.lock:
            try:
                request = urllib.request.Request(FEED, headers={
                    "User-Agent": "xync-update", "Accept": "application/vnd.github+json"})
                with urllib.request.urlopen(request, timeout=15) as response:
                    releases = json.loads(response.read(4 * 1024 * 1024))
                found = newest(releases, CURRENT)
                if updated:
                    self.whats_new = next((notes(r.get("body") or "") for r in releases
                                           if parse(r.get("tag_name")) == parse(CURRENT)), None)
                if not self.busy():
                    if not found or not self.available or found["entry"] != self.available["entry"]:
                        self.hub = ModelHub(FOLDER, [found["entry"]]) if found else None
                    self.available = found
                    self.clean()
                self.error = ""
            except (OSError, ValueError, AttributeError, TypeError) as error:
                logging.warning("Update check failed: %s", error)
                self.error = "Could not check for updates. Check your internet connection."
            self.checked = True

    def clean(self):
        """Remove installers of other versions. The one that just ran may still be open."""
        keep = self.available["entry"]["path"] if self.available else None
        for path in FOLDER.glob("Xync-Upscale-Setup-*"):
            if keep is None or path.name not in (keep, keep + ".download"):
                try:
                    path.unlink()
                except OSError:
                    pass  # The next check removes it.

    def status(self):
        available = self.available
        result = {"current": CURRENT, "checked": self.checked, "error": self.error, "available": None,
                  "whats_new": self.whats_new}
        hub = self.hub
        if available and hub:
            state = hub.status()
            result["available"] = {
                **{key: available[key] for key in ("version", "level", "size", "notes")},
                "state": state["state"], "message": state["message"], "ready": not state["missing"],
                "done": available["size"] - state["missing_bytes"],
            }
        return result

    def verified(self):
        """Check the installer again right before it runs."""
        available = self.available
        if not available or self.busy():
            return None
        path = FOLDER / available["entry"]["path"]
        from provision import verify
        if verify(path, available["entry"]):
            return available["version"]
        path.unlink(missing_ok=True)
        return None

    async def watch(self):
        updated = await asyncio.to_thread(self.remember_version)
        while True:
            await asyncio.to_thread(self.check, updated)
            updated = updated and bool(self.error)
            # Retry sooner when the PC was offline.
            await asyncio.sleep(900 if self.error else INTERVAL)
