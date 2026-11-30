"""Xync-image-upscale benchmark: runs real upscales through the app and reports speed, VRAM and output checks.

Run it with the app running (Start Server.bat), using ComfyUI's Python:

    ..\\ComfyUI_windows_portable_nvidia\\ComfyUI_windows_portable\\python_embeded\\python.exe tests\\benchmark.py

Options:
    --quick        skip the 270-megapixel 4x maximum test
    --keep         keep the benchmark outputs (they are deleted by default)
    --out PATH     where to write the Markdown report (default: docs/BENCHMARK.md)

It uses images from the input folder, picked by size, so the same command works on any PC.
"""
import argparse
import json
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageStat

ROOT = Path(__file__).resolve().parents[1]
Image.MAX_IMAGE_PIXELS = None  # our own outputs reach 270 MP; Pillow's default limit is 178 MP
URL = "http://127.0.0.1:8012"

# (label, wanted input size, factor). The closest input image by pixel count is used.
CASES = [
    ("Warm-up (loads the model)", (960, 960), "1"),
    ("1x enhance", (960, 960), "1"),
    ("2x upscale", (960, 960), "2"),
    ("4x portrait", (704, 1024), "4"),
    ("4x HD frame", (1672, 941), "4"),
    ("4x 4-megapixel photo", (2752, 1536), "4"),
    ("4x maximum (17 MP in, 270 MP out)", (5504, 3072), "4"),
]


def api(path, data=None, method=None, content_type="application/json"):
    request = urllib.request.Request(URL + path, data=data, method=method)
    if data is not None:
        request.add_header("Content-Type", content_type)
    with urllib.request.urlopen(request, timeout=60) as response:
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
                             capture_output=True, text=True, timeout=5).stdout.strip().split(", ")
        return {"name": out[0], "vram": out[1], "driver": out[2]}
    except (OSError, IndexError, subprocess.SubprocessError):
        return {"name": "unknown", "vram": "?", "driver": "?"}


def pick_input(size):
    """The input image whose pixel count is closest to the wanted size."""
    wanted = size[0] * size[1]
    best = None
    for path in (ROOT / "input").iterdir():
        if path.name.startswith("protect_") or path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
            continue
        try:
            with Image.open(path) as image:
                pixels = image.size[0] * image.size[1]
        except OSError:
            continue
        if best is None or abs(pixels - wanted) < abs(best[1] - wanted):
            best = (path, pixels)
    return best[0] if best else None


def run_case(label, path, factor):
    with Image.open(path) as image:
        in_w, in_h = image.size
    uploaded = api("/upload", path.read_bytes(), content_type="application/octet-stream")["image"]
    sampler = VramSampler()
    sampler.start()
    started = time.time()
    job = api("/jobs", json.dumps({"image": uploaded, "factor": factor, "creativity": 4,
                                   "notes": "benchmark", "source_name": "benchmark " + path.name}).encode())["id"]
    running_since = None
    try:
        while True:
            state = api("/jobs/" + job)
            if state["state"] == "running" and running_since is None:
                running_since = time.time()  # other people's jobs ahead of ours are not our run time
            if state["state"] in ("complete", "failed", "cancelled"):
                break
            time.sleep(0.5)
    finally:
        sampler.running = False
    finished = time.time()
    running_since = running_since or started
    seconds = finished - running_since
    row = {"label": label, "factor": factor, "input": f"{in_w}x{in_h}", "wait": round(running_since - started, 1),
           "seconds": round(seconds, 1), "peak_vram_mb": sampler.peak, "status": state["state"]}
    if state["state"] != "complete":
        row["error"] = state.get("message", "")
        return row, None
    out_path = ROOT / "output" / state["name"]
    with Image.open(out_path) as image:
        out_w, out_h = image.size
        expected = (in_w * int(factor), in_h * int(factor))
        image.draft("RGB", (512, 512))
        small = image.convert("RGB")
        small.thumbnail((256, 256))
        brightness = sum(ImageStat.Stat(small).mean) / 3
    row.update(output=f"{out_w}x{out_h}", out_mp=round(out_w * out_h / 1e6, 1),
               mp_per_s=round(out_w * out_h / 1e6 / seconds, 2), file_mb=round(out_path.stat().st_size / 2**20),
               size_ok=(out_w, out_h) == expected, not_blank=brightness > 2)
    return row, state["name"]


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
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

    gpu = gpu_info()
    print(f"GPU: {gpu['name']} ({gpu['vram']}), driver {gpu['driver']}")
    rows, outputs = [], []
    for label, size, factor in CASES:
        if args.quick and size[0] * size[1] > 10_000_000:
            continue
        path = pick_input(size)
        if path is None:
            print(f"- {label}: skipped, no input image")
            continue
        print(f"- {label}: {path.name} at {factor}x ...", flush=True)
        try:
            row, name = run_case(label, path, factor)
        except OSError as error:
            row, name = {"label": label, "factor": factor, "status": "error", "error": str(error)}, None
        rows.append(row)
        if name:
            outputs.append(name)
        print("  " + json.dumps(row), flush=True)

    passed = [r for r in rows if r["status"] == "complete" and r.get("size_ok") and r.get("not_blank")]
    lines = [
        "# Benchmark",
        "",
        f"Run on {datetime.now():%Y-%m-%d %H:%M} with `tests/benchmark.py`.",
        "",
        f"- **GPU:** {gpu['name']}, {gpu['vram']}, driver {gpu['driver']}",
        "- **Settings:** app defaults (full BF16 model, BF16 compute, reference decode, 1 tile at a time, 25% overlap, Creativity 4)",
        f"- **Result:** {len(passed)} of {len(rows)} runs passed (correct output size, not blank)",
        "",
        "| Test | Input | Output | Queue wait | Run time | Speed | Peak VRAM | File | Check |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        ok = "✅" if r in passed else "❌ " + r.get("error", r["status"])
        lines.append(f"| {r['label']} | {r.get('input', '')} | {r.get('output', '')} ({r.get('out_mp', '')} MP) | "
                     f"{r.get('wait', '')} s | {r.get('seconds', '')} s | {r.get('mp_per_s', '')} MP/s | {r.get('peak_vram_mb', '')} MB | "
                     f"{r.get('file_mb', '')} MB | {ok} |")
    lines += ["", "Run time is from when the job reached the GPU to the finished PNG, including saving; queue wait is time "
              "spent behind other people's jobs. The warm-up row includes loading "
              "the 8 GB model; later rows reuse it. Peak VRAM is the whole GPU, including other programs.", ""]
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text("\n".join(lines), encoding="utf-8")
    print(f"\nReport written to {args.out}")

    if not args.keep:
        for name in outputs:
            try:
                api("/library/" + name, method="DELETE")
            except OSError as error:
                print(f"Could not delete {name}: {error}")
        print(f"Deleted {len(outputs)} benchmark outputs.")
    sys.exit(0 if len(passed) == len(rows) else 1)


if __name__ == "__main__":
    main()
