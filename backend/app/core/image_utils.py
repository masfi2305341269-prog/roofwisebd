"""
Shared Image Format Detection & Memory-Safe Preprocessing Utilities for ML2
---------------------------------------------------------------------------
Validates actual decoded image formats (rather than trusting filenames or MIME types),
supports JPG/JPEG/PNG/WEBP/BMP/GIF/TIFF/AVIF (and HEIC/HEIF when pillow-heif is installed),
handles transparency and multi-frame images cleanly, and enforces the 1024px memory cap
without altering ML2 training orientation (no EXIF transpose).
"""

import os
from pathlib import Path
from typing import Set, Tuple
import numpy as np
from PIL import Image, UnidentifiedImageError

MAX_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MB ceiling for Render Free 512 MB safety

try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
    HEIF_SUPPORTED = True
except ImportError:
    HEIF_SUPPORTED = False

Image.init()
AVIF_SUPPORTED = "AVIF" in Image.OPEN

CORE_ALLOWED_FORMATS: Set[str] = {
    "JPEG",
    "MPO",   # Multi-Picture JPEG used by smartphones
    "PNG",
    "WEBP",
    "BMP",
    "GIF",
    "TIFF",
}
if AVIF_SUPPORTED:
    CORE_ALLOWED_FORMATS.add("AVIF")
if HEIF_SUPPORTED:
    CORE_ALLOWED_FORMATS.add("HEIF")

ALLOWED_IMAGE_EXTENSIONS: Set[str] = {
    ".jpg",
    ".jpeg",
    ".jfif",
    ".png",
    ".webp",
    ".bmp",
    ".gif",
    ".tif",
    ".tiff",
}
if AVIF_SUPPORTED:
    ALLOWED_IMAGE_EXTENSIONS.add(".avif")
if HEIF_SUPPORTED:
    ALLOWED_IMAGE_EXTENSIONS.update({".heic", ".heif"})

DISALLOWED_NON_IMAGE_EXTENSIONS: Set[str] = {
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".txt", ".csv", ".json", ".xml", ".html", ".htm", ".md",
    ".zip", ".rar", ".7z", ".tar", ".gz",
    ".exe", ".dll", ".bat", ".sh", ".ps1", ".msi", ".js", ".py",
}

_NON_IMAGE_MAGIC_PREFIXES = (
    b"%PDF-",
    b"MZ",
    b"\x7fELF",
    b"PK\x03\x04",
    b"<!DOCTYPE",
    b"<!doctype",
    b"<html",
    b"<HTML",
    b"{\"",
)


def supported_formats_description() -> str:
    formats = ["JPG", "JPEG", "PNG", "WEBP", "BMP", "GIF", "TIFF"]
    if AVIF_SUPPORTED:
        formats.append("AVIF")
    if HEIF_SUPPORTED:
        formats.extend(["HEIC", "HEIF"])
    return ", ".join(formats)


def has_disallowed_magic(header: bytes) -> bool:
    """Fast-reject known document, archive, or executable file signatures."""
    stripped = header.lstrip()
    return any(stripped.startswith(sig) for sig in _NON_IMAGE_MAGIC_PREFIXES)


def _convert_to_rgb(im: Image.Image) -> Image.Image:
    """Convert any supported Pillow mode cleanly to 8-bit RGB."""
    if im.mode == "RGB":
        return im
    if im.mode.startswith("I;16"):
        arr = np.asarray(im, dtype=np.float32)
        arr_u8 = np.clip(arr / 256.0, 0.0, 255.0).astype(np.uint8)
        return Image.fromarray(arr_u8, mode="L").convert("RGB")
    if im.mode == "P" and "transparency" in im.info:
        return im.convert("RGBA").convert("RGB")
    return im.convert("RGB")


