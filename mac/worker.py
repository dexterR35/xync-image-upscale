"""Short-lived inference process. Cancellation reclaims the entire Metal context."""
import hashlib
import json
import os
from pathlib import Path
import platform
import sys
import tempfile
import traceback

os.environ["PYTORCH_ENABLE_MPS_FALLBACK"] = "0"

from PIL import Image
import torch

from mac.kandinsky import upscale, release
from mac.kandinsky_dit import _attention
from mac.weights import CORE, DEBLUR


def probe():
    if not torch.backends.mps.is_built():
        raise RuntimeError("The installed PyTorch runtime has no Metal support.")
    if not torch.backends.mps.is_available():
        raise RuntimeError("Kandinsky requires a supported Metal GPU. Check macOS and the Mac build you installed.")
    gpu = torch.device("mps")
    # Exercise the actual precisions used by the transformer and codec.
    x = torch.ones((1, 8, 1, 128), device=gpu, dtype=torch.float16)
    y = _attention(x, x, x).unsqueeze(1)
    z = torch.nn.functional.conv2d(y.float(), torch.ones(1, 1, 3, 3, device=gpu))
    if abs(z.mean().item() - 9) > .02:
        raise RuntimeError("The Metal runtime failed the Kandinsky operator check.")
    return gpu


def deblur_photo(image, directory, mode):
    # DeMoE uses operators unsupported by the Intel MPS backend. Run this
    # optional, explicitly CPU-labelled filter independently of Kandinsky.
    import deblur
    with tempfile.TemporaryDirectory(prefix="xync-demoe-") as tmp:
        safe = Path(tmp) / "demoe"
        safe.mkdir(mode=0o700)
        for spec in DEBLUR:
            data = (directory / spec.name).read_bytes()
            if hashlib.sha256(data).hexdigest() != spec.sha:
                raise RuntimeError("DeMoE verification failed. Reinstall the optional model.")
            (safe / spec.name).write_bytes(data)
        deblur.DIRECTORY = safe
        try:
            return deblur.restore(image, mode)[0]
        finally:
            deblur.load_model.cache_clear()


def run(request):
    gpu = probe()
    with Image.open(request["source"], formats=("PNG",)) as source:
        image = source.copy()
    order = request.get("deblur_order")
    if order == "before":
        image = deblur_photo(image, Path(request["demoe"]), request["deblur_mode"])
    paths = [Path(request["models"]) / entry.name for entry in CORE]
    def progress(pct):
        print(f"PROGRESS {pct}", flush=True)
    result = upscale(image, *paths, gpu, request["factor"], request["creativity"], progress,
                     mask=request.get("mask"), creativity_protect=request.get("creativity_protect", 2),
                     feather_px=request.get("feather_px", 24), chroma_denoise=request.get("chroma_denoise", False))
    if order == "after":
        release(gpu)
        result = deblur_photo(result, Path(request["demoe"]), request["deblur_mode"])
    result.save(request["destination"], format="PNG", compress_level=3)
    progress(99)


def main(action):
    torch.set_num_threads(min(4, torch.get_num_threads()))
    try:
        if action == "--check-runtime":
            if not torch.backends.mps.is_built():
                raise RuntimeError("PyTorch was built without Metal support.")
            # Hosted Macs may not expose a compatible GPU. Never report that
            # inference ran when a runner can only validate the app package.
            print(f"PASS Kandinsky runtime imports on {platform.machine()}, PyTorch {torch.__version__}")
            if torch.backends.mps.is_available():
                probe()
                print("PASS MPS convolution and attention")
            else:
                print("SKIP MPS operator test: runner has no supported device")
        elif action == "--probe":
            probe()
            print("READY Metal · " + ("Apple Silicon" if platform.machine() == "arm64" else "Intel Mac"))
        elif action == "--render":
            run(json.load(sys.stdin))
        else:
            raise ValueError("Unknown worker action")
    except Exception as error:
        traceback.print_exc(file=sys.stderr)
        if isinstance(error, (MemoryError, torch.cuda.OutOfMemoryError)) or "out of memory" in str(error).lower():
            reason = "Insufficient Metal memory for Kandinsky. Close GPU-intensive apps and try again."
        else:
            reason = (str(error) or "Kandinsky could not run. See View → Show Engine Log.").splitlines()[0][:240]
        print("ERROR " + reason, flush=True)
        return 1
    return 0
