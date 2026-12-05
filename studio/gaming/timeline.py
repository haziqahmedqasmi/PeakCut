"""Persistent event timeline for one job.

`gaming.json` sits beside `visual.json`. It stores events, attempts, encounters, scanned windows and
manual corrections. Reopening a job reuses it when the source has not changed, so a long recording is
not analysed twice.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from . import schema


def path(job_dir: str | Path) -> Path:
    return Path(job_dir) / "gaming.json"


def fingerprint(source: str | Path | None) -> dict:
    if not source:
        return {}
    try:
        p = Path(source)
        st = p.stat()
        return {"name": p.name, "size": int(st.st_size), "mtime": int(st.st_mtime_ns // 1_000_000)}
    except OSError:
        return {}


def _same_source(tl: dict, source: str | Path | None) -> bool:
    cur = fingerprint(source)
    old = tl.get("source") or {}
    if not cur or not old:
        return True
    return cur.get("size") == old.get("size") and cur.get("mtime") == old.get("mtime")


def load(job_dir: str | Path, *, job_id: str = "", user: str = "", duration: float = 0,
         source: str | Path | None = None, game: str = "", genre: str = "", profile: str = "") -> dict:
    """The saved timeline, or a new empty one when there is none or the source changed."""
    f = path(job_dir)
    try:
        tl = json.loads(f.read_text(encoding="utf-8"))
        if not isinstance(tl, dict) or tl.get("v") != 1 or not _same_source(tl, source):
            raise ValueError
        tl.setdefault("events", [])
        tl.setdefault("attempts", [])
        tl.setdefault("encounters", [])
        tl.setdefault("sequences", [])
        tl.setdefault("windows", [])
        tl.setdefault("corrections", [])
        return tl
    except (OSError, ValueError):
        tl = schema.new_timeline(job_id, user=user, duration=duration, game=game, genre=genre, profile=profile)
        tl["source"] = fingerprint(source)
        return tl


def save(job_dir: str | Path, tl: dict) -> bool:
    tl["updated"] = time.time()
    f = path(job_dir)
    tmp = f.with_suffix(".json.tmp")
    try:
        tmp.write_text(json.dumps(tl, indent=1, ensure_ascii=False), encoding="utf-8")
        for _ in range(5):
            try:
                tmp.replace(f)
                return True
            except PermissionError:
                time.sleep(0.05)
        f.write_text(tmp.read_text(encoding="utf-8"), encoding="utf-8")
        tmp.unlink(missing_ok=True)
        return True
    except OSError:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def _overlap(a: dict, b: dict) -> float:
    lo, hi = max(float(a["start"]), float(b["start"])), min(float(a["end"]), float(b["end"]))
    return max(0.0, hi - lo)


def _clash(a: dict, b: dict) -> bool:
    span = max(0.5, min(float(a["end"]) - float(a["start"]), float(b["end"]) - float(b["start"])))
    return _overlap(a, b) > 0.6 * span and (a.get("kind") == b.get("kind") or a.get("label") == b.get("label"))


def merge_events(tl: dict, events, *, dedupe: bool = True) -> list:
    """Add events, dropping near-duplicates. A stronger event replaces a weaker overlapping one."""
    existing = tl.setdefault("events", [])
    added = []
    for raw in events or ():
        try:
            ev = schema.validate_event(raw)
        except ValueError:
            continue
        if dedupe:
            clash = next((e for e in existing if _clash(e, ev)), None)
            if clash is not None:
                if (ev.get("confidence", 0), ev.get("score", 0)) > (clash.get("confidence", 0), clash.get("score", 0)):
                    clash.update({k: v for k, v in ev.items() if k != "id"})
                continue
        if not any(e.get("id") == ev.get("id") for e in existing):
            existing.append(ev)
            added.append(ev)
    existing.sort(key=lambda e: (e["start"], e["end"]))
    tl["status"] = "analysed" if existing else "empty"
    return added


def add_attempt(tl: dict, attempt: dict) -> dict:
    tl.setdefault("attempts", []).append(attempt)
    tl["attempts"].sort(key=lambda a: (a.get("start", 0), a.get("number", 0)))
    return attempt


def add_encounter(tl: dict, encounter: dict) -> dict:
    tl.setdefault("encounters", []).append(encounter)
    tl["encounters"].sort(key=lambda e: e.get("start", 0))
    return encounter


def add_sequence(tl: dict, sequence: dict) -> dict:
    """Add a first-class output sequence. Deliberate overlaps are kept; identical ids are not duplicated."""
    seq = schema.validate_sequence(sequence)
    existing = tl.setdefault("sequences", [])
    if any(s.get("id") == seq.get("id") for s in existing):
        return next(s for s in existing if s.get("id") == seq.get("id"))
    existing.append(seq)
    existing.sort(key=lambda s: (s.get("start", 0), s.get("end", 0), s.get("kind", "")))
    return seq


def sequences(tl: dict, *, kind: str = "") -> list:
    out = [s for s in (tl.get("sequences") or []) if not kind or s.get("kind") == kind]
    return sorted(out, key=lambda s: (s.get("start", 0), s.get("end", 0), s.get("kind", "")))


def mark_window(tl: dict, start: float, end: float, *, quality: str = "", fps: float = 0.0) -> None:
    tl.setdefault("windows", []).append({"start": round(float(start), 2), "end": round(float(end), 2),
                                          "quality": quality, "fps": round(float(fps), 3), "at": time.time()})


def window_done(tl: dict, start: float, end: float) -> bool:
    for w in tl.get("windows") or []:
        if abs(float(w.get("start", -1)) - start) < 0.5 and abs(float(w.get("end", -1)) - end) < 0.5:
            return True
    return False


def correct(tl: dict, item_id: str, field: str, value, *, by: str = "user") -> dict:
    """Correct one event/attempt/encounter/sequence field and keep the old value as evidence."""
    for key in ("events", "attempts", "encounters", "sequences"):
        for item in tl.get(key) or []:
            if item.get("id") != item_id:
                continue
            allowed = ("start", "end", "kind", "label", "outcome", "highest_phase", "phase", "boss")
            if key == "sequences":
                allowed += ("title", "needs_review")
            if field not in allowed:
                raise ValueError("That field cannot be corrected.")
            old = item.get(field)
            new = value
            if field in ("start", "end"):
                new = round(max(0.0, float(value)), 2)
            elif field == "highest_phase":
                new = max(0, int(value))
            elif field == "needs_review":
                new = bool(value)
            elif field == "kind":
                valid = schema.SEQUENCE_KINDS if key == "sequences" else schema.KINDS
                new = str(value).lower() if str(value).lower() in valid else item.get("kind", "unknown")
            else:
                new = str(value)[:120 if field == "title" else 80]
            item[field] = new
            item.setdefault("corrections", []).append({"by": str(by or "user")[:40], "at": time.time(),
                                                       "field": field, "from": old, "to": new})
            tl.setdefault("corrections", []).append({"item": item_id, "field": field, "from": old, "to": new,
                                                     "by": str(by or "user")[:40], "at": time.time()})
            if field in ("start", "end"):
                if key == "events":
                    tl["events"].sort(key=lambda e: (e.get("start", 0), e.get("end", 0)))
                elif key == "sequences":
                    tl["sequences"].sort(key=lambda s: (s.get("start", 0), s.get("end", 0), s.get("kind", "")))
            return item
    raise ValueError("No such event, attempt, encounter or sequence.")


def query(tl: dict, start: float = 0, end: float = 1e12, kind: str = "") -> list:
    out = []
    for e in tl.get("events") or []:
        if kind and e.get("kind") != kind:
            continue
        if float(e.get("end", 0)) < start or float(e.get("start", 0)) > end:
            continue
        out.append(e)
    return sorted(out, key=lambda e: (e["start"], e["end"]))


def clear_cache(job_dir: str | Path) -> bool:
    try:
        path(job_dir).unlink(missing_ok=True)
        return True
    except OSError:
        return False