def normalize_and_prescale_image(image_path: Path, max_dim: int = 1024) -> Tuple[int, int, str]:
    """
    Validate actual decoded image format, extract frame 0 if animated/multi-page,
    convert to RGB, and prescale >max_dim images to limit memory usage.
    Returns (width, height, detected_format).
    """
    with open(image_path, "rb") as f_hdr:
        header = f_hdr.read(64)
    if not header or has_disallowed_magic(header):
        raise UnidentifiedImageError(
            f"Unsupported or non-image file content. Accepted formats: {supported_formats_description()}."
        )

    with Image.open(image_path) as im:
        actual_format = (im.format or "").upper()
        if actual_format not in CORE_ALLOWED_FORMATS:
            raise UnidentifiedImageError(
                f"Unsupported image format '{actual_format or 'unknown'}'. "
                f"Accepted formats: {supported_formats_description()}."
            )

        # Animated GIF or multi-page TIFF: always inspect frame/page 0
        n_frames = getattr(im, "n_frames", 1)
        if n_frames > 1:
            im.seek(0)

        is_oversized = im.size[0] > max_dim or im.size[1] > max_dim
        if actual_format in ("JPEG", "MPO") and is_oversized:
            im.draft("RGB", (max_dim, max_dim))

        im.load()

        needs_resave = (
            is_oversized
            or actual_format not in ("JPEG", "MPO", "PNG", "WEBP")
            or n_frames > 1
            or im.mode != "RGB"
        )

        if not needs_resave:
            return im.size[0], im.size[1], actual_format

        rgb_im = _convert_to_rgb(im)
        if rgb_im is im:
            rgb_im = im.copy()

    del im

    # File handle is now closed; write via atomic sibling replacement
    if rgb_im.size[0] > max_dim or rgb_im.size[1] > max_dim:
        rgb_im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)

    if actual_format == "PNG":
        save_fmt = "PNG"
        save_kwargs = {}
    elif actual_format == "WEBP":
        save_fmt = "WEBP"
        save_kwargs = {"quality": 95}
    else:
        save_fmt = "JPEG"
        save_kwargs = {"quality": 95}

    tmp_out = image_path.with_name(f".norm_{image_path.name}")
    try:
        rgb_im.save(tmp_out, format=save_fmt, **save_kwargs)
        w, h = rgb_im.size
        del rgb_im
        os.replace(tmp_out, image_path)
    finally:
        if tmp_out.exists():
            try:
                tmp_out.unlink()
            except OSError:
                pass
    return w, h, actual_format


def assess_surface_inspection_suitability(
    image_path: Path,
    raw_width: int = 0,
    raw_height: int = 0,
) -> dict:
    """
    Screen solar-verified photos for severe resolution or wide-angle domain shift
    outside the close-up SolNet training distribution before issuing Clean/Dusty advice.
    """
    with Image.open(image_path) as im:
        if getattr(im, "n_frames", 1) > 1:
            im.seek(0)
        w = raw_width or im.size[0]
        h = raw_height or im.size[1]
        rgb_small = _convert_to_rgb(im).resize((224, 224), Image.Resampling.BILINEAR)
        hsv = np.asarray(rgb_small.convert("HSV"))
        gray = np.asarray(rgb_small.convert("L"), dtype=np.float32)

    min_dim = min(w, h)
    aspect_ratio = max(w, h) / max(1, min_dim)
    v = hsv[:, :, 2]
    s = hsv[:, :, 1]

    bright_bg_ratio = float(np.mean((v > 180) & (s < 60)))
    top_bright_bg_ratio = float(np.mean((v[:75] > 180) & (s[:75] < 60)))
    specular_glare_ratio = float(np.mean((v >= 245) & (s <= 25)))
    lap = (
        gray[:-2, 1:-1] + gray[2:, 1:-1] + gray[1:-1, :-2] + gray[1:-1, 2:]
        - 4.0 * gray[1:-1, 1:-1]
    )
    laplacian_variance = float(np.var(lap))

    reasons = []
    warnings = []
    if min_dim < 400:
        reasons.append(
            f"Low image resolution ({w}x{h} px; shortest side < 400 px blurs surface dust when resized to 224x224)"
        )
    if aspect_ratio > 3.0:
        reasons.append(
            f"Extreme aspect ratio ({w}x{h}; narrow or panoramic crop distorts panel geometry)"
        )
    if bright_bg_ratio >= 0.30 or (bright_bg_ratio >= 0.25 and top_bright_bg_ratio >= 0.35):
        reasons.append(
            f"Wide-angle rooftop scene detected ({bright_bg_ratio * 100:.0f}% sky/bright roof framing, "
            f"{top_bright_bg_ratio * 100:.0f}% upper frame); a closer panel-surface photo is needed"
        )
    if specular_glare_ratio >= 0.35:
        reasons.append(
            f"Strong surface glare or overexposure ({specular_glare_ratio * 100:.0f}% saturated highlights) obscures surface detail"
        )
    elif specular_glare_ratio >= 0.15:
        warnings.append(
            f"Moderate sunlight glare detected ({specular_glare_ratio * 100:.0f}% saturated highlights); consider retaking at a slight angle if verdict looks off."
        )
    if 0.01 <= laplacian_variance < 25.0:
        reasons.append(
            f"Image appears heavily blurred or out of focus (edge sharpness score {laplacian_variance:.1f} < 25.0)"
        )
    elif 25.0 <= laplacian_variance < 90.0:
        warnings.append(
            f"Slightly soft focus detected (sharpness {laplacian_variance:.1f}); a crisper close-up improves soiling accuracy."
        )

    return {
        "suitable": len(reasons) == 0,
        "reasons": reasons,
        "warnings": warnings,
        "metrics": {
            "width": w,
            "height": h,
            "min_dim": min_dim,
            "aspect_ratio": round(aspect_ratio, 3),
            "bright_background_ratio": round(bright_bg_ratio, 4),
            "top_bright_background_ratio": round(top_bright_bg_ratio, 4),
            "specular_glare_ratio": round(specular_glare_ratio, 4),
            "laplacian_variance": round(laplacian_variance, 2),
        },
    }
