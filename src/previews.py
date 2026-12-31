"""Screen-sized previews and visible detail crops of saved images."""
from functools import lru_cache
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
import threading

LIBS = Path(__file__).resolve().parent / ".runtime" / "preview-libs"
sys.path.append(str(LIBS))
os.environ.setdefault("VIPS_CONCURRENCY", "2")
_dll_directory = os.add_dll_directory(str(LIBS)) if os.name == "nt" and LIBS.is_dir() else None
import pyvips

# History files may be removed or replaced while the studio runs. Do not retain open files.
pyvips.cache_set_max(0)
EDGE = 3072
THUMBNAILS = LIBS.parent / "history-thumbnails"
# Images up to this size stay decoded in memory, so zoomed detail crops are instant.
# PNG has no random access: without this, each crop re-decodes the file from the top.
MEMORY_PIXELS = 200_000_000
_decoding = threading.Lock()  # one full decode at a time, so two requests never decode the same image twice


def dimensions(path):
    image = pyvips.Image.new_from_file(str(path)).autorot()
    return image.width, image.height


def resize_for_webp(path, destination, size):
    # Stream the oversized PNG through the resize before libwebp allocates its input.
    width, height = size
    image = pyvips.Image.thumbnail(str(path), width, height=height, size="force")
    image.pngsave(str(destination), compression=1)


def save_srgb(path, destination):
    image = pyvips.Image.new_from_file(str(path), access="sequential")
    image.icc_transform("srgb", embedded=True).pngsave(str(destination), compression=1, keep="none")


@lru_cache(maxsize=128)
def thumbnail(path, modified):
    cached = THUMBNAILS / (path.name + ".webp")
    try:
        if cached.stat().st_mtime_ns == modified:
            return cached.read_bytes()
    except OSError:
        pass
    image = pyvips.Image.thumbnail(str(path), 256, height=256, size="down")
    data = image.webpsave_buffer(Q=82, keep="icc")
    temporary = None
    try:
        THUMBNAILS.mkdir(exist_ok=True, parents=True)
        with NamedTemporaryFile(dir=THUMBNAILS, delete=False) as dest:
            temporary = Path(dest.name)
            dest.write(data)
        os.utime(temporary, ns=(modified, modified))
        temporary.replace(cached)
    except OSError:
        pass  # A read-only cache still allows the thumbnail to be served.
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return data


@lru_cache(maxsize=3)
def decoded(path, modified):
    """The whole image, decoded once and kept in memory (about 400 MB for 100 megapixels)."""
    return pyvips.Image.new_from_file(str(path), access="sequential").autorot().copy_memory()


def in_memory(path, modified):
    header = pyvips.Image.new_from_file(str(path))
    if header.width * header.height > MEMORY_PIXELS:
        return None
    with _decoding:
        return decoded(path, modified)


@lru_cache(maxsize=4)
def overview(path, modified):
    # Decoding into memory here also prepares the instant detail crops for this image.
    image = in_memory(path, modified)
    if image is None:
        image = pyvips.Image.thumbnail(str(path), EDGE, height=EDGE, size="down")
    else:
        image = image.thumbnail_image(EDGE, height=EDGE, size="down")
    return image.pngsave_buffer(compression=2, keep="icc")


def region(path, box, width=None):
    """The real pixels of one visible area, scaled down to at most `width` screen pixels wide."""
    image = in_memory(path, path.stat().st_mtime_ns)
    if image is None:
        image = pyvips.Image.new_from_file(str(path), access="sequential").autorot()
    x, y, w, h = box
    if w < 1 or h < 1 or x + w > image.width or y + h > image.height:
        raise ValueError("Detail crop is outside this image.")
    image = image.crop(x, y, w, h)
    scale = min(1, 4096 / max(w, h), (width or w) / w)
    if scale < 1:
        image = image.resize(scale)
    # Fast, lossless compression: these crops are screen sized and replaced on every pan or zoom.
    return image.pngsave_buffer(compression=1, keep="icc")
