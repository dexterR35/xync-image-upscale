from functools import lru_cache
import math

from PIL import Image, ImageEnhance, ImageFilter, ImageOps


ADJUSTMENTS = ("exposure", "contrast", "saturation", "warmth", "shadows", "highlights")


def grayscale_16bit(pixels):
    """Scale a 16-bit PNG to 8-bit grey and preserve any exact transparency key."""
    key = pixels.info.get("transparency")
    alpha = None
    if key is not None:
        # Match before quantization. Nearby 16-bit samples may share an 8-bit value.
        opacity = [255] * 65536
        opacity[key] = 0
        alpha = pixels.convert("I").point(opacity, "L")
    # Direct RGB conversion clips every sample above 255 to white.
    grey = pixels.point(lambda value: value / 257 + 0.5).convert("L")
    grey.info.clear()
    return grey, alpha


@lru_cache(maxsize=8)
def face_regions(path, modified, model_path):
    import cv2
    import numpy as np

    with Image.open(path) as sample:
        sample.thumbnail((1280, 1280))
        width, height = sample.size
        frame = cv2.cvtColor(np.asarray(sample.convert("RGB")), cv2.COLOR_RGB2BGR)
    if min(width, height) < 16:
        return ()
    # OpenCV cannot open paths with letters such as Ș, so pass the model's bytes.
    detector = cv2.FaceDetectorYN.create("onnx", np.fromfile(model_path, np.uint8), np.empty(0, np.uint8),
                                         (width, height), 0.65)
    _, faces = detector.detect(frame)
    if faces is None:
        return ()
    return tuple(
        ((x + 0.5 * w) / width, (y + 0.51 * h) / height, 0.54 * w / width, 0.55 * h / height)
        for x, y, w, h in faces[:, :4].astype(float)
    )


def improve_face_color(image, faces, amount):
    import cv2
    import numpy as np

    width, height = image.size
    for center_x, center_y, radius_x, radius_y in faces:
        center_x, radius_x = center_x * width, radius_x * width
        center_y, radius_y = center_y * height, radius_y * height
        left, right = max(0, math.floor(center_x - radius_x)), min(width, math.ceil(center_x + radius_x))
        top, bottom = max(0, math.floor(center_y - radius_y)), min(height, math.ceil(center_y + radius_y))
        if right <= left or bottom <= top:
            continue
        x = ((np.arange(left, right, dtype=np.float32) + 0.5 - center_x) / radius_x) ** 2
        band_height = max(1, min(256, 1_000_000 // (right - left)))
        for start in range(top, bottom, band_height):
            end = min(start + band_height, bottom)
            box = (left, start, right, end)
            pixels = np.asarray(image.crop(box), dtype=np.uint8)
            lab = cv2.cvtColor(pixels.astype(np.float32) / 255, cv2.COLOR_RGB2LAB)
            lightness, a, b = lab.transpose(2, 0, 1)
            y = ((np.arange(start, end, dtype=np.float32) + 0.5 - center_y) / radius_y) ** 2
            feather = np.clip((1 - x - y[:, None]) * 2, 0, 1)
            midtones = np.clip((lightness - 22) / 27, 0, 1) * np.clip((99 - lightness) / 21, 0, 1)
            neutral = np.clip((24 - np.hypot(a, b)) / 18, 0, 1)
            weight = amount * feather * midtones * neutral
            a += np.maximum(0, 13 - a) * weight
            b += np.maximum(0, 17 - b) * weight
            rgb = cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)
            corrected = np.uint8(np.clip(rgb * 255 + 0.5, 0, 255))
            image.paste(Image.fromarray(np.where((weight > 0)[..., None], corrected, pixels)), box)


def retouch(image, settings):
    rgb = image.convert("RGB")
    exposure, contrast, saturation, warmth, shadows, highlights = (
        settings.get(name, 0) / 100 for name in ADJUSTMENTS
    )
    if shadows or highlights:
        rgb = rgb.point([
            round(max(0, min(255, value + 110 * (shadows * tone * (1 - tone) ** 2
                                                  + highlights * tone ** 2 * (1 - tone)))))
            for value in range(256) for tone in [value / 255]
        ] * 3)
    if exposure:
        rgb = ImageEnhance.Brightness(rgb).enhance(2 ** exposure)
    if contrast:
        # A fixed midpoint keeps the fast preview and the full-size edit consistent.
        rgb = rgb.point([round(max(0, min(255, 128 + (value - 128) * 2 ** contrast)))
                         for value in range(256)] * 3)
    if saturation:
        rgb = ImageEnhance.Color(rgb).enhance(1 + saturation)
    if warmth:
        rgb = rgb.point([round(max(0, min(255, value * (1 + warmth * factor))))
                         for factor in (0.18, 0.025, -0.18) for value in range(256)])
    return rgb


@lru_cache(maxsize=1)
def color_model(path):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    return ort.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])


@lru_cache(maxsize=3)
def predict_chroma(model_path, grey_pixels):
    import numpy as np

    grey = np.frombuffer(grey_pixels, dtype=np.uint8).reshape((512, 512)).astype(np.float32) / 255
    tensor = np.ascontiguousarray(np.broadcast_to(grey, (1, 3, 512, 512)))
    return color_model(model_path).run(["output"], {"input": tensor})[0][0]


def restore(image, model_path, colorize, cleanup=45, color_intensity=100):
    # Median filtering helps with isolated scan noise. Reapply part of the detail afterwards.
    grey = image.convert("L")
    if cleanup:
        cleaned = grey.filter(ImageFilter.MedianFilter(3))
        # Preserve luminance at low strength. A tiny histogram tail should
        # never turn a gentle cleanup into a full contrast stretch.
        grey = Image.blend(grey, cleaned, cleanup / 100)
        balanced = ImageOps.autocontrast(grey, cutoff=.25)
        grey = Image.blend(grey, balanced, cleanup / 300)
    if not colorize or not color_intensity:
        return grey.convert("RGB")

    import cv2
    import numpy as np

    small = grey.resize((512, 512), Image.Resampling.BILINEAR)
    ab = predict_chroma(model_path, small.tobytes()) * (color_intensity / 100)
    # Limit extreme chroma smoothly, preserving hue on high contrast scans.
    radius = np.hypot(ab[0], ab[1])
    limit = 62.0
    ab *= (limit * np.tanh(radius / limit) / np.maximum(radius, 1e-6))[None]
    # Resize the predicted chroma and retain the cleaned scan's full-resolution luminance.
    # Remap in strips to bound temporary memory even for large upscales.
    width, height = grey.size
    output = Image.new("RGB", grey.size)
    channels = [Image.fromarray(channel) for channel in ab]
    band_height = max(1, min(256, 1_000_000 // width))
    for top in range(0, height, band_height):
        bottom = min(top + band_height, height)
        region = np.asarray(grey.crop((0, top, width, bottom)), dtype=np.float32) / 255
        # Pillow's float resize supports very wide images without OpenCV's remap size limit.
        box = (0, top * 512 / height, 512, bottom * 512 / height)
        chroma = [np.asarray(channel.resize((width, bottom - top), Image.Resampling.BILINEAR, box=box))
                  for channel in channels]
        lightness = cv2.cvtColor(cv2.cvtColor(region, cv2.COLOR_GRAY2RGB), cv2.COLOR_RGB2LAB)[:, :, 0]
        rgb = cv2.cvtColor(np.dstack((lightness, *chroma)), cv2.COLOR_LAB2RGB)
        output.paste(Image.fromarray(np.uint8(np.clip(rgb * 255 + 0.5, 0, 255))), (0, top))
    return output
