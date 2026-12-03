"""Thumbnail Studio: a few honest choices from the video itself.

PeakCut already knows where the strong moments are (studio/vision.py), so a thumbnail
does not have to be a random frame. This module takes the strongest moments, keeps
the frame, and writes the clip's own words on it in two shapes: wide for YouTube and
vertical for Shorts, Reels and TikTok.

It is deliberately local and deterministic: no image service is called, nothing is
charged, and every picture is a real frame of the person's own video. A generated
image service can be added later behind the same call, but it is never required.

Choosing one changes nothing by itself: the page asks, the person compares, and only
an explicit save writes the choice into the clip.
"""

from __future__ import annotations

import io
import uuid
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from . import config, vision

FORMATS = {"wide": (1280, 720), "tall": (720, 1280)}
ACCENT = (255, 139, 51)
INK = (250, 246, 242)
DARK = (14, 9, 6)


def _font(size: int):
    for f in config.FONTS_DIR.glob("*.ttf"):
        try:
            return ImageFont.truetype(str(f), size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:            # an older Pillow
        return ImageFont.load_default()


def _wrap(draw, text: str, font, width: int) -> list[str]:
    words, lines, line = str(text or "").split(), [], ""
    for w in words:
        trial = (line + " " + w).strip()
        if draw.textlength(trial, font=font) <= width or not line:
            line = trial
        else:
            lines.append(line)
            line = w
    if line:
        lines.append(line)
    return lines[:3]


def _compose(jpeg: bytes, w: int, h: int, heading: str, game: str) -> Image.Image:
    """One frame, fitted to the shape, with a readable heading. Colour only: no shadows."""
    im = Image.open(io.BytesIO(jpeg)).convert("RGB")
    im = ImageOps.fit(im, (w, h), Image.LANCZOS)
    # a gentle darkening at the bottom so light gameplay does not swallow the words
    grad = Image.new("L", (1, h))
    top = int(h * 0.42)
    for y in range(h):
        grad.putpixel((0, y), 0 if y < top else int(205 * ((y - top) / max(1, h - top)) ** 1.4))
    im.paste(Image.new("RGB", (w, h), DARK), (0, 0), grad.resize((w, h)))
    draw = ImageDraw.Draw(im)
    pad = max(24, w // 24)
    if game:
        gf = _font(max(20, w // 42))
        gw = draw.textlength(game, font=gf)
        draw.rectangle([pad, pad, pad + gw + 24, pad + max(34, w // 28)], fill=ACCENT)
        draw.text((pad + 12, pad + max(4, w // 90)), game, font=gf, fill=DARK)
    size = max(34, int(w * (0.062 if w < h else 0.050)))
    font = _font(size)
    lines = _wrap(draw, heading, font, w - 2 * pad)
    y = h - pad - size * 1.22 * len(lines)
    draw.rectangle([pad, max(0, y - size * 0.45), pad + max(48, w // 12), max(6, y - size * 0.3)], fill=ACCENT)
    for line in lines:
        draw.text((pad, y), line, font=font, fill=INK)
        y += size * 1.22
    return im


def _times(duration: float, events, clip: dict | None, count: int) -> list[float]:
    """Where to take the frames: the strongest moments, or an even spread when there are none."""
    out: list[float] = []
    if clip:
        a, b = float(clip.get("start", 0)), float(clip.get("end", 0))
        pool = [e for e in events or () if a <= float(e.get("peak", e.get("start", 0))) <= b]
        for e in sorted(pool, key=lambda e: -float(e.get("score", 0))):
            t = float(e.get("peak", (a + b) / 2))
            if all(abs(t - x) > 1.5 for x in out):
                out.append(t)
            if len(out) >= count:
                break
        if not out:
            out = [round((a + b) / 2, 2)]
    else:
        for e in sorted(events or (), key=lambda e: -float(e.get("score", 0))):
            t = float(e.get("peak", e.get("start", 0)))
            if all(abs(t - x) > 1.5 for x in out):
                out.append(t)
            if len(out) >= count:
                break
    if len(out) < count:
        for i in range(count):
            t = round(duration * (0.18 + 0.64 * i / max(1, count - 1)), 2)
            if all(abs(t - x) > 1.5 for x in out):
                out.append(t)
            if len(out) >= count:
                break
    return [min(max(0.0, t), max(0.0, duration - 0.1)) for t in out[:count]]


def build(source, out_dir, duration: float, events, title: str = "", game: str = "",
          clip: dict | None = None, count: int = 4) -> list[dict]:
    """Write up to `count` frames in both shapes. Returns the files written, with where they came from."""
    source = str(source or "")
    out = Path(out_dir)
    if not source or not Path(source).is_file() or duration <= 0:
        return []
    out.mkdir(parents=True, exist_ok=True)
    times = _times(duration, events, clip, max(1, min(5, int(count))))
    frames = vision.frame_jpegs(source, times, width=1280)
    made = []
    stamp = uuid.uuid4().hex[:8]    # a new set never reuses an old choice's file name
    for i, (t, jpg) in enumerate(frames, 1):
        heading = (clip or {}).get("hook") if clip else ""
        heading = heading or title or (f"{game} moment" if game else "Watch this")
        for shape, (w, h) in FORMATS.items():
            name = f"thumb{stamp}-{i}-{shape}.jpg"
            try:
                _compose(jpg, w, h, heading, game or "").save(out / name, "JPEG", quality=88, optimize=True)
            except Exception:  # noqa: BLE001 - one bad frame must not lose the others
                continue
            made.append({"file": name, "time": round(float(t), 2), "format": shape, "w": w, "h": h,
                         "heading": str(heading)[:100]})
    return made
