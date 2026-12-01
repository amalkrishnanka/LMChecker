"""OCR back-ends (EasyOCR / Tesseract) behind a single ``run_ocr`` function.

OCR output is treated as *approximate*: every result carries a mean confidence
(0-100) which the compliance engine uses to decide between FAIL and NEEDS REVIEW.
"""
import logging
import os
import shutil
from dataclasses import dataclass

from django.conf import settings

from . import preprocess

log = logging.getLogger("ocr")

_easy_reader = None


class OCRUnavailable(Exception):
    """No usable OCR engine is installed/configured."""


@dataclass
class OCRResult:
    text: str
    confidence: float
    engine: str
    words: int = 0


# --------------------------------------------------------------------------
# Availability
# --------------------------------------------------------------------------
def _tesseract_cmd():
    cmd = getattr(settings, "TESSERACT_CMD", "") or shutil.which("tesseract")
    if not cmd:
        for guess in (r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                      r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
                      "/usr/bin/tesseract", "/usr/local/bin/tesseract", "/opt/homebrew/bin/tesseract"):
            if os.path.exists(guess):
                return guess
    return cmd or ""


def _has_easyocr():
    try:
        import easyocr  # noqa: F401
        return True
    except Exception:
        return False


def _has_tesseract():
    try:
        import pytesseract  # noqa: F401
    except Exception:
        return False
    return bool(_tesseract_cmd())


def available_engines():
    engines = []
    if _has_easyocr():
        engines.append("easyocr")
    if _has_tesseract():
        engines.append("tesseract")
    return engines


# --------------------------------------------------------------------------
# EasyOCR
# --------------------------------------------------------------------------
def _get_easy_reader():
    global _easy_reader
    if _easy_reader is None:
        import easyocr
        langs = getattr(settings, "OCR_LANGUAGES", ["en"]) or ["en"]
        log.info("Loading EasyOCR reader for %s (first use may download models)…", langs)
        _easy_reader = easyocr.Reader(langs, gpu=False, verbose=False)
    return _easy_reader


def _lines_from_boxes(results):
    """Group EasyOCR (bbox, text, conf) tuples into reading-order lines."""
    items = []
    for box, text, conf in results:
        ys = [p[1] for p in box]
        xs = [p[0] for p in box]
        items.append({"x": min(xs), "y": (min(ys) + max(ys)) / 2, "h": max(ys) - min(ys),
                      "text": text.strip(), "conf": float(conf)})
    items.sort(key=lambda i: i["y"])
    lines, current = [], []
    for it in items:
        if current and abs(it["y"] - current[-1]["y"]) > 0.6 * max(it["h"], current[-1]["h"], 1):
            lines.append(current)
            current = []
        current.append(it)
    if current:
        lines.append(current)
    out = []
    for ln in lines:
        ln.sort(key=lambda i: i["x"])
        out.append(" ".join(i["text"] for i in ln if i["text"]))
    return out


def _run_easyocr(path):
    reader = _get_easy_reader()
    _, gray = next(preprocess.variants(path))
    results = reader.readtext(gray, detail=1, paragraph=False)
    results = [r for r in results if r[1].strip()]
    if not results:
        return OCRResult("", 0.0, "easyocr", 0)
    confs = [float(r[2]) for r in results]
    return OCRResult("\n".join(_lines_from_boxes(results)),
                     round(100 * sum(confs) / len(confs), 1), "easyocr", len(results))


# --------------------------------------------------------------------------
# Tesseract
# --------------------------------------------------------------------------
def _run_tesseract(path):
    import pytesseract
    pytesseract.pytesseract.tesseract_cmd = _tesseract_cmd()
    lang = "+".join({"en": "eng", "hi": "hin"}.get(l, l) for l in getattr(settings, "OCR_LANGUAGES", ["en"]))
    best = None
    for _name, img in preprocess.variants(path):
        data = pytesseract.image_to_data(img, lang=lang, config="--psm 6", output_type=pytesseract.Output.DICT)
        lines, confs = {}, []
        for i, word in enumerate(data["text"]):
            word = (word or "").strip()
            try:
                conf = float(data["conf"][i])
            except (TypeError, ValueError):
                conf = -1
            if not word or conf < 0:
                continue
            key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
            lines.setdefault(key, []).append(word)
            confs.append(conf)
        if not confs:
            continue
        res = OCRResult("\n".join(" ".join(w) for _, w in sorted(lines.items())),
                        round(sum(confs) / len(confs), 1), "tesseract", len(confs))
        if best is None or (res.confidence, res.words) > (best.confidence, best.words):
            best = res
    return best or OCRResult("", 0.0, "tesseract", 0)


# --------------------------------------------------------------------------
def run_ocr(path, engine=None):
    """Extract text from an image file. Raises ``OCRUnavailable`` if no engine works."""
    engine = (engine or getattr(settings, "OCR_ENGINE", "auto")).lower()
    order = {"easyocr": ["easyocr"], "tesseract": ["tesseract"]}.get(engine, ["easyocr", "tesseract"])
    errors = []
    for name in order:
        if name == "easyocr" and not _has_easyocr():
            errors.append("EasyOCR is not installed")
            continue
        if name == "tesseract" and not _has_tesseract():
            errors.append("Tesseract is not installed or not found (set TESSERACT_CMD)")
            continue
        try:
            return _run_easyocr(path) if name == "easyocr" else _run_tesseract(path)
        except Exception as exc:  # engine failure -> try the next one
            log.exception("OCR engine %s failed", name)
            errors.append(f"{name} failed: {exc}")
    raise OCRUnavailable("; ".join(errors) or "No OCR engine configured")
