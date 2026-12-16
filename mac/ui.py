"""Mac assets for the shared Xync image workspace."""
from functools import lru_cache
from pathlib import Path
import re
import sys

from workspace import workspace_page


ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
SHARED = {"components.js", "workbench.js", "queue.js", "studio.js", "style.css",
          "models-button.js", "models-button.css"}
MAC = {"mac.js", "mac.css"}


@lru_cache(maxsize=1)
def page() -> str:
    html = workspace_page(desktop=True)
    # Loading these tools would poll endpoints outside the Mac edition.
    html = re.sub(r'<script defer src="/assets/analytics\.js[^"]*"></script>', "", html)
    html = html.replace("</title>", " · Mac beta</title>\n  <link rel=\"icon\" href=\"data:,\">")
    html = html.replace('<script defer src="/assets/studio.js',
                        '<link id="xync-models-css" rel="stylesheet" href="/assets/models-button.css">\n'
                        '  <link rel="stylesheet" href="/assets/mac.css">\n'
                        '  <script defer src="/assets/mac.js"></script>\n'
                        '  <script defer src="/assets/studio.js')
    html = html.replace('<div id="upscale-deblur-options" hidden>', """<div id="upscale-deblur-options" hidden>
            <p class="hint">DeMoE deblurs on the CPU. Kandinsky upscales on Metal. DeMoE is for non-commercial use only.</p>
            <div id="mac-deblur-install">
              <label><input id="mac-deblur-terms" type="checkbox"> I confirm my use is non-commercial.</label>
              <button id="mac-deblur-download" type="button" disabled>Download DeMoE</button>
              <p id="mac-deblur-status" class="hint" role="status"></p>
            </div>""")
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
    # Keep the shared studio unchanged on disk. Mac stores the painted mask with its original.
    script = path.read_text(encoding="utf-8")
    hooks = {
        "\ncheckEngine();": "\nUI.startMacStudio();",
        'notes.value = job.notes || "";\n    protect.checked = false;':
            'notes.value = job.notes || "";\n    await UI.restoreMacProtection(job, current, true);'
            '\n    if (current !== selection) return;',
        'notes.value = item.notes || "";':
            'notes.value = item.notes || "";\n      await UI.restoreMacProtection(item, current, false);'
            '\n      if (current !== selection) return;',
    }
    for anchor, replacement in hooks.items():
        if script.count(anchor) != 1:
            raise RuntimeError(f"The Xync studio hook has changed: {anchor}")
        script = script.replace(anchor, replacement)
    return script.encode("utf-8")
