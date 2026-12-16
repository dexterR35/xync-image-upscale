from pathlib import Path
import re
from string import Template


WEB = Path(__file__).resolve().parent / "web"
PART = re.compile(r"<!-- workspace:(\w+) -->\s*(.*?)(?=<!-- workspace:|\Z)", re.DOTALL)
SLOTS = ("scripts", "tabs", "actions", "fields", "media", "canvas_extras", "exports",
         "bottom_tools", "extra_zoom", "dialogs")


def workspace_page(video=False, desktop=False):
    if video:
        page = {
            "title": "Xync Video Upscale", "brand": " Video Upscale", "switch_url": "/", "switch_label": "Image tools",
            "model_status": "/video/models", "model_download": "/video/models/download", "main_role": "",
            "media_type": "video", "media_article": "a", "accept": ".mp4,.mov,.mkv,.webm,.m4v",
            "source_formats": "MP4, MOV, MKV, WebM or M4V", "format_hint": "MP4, MOV, MKV, WebM or M4V",
            "submit_label": "Process full video",
        }
    else:
        page = {
            "title": "Xync-image-upscale", "brand": "-image-upscale", "switch_url": "/video",
            "switch_label": "Video upscale", "model_status": "/models", "model_download": "/models/download",
            "main_role": 'role="tabpanel" aria-labelledby="tool-upscale"', "media_type": "image", "media_article": "an",
            "accept": ".png,.jpg,.jpeg,.webp,.bmp,.avif", "source_formats": "PNG, JPEG, WebP, BMP or AVIF",
            "format_hint": "PNG, JPEG, WebP, BMP, AVIF · under 30 MB", "submit_label": "Upscale image",
        }
    if desktop and not video:
        page.update(title="Xync Upscale", brand=" Upscale")
    fragments = (WEB / ("video.html" if video else "index.html")).read_text(encoding="utf-8")
    page.update(dict.fromkeys(SLOTS, ""))
    page.update(PART.findall(fragments))
    template = (WEB / "workspace.html").read_text(encoding="utf-8")
    if desktop:
        template = template.replace("<body>", "<body data-desktop>", 1)
    return Template(template).substitute(page)
