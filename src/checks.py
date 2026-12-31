"""Shared setup and desktop runtime checks."""
def check_runtime():
    import torch
    import cv2
    import onnxruntime
    import aiohttp
    import previews
    import engine
    import birefnet

    if not torch.cuda.is_available():
        raise RuntimeError("No compatible NVIDIA GPU detected. Check the NVIDIA driver and restart Xync.")
    if not torch.cuda.is_bf16_supported(including_emulation=False):
        raise RuntimeError("Kandinsky requires an NVIDIA GPU with native BF16 support.")
    sample = torch.ones((16, 16), dtype=torch.bfloat16, device="cuda")
    if (sample @ sample)[0, 0].item() != 16:
        raise RuntimeError("The GPU calculation failed. Check your NVIDIA driver.")
    device = torch.cuda.get_device_properties(0)
    return {"name": device.name, "vram_gb": round(device.total_memory / 2**30, 1)}

