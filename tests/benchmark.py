"""Xync-image-upscale benchmark: upscales ONE image at growing sizes, up to a 270-megapixel 4x result.

Run it with the app running (Start Server.bat), using ComfyUI's Python:

    tests\\Run Benchmark.bat --image path\\to\\picture.png

Options:
    --image PATH   the picture to test (default: the most recent image in the input folder)
    --quick        stop before the two largest 4x tests
    --keep         keep the benchmark results (they are deleted by default)
    --out PATH     where to write the Markdown report (default: docs/BENCHMARK.md)

The same picture is used for every test. For the larger 4x tests it is first enlarged with a
Lanczos resize, so the 4x result reaches about 25, 68 and 270 megapixels. Every result is checked
for the exact expected size and that it is not blank.
"""
import argparse
import io
import json
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageOps, ImageStat, PngImagePlugin

ROOT = Path(__file__).resolve().parents[1]
# The embedded interpreter omits the repository root when running this script.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from photo_edits import grayscale_16bit

URL = "http://127.0.0.1:8012"

# (label, target OUTPUT megapixels or None for the original size, scale)
CASES = [
    ("Warm-up (loads the model)", None, "1"),
    ("1x enhance", None, "1"),
    ("2x upscale", None, "2"),
    ("4x upscale", None, "4"),
    ("4x upscale", 25, "4"),
    ("4x upscale", 68, "4"),
    ("4x maximum", 270, "4"),
]


def api(path, data=None, method=None, content_type="application/json"):
    request = urllib.request.Request(URL + path, data=data, method=method)
    if data is not None:
        request.add_header("Content-Type", content_type)
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.loads(response.read() or b"{}")


class VramSampler(threading.Thread):
    """Samples total GPU memory in use every 0.5 s with nvidia-smi."""

    def __init__(self):
        super().__init__(daemon=True)
        self.peak = 0
        self.running = True

    def run(self):
        while self.running:
            try:
                used = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                                      capture_output=True, text=True, timeout=5).stdout.split()[0]
                self.peak = max(self.peak, int(used))
            except (OSError, IndexError, ValueError, subprocess.SubprocessError):
                pass
            time.sleep(0.5)


def gpu_info():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
                             capture_output=True, text=True, timeout=5).stdout.splitlines()[0].split(", ")
        return {"name": out[0], "vram": out[1], "driver": out[2]}
    except (OSError, IndexError, subprocess.SubprocessError):
        return {"name": "unknown", "vram": "?", "driver": "?"}


