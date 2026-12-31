"""Run the development server against disposable test data and installed weights."""
import asyncio
import os
from pathlib import Path
import sys

project = Path(__file__).resolve().parents[1]
# Set XYNC_APP when Xync Upscale is installed in another folder.
studio = Path(os.environ.get("XYNC_APP") or Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Xync Upscale")
libs = studio / "app" / ".runtime" / "preview-libs"
sys.path[:0] = [str(project / "src"), str(libs)]
dll = os.add_dll_directory(str(libs))
os.environ["XYNC_INSTANCE"] = "image-test"
os.environ["XYNC_PORT"] = "17812"

import provision
import previews
provision.MODELS = studio / "models"
import server
scratch = project / "test" / "scratch"
server.INPUT = scratch / "input"
server.OUTPUT = scratch / "output"
server.ANALYTICS = scratch / "test.jsonl"
previews.THUMBNAILS = scratch / "thumbnails"
asyncio.run(server.run())
