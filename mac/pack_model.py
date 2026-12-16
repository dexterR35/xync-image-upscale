"""Convert the fixed Real-ESRGAN general model to Metal layout, with no pickle loader."""
import argparse
import hashlib
import struct
import zipfile
from pathlib import Path

SHA256 = "8dc7edb9ac80ccdc30c3a5dca6616509367f05fbc184ad95b731f05bece96292"


def pack(source, target):
    if hashlib.sha256(source.read_bytes()).hexdigest() != SHA256:
        raise ValueError("Unexpected Real-ESRGAN general x4v3 model")
    # Tensor order was verified against all 101 tensors in the upstream state dict.
    # This map applies only to the exact digest above. Never unpickle a download.
    with zipfile.ZipFile(source) as archive, target.open("wb") as out:
        for i in range(34):
            inputs = 3 if i == 0 else 64
            outputs = 48 if i == 33 else 64
            raw = archive.read(f"archive/data/{i*3}")
            bias = archive.read(f"archive/data/{i*3+1}")
            slope = archive.read(f"archive/data/{i*3+2}") if i < 33 else struct.pack("<48f", *([1.] * 48))
            if len(raw) != 4*inputs*outputs*9 or len(bias) != len(slope) or len(bias) != outputs*4:
                raise ValueError("Unexpected tensor shape")
            # Pack four output channels next to each other for one Metal vector load.
            weights = memoryview(raw).cast("I")
            order = (weights[(o+c)*inputs*9 + k*9 + xy]
                     for o in range(0, outputs, 4) for xy in range(9)
                     for k in range(inputs) for c in range(4))
            out.write(struct.pack(f"<{len(weights)}I", *order))
            out.write(bias)
            out.write(slope)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    pack(args.checkpoint, args.destination)
