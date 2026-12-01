"""Music and pictures an account keeps to put on its clips (the Studio part of the clip editor).

Files live in data/users/<uid>/studio/music and /pictures under names this module makes, so a name from the page can
never reach another folder. A clip stores which ones it uses: {"music": {"file", "volume"}, "pictures": [{...}]}."""
from __future__ import annotations

import re
import secrets
from pathlib import Path

from . import config, ctx

KINDS = {"music": (".mp3", ".m4a", ".wav", ".ogg", ".aac", ".flac"),
         "pictures": (".png", ".jpg", ".jpeg", ".webp", ".gif")}
MAX_MB = {"music": 25, "pictures": 8}
MAX_PICTURES = 6
POS = ("tl", "tc", "tr", "mc", "bl", "bc", "br")
NAME = re.compile(r"(m|p)-[0-9a-f]{10}\.\w{3,4}")


def folder(kind: str) -> Path:
    if kind not in KINDS:
        raise ValueError("Unknown kind.")
    return config.user_dir(ctx.uid()) / "studio" / kind


def new_name(kind: str, ext: str) -> str:
    ext = ext.lower()
    if ext not in KINDS[kind]:
        raise ValueError("That kind of file can't be used here.")
    return ("m-" if kind == "music" else "p-") + secrets.token_hex(5) + ext


def path(kind: str, name: str) -> Path | None:
    """The saved file with this name, or None (a made-up name, or a file that is gone)."""
    if not isinstance(name, str) or not NAME.fullmatch(name) or Path(name).suffix.lower() not in KINDS[kind]:
        return None
    if name[0] != ("m" if kind == "music" else "p"):
        return None
    f = folder(kind) / name
    return f if f.is_file() else None


def listing(kind: str) -> list:
    d = folder(kind)
    if not d.is_dir():
        return []
    return [{"file": f.name, "mb": round(f.stat().st_size / 1048576, 1)}
            for f in sorted(d.iterdir(), key=lambda x: -x.stat().st_mtime) if path(kind, f.name)]


def delete(kind: str, name: str) -> bool:
    f = path(kind, name)
    if f:
        f.unlink(missing_ok=True)
    return bool(f)


def _num(v, lo, hi, default):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    return default if v != v else max(lo, min(hi, v))


def clean_music(v):
    """{"file", "volume"} for a track that is still saved, else None (no music)."""
    if not isinstance(v, dict) or not path("music", v.get("file")):
        return None
    return {"file": v["file"], "volume": int(_num(v.get("volume"), 0, 100, 25))}


def clean_pictures(v) -> list:
    out = []
    for p in (v if isinstance(v, list) else [])[:MAX_PICTURES]:
        if not isinstance(p, dict) or not path("pictures", p.get("file")):
            continue
        a = round(_num(p.get("start"), 0, 180, 0), 1)
        b = round(_num(p.get("end"), 0, 180, a + 3), 1)
        if b <= a:
            b = round(a + 1, 1)
        out.append({"file": p["file"], "start": a, "end": b, "pos": p.get("pos") if p.get("pos") in POS else "tr",
                    "size": int(_num(p.get("size"), 10, 100, 30))})
    return out


def render_parts(clip: dict) -> dict:
    """What the renderer needs for this clip: full paths, and picture times kept inside the clip's own length."""
    out = {}
    m = clean_music(clip.get("music"))
    if m:
        out["music"] = {"path": str(path("music", m["file"])), "volume": m["volume"]}
    length = max(0.0, float(clip.get("end", 0)) - float(clip.get("start", 0)))
    pics = []
    for p in clean_pictures(clip.get("pictures")):
        if p["start"] >= length:
            continue
        pics.append({**p, "end": min(p["end"], length), "path": str(path("pictures", p["file"]))})
    if pics:
        out["pictures"] = pics
    return out
