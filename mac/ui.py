"""Mac assets for the shared Xync image workspace."""
from functools import lru_cache
from pathlib import Path
import re
import sys

from workspace import workspace_page


ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
SHARED = {"components.js", "workbench.js", "queue.js", "studio.js", "style.css"}
MAC = {"mac.js", "mac.css"}


@lru_cache(maxsize=1)
def page() -> str:
    html = workspace_page(desktop=True)
    # Loading these tools would poll endpoints outside the Mac edition.
    html = re.sub(r'<script defer src="/assets/(?:models-button|analytics)\.js[^"]*"></script>', "", html)
    html = html.replace("</title>", " · Mac beta</title>\n  <link rel=\"icon\" href=\"data:,\">")
    html = html.replace('<script defer src="/assets/studio.js',
                        '<link rel="stylesheet" href="/assets/mac.css">\n'
                        '  <script defer src="/assets/mac.js"></script>\n'
                        '  <script defer src="/assets/studio.js')
    return html.replace('title="Estimated upscale progress"', 'title="Upscale progress"')


@lru_cache(maxsize=len(MAC) + len(SHARED))
def asset(name: str) -> bytes:
    if name in MAC:
        return (ROOT / "mac" / name).read_bytes()
    if name not in SHARED:
        raise FileNotFoundError(name)
    path = ROOT / "web" / name
    if name != "studio.js":
        return path.read_bytes()
    # One platform hook at startup keeps the shared studio, queue, and Windows build intact.
    script = path.read_text(encoding="utf-8")
    if script.count("\ncheckEngine();") != 1:
        raise RuntimeError("The Xync studio startup hook has changed.")
    return script.replace("\ncheckEngine();", "\nUI.startMacStudio();").encode("utf-8")
