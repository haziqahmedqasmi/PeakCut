"""Fonts people bring themselves: any .ttf or .otf file put in the my-fonts folder (in the data folder) can be picked
for captions and headings in Styles. Its key is "my:" and the file name.

A font file is only read for the few facts the captions need (its name and how tall its letters are). Broken files,
very big ones, odd file names and copies of a bundled font are left out of the list rather than causing errors."""
import re
import struct
from pathlib import Path

from . import config

PREFIX = "my:"
TYPES = (".ttf", ".otf")
MAX_MB = 40            # a font file bigger than this is skipped: real caption fonts are far smaller
MAX_FILES = 500        # a folder holding more is read only this far, so the list stays quick
# file names the page and the caption file can carry safely: letters, digits, spaces and a few marks
SAFE_NAME = re.compile(r"^[\w .()+&-]{1,120}\.(ttf|otf)$", re.I)
BUNDLED_DIR = Path(__file__).resolve().parent / "fonts"

NOTE = """Your own caption fonts

Put .ttf or .otf font files in this folder and they can be picked for captions and headings in PeakCut,
under Styles. They show up the next time you open Styles.

A font you have installed on this computer can be copied here from its fonts folder
(C:\\Windows\\Fonts on Windows, Font Book > Show in Finder on a Mac).

Check that a font's licence lets you use it in videos you publish.
"""


def folder() -> Path:
    return config.MY_FONTS_DIR


def write_note():
    """A short how-to in the folder, so whoever opens it knows what it is for."""
    try:
        folder().mkdir(parents=True, exist_ok=True)
        note = folder() / "README.txt"
        if not note.exists():
            note.write_text(NOTE, encoding="utf-8")
    except OSError:
        pass     # a folder that cannot be written to still works for fonts put there by hand


def read_info(path: Path) -> dict:
    """The few facts needed from a font file, read without loading all of it: its names, and the sizes the caption
    renderer works with. Raises on anything that is not a usable font."""
    with open(path, "rb") as fh:
        head = fh.read(12)
        if head[:4] not in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
            raise ValueError("not a single font file")
        n = struct.unpack(">H", head[4:6])[0]
        if not 0 < n < 100:
            raise ValueError("bad table count")
        tables = {}
        d = fh.read(16 * n)
        for i in range(n):
            tag, _, off, ln = struct.unpack(">4sIII", d[16 * i: 16 * i + 16])
            tables[tag] = (off, ln)

        def table(tag, most=1 << 20):
            off, ln = tables[tag]
            fh.seek(off)
            return fh.read(min(ln, most))
        hd, os2, nm = table(b"head", 64), table(b"OS/2", 100), table(b"name")
    info = {"upm": struct.unpack(">H", hd[18:20])[0]}
    info["asc"], info["desc"] = struct.unpack(">HH", os2[74:78])                 # what the renderer sizes the font by
    has_cap = struct.unpack(">H", os2[0:2])[0] >= 2 and len(os2) >= 90          # older font files do not say how tall capitals are
    info["cap"] = (has_cap and struct.unpack(">h", os2[88:90])[0]) or int(info["upm"] * 0.7)
    if not (info["upm"] and info["asc"] + info["desc"] > 0 and info["cap"] > 0):
        raise ValueError("font sizes missing")
    names = {}
    count, strings = struct.unpack(">HH", nm[2:6])
    for want in ("win", "mac"):                                                  # English Windows names; older Mac-only ones if that is all
        for i in range(count):
            plat, enc, lang, nid, ln, off = struct.unpack(">6H", nm[6 + 12 * i: 18 + 12 * i])
            raw = nm[strings + off: strings + off + ln]
            if nid in names:
                continue
            if want == "win" and plat == 3 and lang in (0x409, 0):
                names[nid] = raw.decode("utf-16-be", "replace")
            elif want == "mac" and plat == 1 and enc == 0:
                names[nid] = raw.decode("latin-1")
    info["names"] = names
    return info


def _usable_name(names: dict) -> str:
    """The name the caption renderer finds the font by: its full name, or its PostScript name when the full name
    holds a character the caption file cannot carry."""
    for nid in (4, 6):
        v = (names.get(nid) or "").strip()
        if v and v.isprintable() and not re.search(r"[,{}\\]", v):
            return v
    return ""


_bundled: set = set()


def _bundled_names() -> set:
    """Every name the bundled fonts go by: a copy of one of them brought again is not listed twice."""
    if not _bundled:
        for p in BUNDLED_DIR.glob("*.ttf"):
            try:
                _bundled.update(v for k, v in read_info(p)["names"].items() if k in (1, 4, 6) and v)
            except Exception:  # noqa: BLE001
                pass
    return set(_bundled)


_scan: dict = {}   # what was in the folder, and the fonts found: re-read only when the folder changes


def fonts() -> dict:
    """The fonts in the my-fonts folder: key -> {"name": the name inside the file, "file", "path"}."""
    d = folder()
    try:
        files = sorted((p for p in d.iterdir() if p.suffix.lower() in TYPES), key=lambda p: p.name.lower())[:MAX_FILES]
        stats = [(p, p.stat()) for p in files]
    except OSError:
        return {}
    sig = (str(d), tuple((p.name, s.st_mtime_ns, s.st_size) for p, s in stats))
    if _scan.get("sig") == sig:
        return dict(_scan["fonts"])
    out, seen = {}, _bundled_names()
    for p, s in stats:
        if not p.is_file() or s.st_size > MAX_MB * 1e6 or not SAFE_NAME.match(p.name):
            continue
        try:
            name = _usable_name(read_info(p)["names"])
        except Exception:  # noqa: BLE001 - a broken or unusual font file is left out of the list, not an error
            continue
        if not name or name in seen:
            continue
        seen.add(name)
        out[PREFIX + p.name] = {"name": name, "file": p.name, "path": p}
    _scan.update(sig=sig, fonts=out)
    return dict(out)


def get(key):
    """One font someone brought, by its key, or None when it is not (or no longer) in the folder."""
    if not isinstance(key, str) or not key.startswith(PREFIX):
        return None
    return fonts().get(key)
