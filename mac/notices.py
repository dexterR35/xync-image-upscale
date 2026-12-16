"""Collect the licenses of the packaged libraries alongside the offline engine."""
from importlib.metadata import distributions
from pathlib import Path
import sys
import sysconfig

with Path(sys.argv[1]).open("w", encoding="utf-8") as out:
    print("Xync Upscale for Mac · Third-party software\n", file=out)
    print("Model · Real-ESRGAN general x4v3 by Xintao Wang and contributors", file=out)
    print("https://github.com/xinntao/Real-ESRGAN · See Real-ESRGAN-LICENSE.txt\n", file=out)
    for path in (Path(sysconfig.get_path("stdlib")) / "LICENSE.txt", Path(sys.prefix) / "LICENSE.txt"):
        if path.is_file():
            print(path.read_text(errors="replace"), file=out)
            break
    for dist in sorted(distributions(), key=lambda d: d.name.lower()):
        print(f"\n{dist.name} {dist.version}\n", file=out)
        for file in dist.files or []:
            if "license" in file.name.lower() or file.name.lower().startswith(("copying", "notice")):
                path = Path(dist.locate_file(file))
                if path.is_file() and path.suffix.lower() not in (".py", ".pyc", ".so"):
                    print(path.read_text(encoding="utf-8", errors="replace"), file=out)