def newest_input():
    images = [p for p in (ROOT / "input").glob("*.*")
              if not p.name.startswith("protect_") and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")]
    return max(images, key=lambda p: p.stat().st_mtime, default=None)


def load_source(path):
    with Image.open(path) as opened:
        source = ImageOps.exif_transpose(opened)
    if source.mode == "I;16":
        source, _ = grayscale_16bit(source)
    return source.convert("RGB")


def prepare(source, target_mp, factor):
    """PNG bytes of the source, enlarged (Lanczos) so the result reaches about target_mp megapixels."""
    image = source
    if target_mp:
        scale = (target_mp * 1e6 / int(factor) ** 2 / (image.width * image.height)) ** 0.5
        if scale > 1:
            image = image.resize((round(image.width * scale), round(image.height * scale)), Image.LANCZOS)
    data = io.BytesIO()
    image.save(data, "PNG", compress_level=1)
    return data.getvalue(), image.size


def run_case(label, payload, size, factor):
    in_w, in_h = size
    uploaded = api("/upload", payload, content_type="application/octet-stream")["image"]
    sampler = VramSampler()
    sampler.start()
    started = time.monotonic()
    running_since = None
    try:
        job = api("/jobs", json.dumps({"image": uploaded, "factor": factor, "creativity": 4,
                                       "notes": "benchmark", "source_name": "benchmark"}).encode())["id"]
        while True:
            state = api("/jobs/" + job)
            if state["state"] == "running" and running_since is None:
                running_since = time.monotonic()  # Exclude time spent behind other jobs.
            if state["state"] in ("complete", "failed", "cancelled"):
                break
            time.sleep(0.5)
    finally:
        sampler.running = False
    running_since = running_since or started
    seconds = time.monotonic() - running_since
    row = {"label": label, "factor": factor, "input": f"{in_w} × {in_h}", "wait": round(running_since - started, 1),
           "seconds": round(seconds, 1), "peak_vram_mb": sampler.peak, "status": state["state"]}
    if state["state"] != "complete":
        row["error"] = state.get("message", "")
        return row, None
    out_path = ROOT / "output" / state["name"]
    # Only the benchmark's own PNGs can exceed Pillow's default 178 MP limit.
    with PngImagePlugin.PngImageFile(out_path) as image:
        out_w, out_h = image.size
        expected = (in_w * int(factor), in_h * int(factor))
        small = image.convert("RGB")
        small.thumbnail((256, 256))
        brightness = sum(ImageStat.Stat(small).mean) / 3
    row.update(output=f"{out_w} × {out_h}", out_mp=round(out_w * out_h / 1e6, 1),
               mp_per_s=round(out_w * out_h / 1e6 / seconds, 2), file_mb=round(out_path.stat().st_size / 2**20),
               size_ok=(out_w, out_h) == expected, not_blank=brightness > 2)
    return row, state["name"]


def fmt_time(seconds):
    return f"{seconds:.1f} s" if seconds < 60 else f"{int(seconds // 60)} min {round(seconds % 60)} s"


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--image")
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--keep", action="store_true")
    parser.add_argument("--out", default=str(ROOT / "docs" / "BENCHMARK.md"))
    args = parser.parse_args()
    try:
        status = api("/status")
    except OSError:
        sys.exit("The app is not running. Start it with Start Server.bat first.")
    if not status.get("ready"):
        sys.exit("The engine is not ready yet: " + status.get("message", ""))
    path = Path(args.image) if args.image else newest_input()
    if not path or not path.is_file():
        sys.exit("No test image. Pass one with --image.")
    source = load_source(path)

    gpu = gpu_info()
    print(f"GPU: {gpu['name']} ({gpu['vram']}), driver {gpu['driver']}")
    print(f"Image: {path.name}, {source.width} × {source.height}")
    rows, outputs = [], []
    for label, target_mp, factor in CASES:
        if args.quick and target_mp and target_mp > 30:
            continue
        payload, size = prepare(source, target_mp, factor)
        print(f"- {label}: {size[0]} × {size[1]} at {factor}x ...", flush=True)
        try:
            row, name = run_case(label, payload, size, factor)
        except OSError as error:
            row, name = {"label": label, "factor": factor, "status": "error", "error": str(error)}, None
        rows.append(row)
        if name:
            outputs.append(name)
        print("  " + json.dumps(row, ensure_ascii=False), flush=True)

    passed = [r for r in rows if r["status"] == "complete" and r.get("size_ok") and r.get("not_blank")]
    lines = [
        "# Benchmark",
        "",
        f"Run on {datetime.now():%Y-%m-%d %H:%M} with `tests/benchmark.py`, using one picture "
        f"({source.width} × {source.height}) for every test.",
        "",
        f"- **GPU:** {gpu['name']}, {gpu['vram']}, driver {gpu['driver']}",
        "- **Settings:** app defaults (full BF16 model, reference decode, 1 tile at a time, 25% overlap, Creativity 4)",
        f"- **Result:** {len(passed)} of {len(rows)} passed (exact output size, not blank)",
        "",
        "| Test | Input | Output | Run time | Speed | Peak VRAM | File | Result |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        ok = "✅" if r in passed else "❌ " + r.get("error", r["status"])
        lines.append(f"| {r['label']} | {r.get('input', '')} | {r.get('output', '')} ({r.get('out_mp', '')} MP) | "
                     f"{fmt_time(r['seconds']) if 'seconds' in r else ''} | {r.get('mp_per_s', '')} MP/s | "
                     f"{r.get('peak_vram_mb', 0) / 1024:.1f} GB | {r.get('file_mb', '')} MB | {ok} |")
    lines += ["", "Larger 4x inputs are the same picture enlarged with a Lanczos resize. Run time is from when the "
              "job reached the GPU to the finished PNG. The warm-up includes loading the model. Peak VRAM is the "
              "whole graphics card, including other programs.", ""]
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text("\n".join(lines), encoding="utf-8")
    print(f"\nReport written to {args.out}")

    if not args.keep:
        deleted = 0
        for name in outputs:
            try:
                api("/library/" + name, method="DELETE")
                deleted += 1
            except OSError as error:
                print(f"Could not delete {name}: {error}")
        print(f"Deleted {deleted} benchmark results.")
    sys.exit(0 if len(passed) == len(rows) else 1)


if __name__ == "__main__":
    main()
