"""Compare an author reference with a native PowerPoint render.

The comparison never registers images by their content. Optional crops and
proportional resampling must be explicit. Coordinates refer to EXIF-normalised
input pixels for alignment, and to the final comparison canvas for regions.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import re

import numpy as np
from PIL import Image, ImageOps

MAX_PIXELS = 16_777_216
MAX_REGIONS = 20
INPUT_SUFFIXES = {".png", ".jpg", ".jpeg"}
INPUT_FORMATS = {"PNG", "JPEG"}
SSIM_WINDOW = 11
SSIM_SIGMA = 1.5


def _sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _path(value):
    path = Path(value)
    if not path.is_absolute() or any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError("Use an absolute path without symlink components")
    return path.resolve()


def _load(path):
    if path.suffix.casefold() not in INPUT_SUFFIXES:
        raise ValueError("Visual reference and render must be PNG or JPEG files")
    with Image.open(path) as source:
        if source.format not in INPUT_FORMATS or getattr(source, "n_frames", 1) != 1:
            raise ValueError("Use a static PNG or JPEG image")
        if source.width * source.height > MAX_PIXELS:
            raise ValueError("Image exceeds the comparison pixel budget")
        if min(source.size) < 1:
            raise ValueError("Image dimensions must be positive")
        info = {
            "path": str(path), "sha256": _sha(path), "bytes": path.stat().st_size,
            "format": source.format, "encoded_size_px": list(source.size),
            "mode": source.mode, "exif_orientation": source.getexif().get(274),
            "icc_profile_sha256": hashlib.sha256(source.info["icc_profile"]).hexdigest()
            if source.info.get("icc_profile") else None,
        }
        image = ImageOps.exif_transpose(source).convert("RGBA")
        background = Image.new("RGBA", image.size, (255, 255, 255, 255))
        image = Image.alpha_composite(background, image).convert("RGB")
        info["normalised_size_px"] = list(image.size)
    if _sha(path) != info["sha256"]:
        raise ValueError("Comparison input changed while it was being read")
    return image, info


def _box(value, size, label):
    if (not isinstance(value, (list, tuple)) or len(value) != 4
            or any(type(v) is not int for v in value)):
        raise ValueError(label + " must be [x, y, width, height] integer pixels")
    x, y, width, height = value
    if x < 0 or y < 0 or min(width, height) <= 0 or x + width > size[0] or y + height > size[1]:
        raise ValueError(label + " exceeds the image")
    return x, y, width, height


def _crop(image, value, label):
    box = _box(value, image.size, label)
    x, y, width, height = box
    return image.crop((x, y, x + width, y + height)), list(box)


def _finite(value, low, high, label):
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or not low <= value <= high):
        raise ValueError(label + " is outside its supported finite range")
    return float(value)


def _gaussian_valid(values):
    # Separable filtering avoids a full (H, W, 11, 11) temporary.
    radius = SSIM_WINDOW // 2
    axis = np.arange(-radius, radius + 1, dtype=np.float64)
    kernel = np.exp(-(axis * axis) / (2 * SSIM_SIGMA ** 2))
    kernel /= kernel.sum()
    width = values.shape[1] - 2 * radius
    height = values.shape[0] - 2 * radius
    horizontal = np.zeros((values.shape[0], width), np.float64)
    for i, weight in enumerate(kernel):
        horizontal += weight * values[:, i:i + width]
    result = np.zeros((height, width), np.float64)
    for i, weight in enumerate(kernel):
        result += weight * horizontal[i:i + height, :]
    return result


def image_metrics(reference, rendered):
    """Return pixel metrics and explicitly defined luminance SSIM.

    SSIM uses Gaussian local moments with population covariance, an 11 px
    window (sigma 1.5), K1=.01, K2=.03, L=255, valid windows, and BT.601 luma.
    Small regions retain pixel metrics and report why SSIM is unavailable.
    """
    if reference.mode != "RGB" or rendered.mode != "RGB" or reference.size != rendered.size:
        raise ValueError("Metrics require equal-size RGB images")
    left = np.asarray(reference, dtype=np.float64)
    right = np.asarray(rendered, dtype=np.float64)
    difference = left - right
    absolute = np.abs(difference)
    result = {
        "pixels": reference.width * reference.height,
        "rgb_mae_0_255": float(absolute.mean()),
        "rgb_rmse_0_255": float(np.sqrt(np.mean(difference * difference))),
        "maximum_channel_difference": float(absolute.max()),
        "fraction_pixels_changed": float(np.any(absolute != 0, axis=2).mean()),
        "fraction_pixels_difference_above_10": float(np.any(absolute > 10, axis=2).mean()),
        "ssim": None,
    }
    if min(reference.size) < SSIM_WINDOW:
        result["ssim_status"] = "unavailable_region_smaller_than_11px"
        return result
    if not result["maximum_channel_difference"]:
        result["ssim"] = 1.0
        result["ssim_status"] = "computed_valid_gaussian_windows"
        return result
    luma = np.array([.299, .587, .114], dtype=np.float64)
    x, y = left @ luma, right @ luma
    mu_x, mu_y = _gaussian_valid(x), _gaussian_valid(y)
    var_x = np.maximum(_gaussian_valid(x * x) - mu_x * mu_x, 0)
    var_y = np.maximum(_gaussian_valid(y * y) - mu_y * mu_y, 0)
    covariance = _gaussian_valid(x * y) - mu_x * mu_y
    c1, c2 = (.01 * 255) ** 2, (.03 * 255) ** 2
    scores = ((2 * mu_x * mu_y + c1) * (2 * covariance + c2)
              / ((mu_x * mu_x + mu_y * mu_y + c1) * (var_x + var_y + c2)))
    result["ssim"] = float(scores.mean())
    result["ssim_status"] = "computed_valid_gaussian_windows"
    return result


def outside_regions(reference, rendered, boxes):
    """Count and measure changes outside the union of declared aligned regions."""
    keep = np.ones((reference.height, reference.width), dtype=bool)
    for _, (x, y, w, h) in boxes:
        keep[y:y+h, x:x+w] = False
    count = int(keep.sum())
    if not count:
        return {"pixels":0, "changed_pixels":0, "rgb_mae_0_255":None, "rgb_rmse_0_255":None}
    left = np.asarray(reference)
    right = np.asarray(rendered)
    changes = 0
    absolute_sum = 0
    square_sum = 0
    for y in range(0, reference.height, 128):
        select = keep[y:y+128]
        diff = left[y:y+128][select].astype(np.int32) - right[y:y+128][select]
        changes += int(np.any(diff != 0, axis=1).sum())
        absolute_sum += int(np.abs(diff).sum(dtype=np.int64))
        square_sum += int((diff * diff).sum(dtype=np.int64))
    return {"pixels":count, "changed_pixels":changes, "fraction_pixels_changed":changes/count,
            "rgb_mae_0_255":absolute_sum/(count*3), "rgb_rmse_0_255":(square_sum/(count*3))**.5}


def _save_comparison(reference, rendered, root, stem, alpha, gain):
    pixels_left = np.asarray(reference, dtype=np.int16)
    pixels_right = np.asarray(rendered, dtype=np.int16)
    delta = np.abs(pixels_left - pixels_right).astype(np.uint8)
    difference = Image.fromarray(delta, "RGB")
    magnified = Image.fromarray(np.minimum(delta.astype(np.float64) * gain, 255).astype(np.uint8), "RGB")
    side = Image.new("RGB", (2 * reference.width, reference.height), "white")
    side.paste(reference, (0, 0))
    side.paste(rendered, (reference.width, 0))
    images = {
        "reference": reference, "render": rendered,
        "overlay": Image.blend(reference, rendered, alpha),
        "absolute_difference": difference, "difference_amplified": magnified, "side_by_side": side,
    }
    output = {}
    for label, image in images.items():
        path = root / (stem + "_" + label + ".png")
        with path.open("xb") as stream:
            image.save(stream, format="PNG")
        output[label] = {"path": path.name, "bytes": path.stat().st_size, "sha256": _sha(path),
                         "size_px": list(image.size)}
    return output


def compare_images(reference_path, rendered_path, output_dir, *, alignment=None,
                   regions=None, overlay_alpha=.5, difference_gain=4.0):
    """Write a fresh visual-comparison directory and return its JSON receipt.

    alignment may contain reference_crop and render_crop ([x,y,w,h]), plus
    resize_render=True for an explicitly requested proportional resize to the
    cropped reference canvas. Region boxes use the final aligned canvas.
    The caller must admit both files through its existing input policy.
    """
    reference_path, rendered_path = _path(reference_path), _path(rendered_path)
    output = _path(output_dir)
    if output.exists():
        raise FileExistsError("Visual comparison requires a fresh output directory")
    if any(source.is_relative_to(output) for source in (reference_path, rendered_path)):
        raise ValueError("Comparison output must be separate from its input files")
    alpha = _finite(overlay_alpha, 0, 1, "overlay_alpha")
    gain = _finite(difference_gain, 1, 32, "difference_gain")
    alignment = {} if alignment is None else alignment
    if not isinstance(alignment, dict) or set(alignment) - {"reference_crop", "render_crop", "resize_render"}:
        raise ValueError("Unknown image-alignment fields")
    resize = alignment.get("resize_render", False)
    if type(resize) is not bool:
        raise ValueError("resize_render must be boolean")
    reference, reference_info = _load(reference_path)
    rendered, render_info = _load(rendered_path)
    operations = []
    if "reference_crop" in alignment:
        reference, box = _crop(reference, alignment["reference_crop"], "reference_crop")
        operations.append({"image": "reference", "operation": "crop", "box_px": box})
    if "render_crop" in alignment:
        rendered, box = _crop(rendered, alignment["render_crop"], "render_crop")
        operations.append({"image": "render", "operation": "crop", "box_px": box})
    if rendered.size != reference.size:
        if not resize:
            raise ValueError("Image sizes differ; declare crops and/or a proportional render resize explicitly")
        x_scale, y_scale = reference.width / rendered.width, reference.height / rendered.height
        # At most the rounding error of one output pixel in either dimension.
        if abs(x_scale - y_scale) > max(1 / rendered.width, 1 / rendered.height):
            raise ValueError("Render resize must preserve aspect ratio within one pixel of rounding")
        original = rendered.size
        rendered = rendered.resize(reference.size, Image.Resampling.LANCZOS)
        operations.append({"image": "render", "operation": "proportional_resize",
                           "from_size_px": list(original), "to_size_px": list(reference.size),
                           "scale_xy": [x_scale, y_scale], "filter": "Lanczos"})
    regions = [] if regions is None else regions
    if not isinstance(regions, list) or len(regions) > MAX_REGIONS:
        raise ValueError("regions must contain at most 20 named pixel boxes")
    local = []
    names = set()
    for region in regions:
        if not isinstance(region, dict) or set(region) != {"name", "box"}:
            raise ValueError("Each region requires exactly name and box")
        name = region["name"]
        if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", name)
                or name in names):
            raise ValueError("Region names must be unique safe identifiers of 1..64 characters")
        names.add(name)
        box = _box(region["box"], reference.size, "region box")
        local.append((name, box))
    if sum(w * h for _, (_, _, w, h) in local) > 4 * MAX_PIXELS:
        raise ValueError("Combined region area exceeds the comparison budget")
    output.mkdir(parents=True, exist_ok=False)
    receipt = {
        "schema": "paper-studio.pptx.visual-comparison.v1", "status": "completed",
        "reference": reference_info, "render": render_info, "canvas_size_px": list(reference.size),
        "alignment": {"operations": operations, "content_registration": "none"},
        "pixel_convention": "EXIF orientation applied; alpha composited on white; RGB values used as encoded; ICC profiles recorded without conversion",
        "overlay": {"render_weight": alpha, "reference_weight": 1 - alpha},
        "difference_gain": gain,
        "ssim_definition": {
            "colour": "BT.601 luma (.299 R + .587 G + .114 B)", "data_range": 255,
            "window": "11x11 Gaussian, sigma 1.5", "covariance": "population",
            "K1": .01, "K2": .03, "boundary": "valid windows only",
            "aggregation": "arithmetic mean of local SSIM; no downsampling",
        },
        "metrics": image_metrics(reference, rendered),
        "outside_regions": outside_regions(reference, rendered, local) if local else None,
        "artifacts": _save_comparison(reference, rendered, output, "full", alpha, gain),
        "regions": [],
        "interpretation": "Visual similarity metrics support author review; no automatic visual acceptance threshold is imposed.",
    }
    for name, box in local:
        x, y, width, height = box
        left = reference.crop((x, y, x + width, y + height))
        right = rendered.crop((x, y, x + width, y + height))
        receipt["regions"].append({
            "name": name, "box_px": list(box), "metrics": image_metrics(left, right),
            "artifacts": _save_comparison(left, right, output, "region_" + name, alpha, gain),
        })
    if _sha(reference_path) != reference_info["sha256"] or _sha(rendered_path) != render_info["sha256"]:
        raise ValueError("Comparison input changed during output generation")
    with (output / "VISUAL_COMPARISON.json").open("x", encoding="utf-8") as stream:
        json.dump(receipt, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")
    return receipt

