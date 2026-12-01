"""Secure validation of uploaded label images."""
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from PIL import Image, UnidentifiedImageError

Image.MAX_IMAGE_PIXELS = 80_000_000  # decompression-bomb guard

ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP", "BMP", "TIFF"}
MIN_SIDE = 150
MAX_SIDE = 12000


def validate_label_image(f):
    ext = Path(f.name).suffix.lower().lstrip(".")
    if ext not in settings.ALLOWED_IMAGE_EXTENSIONS:
        raise ValidationError(
            f"'{f.name}': unsupported file type. Allowed: {', '.join(settings.ALLOWED_IMAGE_EXTENSIONS)}.")
    limit = settings.MAX_UPLOAD_MB * 1024 * 1024
    if f.size > limit:
        raise ValidationError(f"'{f.name}' is {f.size / 1048576:.1f} MB; the limit is {settings.MAX_UPLOAD_MB} MB.")
    if f.size == 0:
        raise ValidationError(f"'{f.name}' is empty.")
    try:
        f.seek(0)
        with Image.open(f) as im:
            fmt = im.format
            width, height = im.size
            im.verify()  # structural integrity check, content-sniffing independent of the extension
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError):
        raise ValidationError(f"'{f.name}' is not a valid image file.")
    finally:
        f.seek(0)
    if fmt not in ALLOWED_FORMATS:
        raise ValidationError(f"'{f.name}': image format {fmt} is not supported.")
    if min(width, height) < MIN_SIDE:
        raise ValidationError(f"'{f.name}' is too small ({width}×{height}px); use at least {MIN_SIDE}px per side.")
    if max(width, height) > MAX_SIDE:
        raise ValidationError(f"'{f.name}' is too large ({width}×{height}px).")
    return f
