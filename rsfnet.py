"""Inference for the published RSFNet-map FiveK checkpoint (arXiv:2303.08682)."""

from functools import lru_cache

from PIL import Image


@lru_cache(maxsize=1)
def load_model(checkpoint):
    import torch
    from torchvision.models import resnet18

    torch.set_num_threads(min(torch.get_num_threads(), 4))
    weights = torch.load(checkpoint, map_location="cpu", weights_only=True)["params"]
    backbone = resnet18(weights=None)
    backbone.fc = torch.nn.Identity()
    prefix = "backbone."
    backbone.load_state_dict({key.removeprefix(prefix): value for key, value in weights.items()
                              if key.startswith(prefix)})
    return backbone.eval(), weights


@lru_cache(maxsize=4)
def predict(path, modified, checkpoint):
    import numpy as np
    import torch
    from torch.nn import functional as F

    backbone, weights = load_model(checkpoint)

    def conv(tensor, key, padding=0):
        return F.conv2d(tensor, weights[key + ".weight"], weights.get(key + ".bias"), padding=padding)

    def head_layer(tensor, key):
        tensor = conv(tensor, key + ".conv", padding=1)
        return F.group_norm(tensor, 32, weights[key + ".gn.weight"], weights[key + ".gn.bias"]).relu()

    with Image.open(path) as source:
        source.thumbnail((512, 512), Image.Resampling.BILINEAR)
        rgb = np.asarray(source.convert("RGB"), dtype=np.float32) / 127.5 - 1
    height, width = rgb.shape[:2]
    hpad, wpad = -height % 32, -width % 32
    pad = ((hpad // 2, hpad - hpad // 2), (wpad // 2, wpad - wpad // 2), (0, 0))
    tensor = torch.from_numpy(np.pad(rgb, pad, mode="reflect")).permute(2, 0, 1).unsqueeze(0)
    with torch.inference_mode():
        features = []
        tensor = backbone.maxpool(backbone.relu(backbone.bn1(backbone.conv1(tensor))))
        for layer in (backbone.layer1, backbone.layer2, backbone.layer3, backbone.layer4):
            tensor = layer(tensor)
            features.append(tensor)
        pyramid = [conv(feat, f"neck.lateral_convs.{i}.conv") for i, feat in enumerate(features)]
        for i in range(len(pyramid) - 1, 0, -1):
            pyramid[i - 1] += F.interpolate(pyramid[i], size=pyramid[i - 1].shape[-2:])
        features = [conv(feat, f"neck.fpn_convs.{i}.conv", padding=1) for i, feat in enumerate(pyramid)]
        target = tuple(dimension // 2 for dimension in features[0].shape[-2:])
        features = torch.cat([F.interpolate(feat, size=target, mode="bilinear", align_corners=False)
                              for feat in features], dim=1)
        masks = features
        params = F.interpolate(features, size=(32, 32), mode="bilinear", align_corners=True)
        for i, pooling in enumerate((4, 2, 2, 2)):
            masks = head_layer(masks, f"head.mask_convs.{i}")
            params = F.avg_pool2d(head_layer(params, f"head.param_convs.{2 * i + 1}"), pooling)
        masks = F.interpolate(masks, scale_factor=2, mode="bilinear", align_corners=False)
        masks = conv(masks, "head.recolor_mask.0").sigmoid()
        masks = F.interpolate(masks, size=(height + hpad, width + wpad), mode="bilinear", align_corners=False)
        masks = masks[0, :, hpad // 2:hpad // 2 + height, wpad // 2:wpad // 2 + width]
        params = conv(params, "head.recolor_param").flatten()
    return masks.numpy(), params.numpy()


def render(image, path, checkpoint, strength, regions=False):
    import cv2
    import numpy as np
    from PIL import ImageStat

    masks, params = predict(path, path.stat().st_mtime_ns, checkpoint)
    rgb = image.convert("RGB")
    if regions:
        # Hue identifies the strongest filter at each pixel. Opacity shows its magnitude.
        palette = np.array([(201, 108, 255), (73, 195, 234), (246, 115, 150), (255, 171, 82),
                            (83, 211, 155), (114, 147, 255), (244, 221, 100)], dtype=np.uint8)
        weights = np.abs(masks * params[:7, None, None])
        colors = Image.fromarray(palette[weights.argmax(axis=0)]).resize(rgb.size, Image.Resampling.BILINEAR)
        peak = weights.max(axis=0)
        alpha = Image.fromarray(np.uint8(190 * peak / max(float(peak.max()), 1e-6)))
        return Image.composite(colors, rgb, alpha.resize(rgb.size, Image.Resampling.BILINEAR))

    # Apply the seven region-specific filters and the global RGB shift at full resolution.
    # The model's predicted masks are small, so only expand one strip at a time.
    width, height = rgb.size
    band_height = max(1, min(256, 1_000_000 // width))
    mean = sum(ImageStat.Stat(rgb).mean) / (3 * 255)
    mask_height, mask_width = masks.shape[1:]
    masks = [Image.fromarray(mask) for mask in masks]
    edited = Image.new("RGB", rgb.size)
    hue_scale = np.array((0.1, -0.05, 0.1), dtype=np.float32)
    warm_scale = np.array((125, 0, -52), dtype=np.float32) / 128
    cool_scale = np.array((24, -29, -112), dtype=np.float32) / 128
    for top in range(0, height, band_height):
        bottom = min(top + band_height, height)
        box = (0, top * mask_height / height, mask_width, bottom * mask_height / height)
        contrast, saturation, hue, temp, lift, gamma, gain = (
            np.asarray(mask.resize((width, bottom - top), Image.Resampling.BILINEAR, box=box))[..., None] * weight
            for mask, weight in zip(masks, params[:7])
        )
        band = np.asarray(rgb.crop((0, top, width, bottom)), dtype=np.float32) / 255
        lightness = cv2.cvtColor(band, cv2.COLOR_RGB2LAB)[:, :, :1] / 100
        delta = (contrast * (band - mean) + saturation * (band - lightness) + band * hue * hue_scale
                 + band * np.where(temp > 0, temp * warm_scale, temp * cool_scale)
                 + 2 * lift * (1 - band) + gamma * 7.2 * band * (1 - band) + 2 * gain * band + params[7:])
        result = np.uint8(np.clip((band + delta * strength) * 255 + 0.5, 0, 255))
        edited.paste(Image.fromarray(result), (0, top))
    return edited
