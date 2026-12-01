"""Image clean-up before OCR (OpenCV + Pillow)."""
import cv2
import numpy as np
from PIL import Image, ImageOps

TARGET_LONG_SIDE = 2000
MAX_LONG_SIDE = 3200


def load_image(path):
    """Load respecting EXIF orientation; returns a BGR uint8 array."""
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            bg = Image.new("RGB", im.size, (255, 255, 255))
            im = im.convert("RGBA")
            bg.paste(im, mask=im.split()[-1])
            im = bg
        else:
            im = im.convert("RGB")
        arr = np.array(im)
    return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)


def _rescale(img):
    h, w = img.shape[:2]
    long_side = max(h, w)
    if long_side < TARGET_LONG_SIDE:
        scale = TARGET_LONG_SIDE / long_side
        return cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    if long_side > MAX_LONG_SIDE:
        scale = MAX_LONG_SIDE / long_side
        return cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return img


def enhanced_gray(img):
    """Upscaled, denoised, contrast-equalised grayscale image."""
    gray = cv2.cvtColor(_rescale(img), cv2.COLOR_BGR2GRAY)
    gray = cv2.fastNlMeansDenoising(gray, None, h=7, templateWindowSize=7, searchWindowSize=21)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    return clahe.apply(gray)


def binarized(gray):
    """Adaptive threshold for uneven lighting; keeps dark text on light background."""
    th = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 15)
    if np.mean(th) < 127:  # inverted label: dark background
        th = cv2.bitwise_not(th)
    return th


def variants(path):
    """Yield (name, image) variants to try, best-first."""
    img = load_image(path)
    gray = enhanced_gray(img)
    yield "gray", gray
    yield "binary", binarized(gray)
