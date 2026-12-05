"""Duplicate and continuity checks.

Time overlap catches the same moment found twice. A difference hash (dHash) catches the same picture
found again after a re-encode or a cut a second apart. It uses Pillow, which PeakCut already ships.
"""
from __future__ import annotations

import io
from pathlib import Path

from PIL import Image


def dhash(image, size: int = 8) -> int:
    """A 64-bit dHash. Accepts a path, bytes, a file object or a PIL image."""
    if isinstance(image, Image.Image):
        im = image
    elif isinstance(image, (str, Path)):
        im = Image.open(image)
    else:
        im = Image.open(io.BytesIO(image))
    im = im.convert("L").resize((size + 1, size), Image.Resampling.LANCZOS)
    px = list(im.getdata())
    bits = 0
    for y in range(size):
        row = px[y * (size + 1):(y + 1) * (size + 1)]
        for x in range(size):
            bits = (bits << 1) | (1 if row[x] > row[x + 1] else 0)
    return bits


def hamming(a: int, b: int) -> int:
    return int(a ^ b).bit_count()


def similar(a, b, threshold: int = 10) -> bool:
    """True when two pictures are near-duplicates by dHash (0 is identical, 64 is opposite)."""
    return hamming(dhash(a), dhash(b)) <= max(0, min(64, int(threshold)))


def overlap(a: dict, b: dict) -> float:
    lo = max(float(a.get("start", 0)), float(b.get("start", 0)))
    hi = min(float(a.get("end", 0)), float(b.get("end", 0)))
    return max(0.0, hi - lo)


def same_moment(a: dict, b: dict, ratio: float = 0.6) -> bool:
    span = max(0.5, min(float(a.get("end", 0)) - float(a.get("start", 0)),
                       float(b.get("end", 0)) - float(b.get("start", 0))))
    if overlap(a, b) <= ratio * span:
        return False
    return a.get("kind") == b.get("kind") or a.get("label") == b.get("label")


def choose(events, limit: int | None = None, existing=()) -> list:
    """Best first, no same-moment duplicates, returned in playing order. `limit=None` means no cap."""
    picked = []
    for ev in sorted(events or (), key=lambda e: (-float(e.get("score", 0)), -float(e.get("confidence", 0)))):
        if any(same_moment(ev, other) for other in list(existing) + picked):
            continue
        picked.append(ev)
        if limit is not None and limit > 0 and len(picked) >= limit:
            break
    picked.sort(key=lambda e: (float(e.get("start", 0)), float(e.get("end", 0))))
    return picked
