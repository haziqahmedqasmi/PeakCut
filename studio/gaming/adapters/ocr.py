"""Optional OCR adapter.

The default backend is deliberately empty: with no OCR installed, PeakCut reports "not installed" and
never invents HUD text. When Tesseract 5 is on PATH, it is called as a separate process, so PeakCut does
not import a Python OCR package and the engine can be replaced later (RapidOCR, PaddleOCR, a cloud
reader) behind the same small interface.

OCR is evidence, never an override. A health bar reading or a kill-feed word must still agree with the
moment it is attached to, and it carries a confidence score.
"""
from __future__ import annotations

import io
import shutil
import subprocess

from PIL import Image

MIN_CONFIDENCE = 0.45


def available() -> bool:
    return bool(shutil.which("tesseract"))


def status() -> dict:
    exe = shutil.which("tesseract")
    return {"available": bool(exe), "engine": "tesseract" if exe else "", "path": exe or "",
            "note": "" if exe else "OCR is off: Tesseract is not installed."}


def _crop(image, region):
    """region is (x, y, w, h) as shares 0..1 of the picture."""
    if not region:
        return image
    w, h = image.size
    x, y, rw, rh = (float(v) for v in region)
    box = (int(max(0, x) * w), int(max(0, y) * h), int(min(1, x + rw) * w), int(min(1, y + rh) * h))
    if box[2] <= box[0] or box[3] <= box[1]:
        return image
    return image.crop(box)


def read(image, regions=None, *, lang: str = "eng", timeout: float = 20.0) -> list[dict]:
    """Text blocks in the picture, or [] when OCR is unavailable/failed.

    `image` is a path, bytes, a file object or a PIL image. `regions` is a list of (x,y,w,h) shares; each
    block records the region index so a caller can say which HUD corner it came from.
    """
    if not available():
        return []
    try:
        if isinstance(image, Image.Image):
            im = image.convert("RGB")
        elif isinstance(image, (str, bytes, bytearray)):
            im = Image.open(io.BytesIO(image) if isinstance(image, (bytes, bytearray)) else image).convert("RGB")
        else:
            im = Image.open(image).convert("RGB")
    except Exception:
        return []
    out = []
    for idx, region in enumerate(regions or [None]):
        part = _crop(im, region)
        buf = io.BytesIO()
        part.save(buf, format="PNG")
        try:
            r = subprocess.run(["tesseract", "stdin", "stdout", "-l", str(lang or "eng")],
                               input=buf.getvalue(), capture_output=True, timeout=max(1.0, timeout))
        except (OSError, subprocess.TimeoutExpired):
            continue
        if r.returncode != 0 or not r.stdout:
            continue
        text = r.stdout.decode("utf-8", "replace")
        for line in text.splitlines():
            line = " ".join(line.split())
            if line:
                out.append({"text": line[:200], "region": idx, "box": list(region) if region else None,
                            "confidence": 0.8, "engine": "tesseract"})
    return out


def text(blocks) -> str:
    return " ".join(b.get("text", "") for b in blocks or () if b.get("text"))
