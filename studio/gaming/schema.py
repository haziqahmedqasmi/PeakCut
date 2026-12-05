"""Gaming-intelligence data model.

Everything is plain JSON-friendly dictionaries so it can be written beside a job (`gaming.json`) and
read by older/newer code without a migration. The important rule is that every event carries evidence,
a confidence and the method that found it; nothing here invents a game event from a single weak sign.
"""
from __future__ import annotations

import math
import time
import uuid

# The shared vocabulary. Genre modules may use a subset; unknown labels stay "unknown", never a guess.
KINDS = {
    "boss_intro", "boss_phase", "boss_victory", "death", "respawn", "boss_reset",
    "kill", "knockdown", "squad_wipe", "revive", "zone_change", "match_start", "match_end",
    "mission", "mission_complete", "discovery", "cutscene", "story", "choice",
    "overtake", "drift", "jump", "crash", "finish", "lap",
    "goal", "assist", "save", "penalty", "comeback",
    "combo", "finisher", "perfect_round", "knockout",
    "scare", "survival", "craft", "build", "puzzle",
    # measured clues from the picture numbers (never a free label):
    "screen_fade", "near_death", "dialogue",
    "combat", "impact", "explosion", "victory", "chase", "stunt", "fail", "glitch",
    "action", "unknown",
}
SOURCES = {"measured", "vision", "ocr", "speech", "audio", "sound", "manual", "inferred"}
OUTCOMES = {"failed", "victory", "unknown"}

# Output-oriented sequences. An encounter stays a boss-specific record; a sequence can be a story
# chapter, a journey, a gauntlet, a match or a combat compilation. They share the same timeline and
# may intentionally reference the same event (e.g. a boss reveal that is also a story beat).
SEQUENCE_KINDS = {
    "story_chapter", "journey", "mission", "dialogue_sequence", "cutscene_sequence",
    "boss_encounter", "mini_boss", "gauntlet", "combat_sequence", "match", "round", "race",
    "epilogue", "compilation",
}



def _ident(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _num(value, default=0.0) -> float:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return float(default)
    return f if math.isfinite(f) else float(default)


def _clamp(value, lo, hi):
    return max(lo, min(hi, value))


def new_event(kind: str, start: float, end: float, *, peak: float | None = None, score: float = 50,
              confidence: float = 0.5, source: str = "measured", method: str = "",
              evidence=(), parent: str = "", attempt: str = "", phase: str = "",
              related=(), label: str = "", **extra) -> dict:
    """One event. Boundaries are kept in order; a zero-length event gets half a second."""
    a, b = _num(start), _num(end)
    if b <= a:
        b = a + 0.5
    kind = kind if kind in KINDS else "unknown"
    source = source if source in SOURCES else "inferred"
    ev = {
        "id": _ident("ev"),
        "kind": kind,
        "label": str(label or kind)[:80],
        "start": round(max(0.0, a), 2),
        "end": round(max(a + 0.05, b), 2),
        "peak": round(_clamp(_num(peak, (a + b) / 2), a, b), 2),
        "score": int(round(_clamp(_num(score, 50), 0, 100))),
        "confidence": round(_clamp(_num(confidence, 0.5), 0.0, 1.0), 3),
        "source": source,
        "method": str(method or "")[:160],
        "evidence": [str(x)[:160] for x in (evidence or ()) if str(x).strip()][:6],
        "parent": str(parent or ""),
        "attempt": str(attempt or ""),
        "phase": str(phase or ""),
        "related": [str(x) for x in (related or ()) if str(x)][:12],
        "corrections": [],
        "created": time.time(),
    }
    if extra:
        for k, v in extra.items():
            if k.startswith("_"):
                continue
            ev[k] = v
    return ev


def new_attempt(number: int, start: float, end: float, *, outcome: str = "unknown",
                highest_phase: int = 0, death: float | None = None, confidence: float = 0.5,
                evidence=(), events=()) -> dict:
    outcome = outcome if outcome in OUTCOMES else "unknown"
    return {
        "id": _ident("att"),
        "number": max(1, int(number or 1)),
        "start": round(max(0.0, _num(start)), 2),
        "end": round(max(_num(start) + 0.05, _num(end)), 2),
        "outcome": outcome,
        "highest_phase": max(0, int(highest_phase or 0)),
        "death": None if death is None else round(max(0.0, _num(death)), 2),
        "confidence": round(_clamp(_num(confidence, 0.5), 0.0, 1.0), 3),
        "evidence": [str(x)[:160] for x in (evidence or ()) if str(x).strip()][:6],
        "events": [str(x) for x in (events or ()) if str(x)][:40],
        "corrections": [],
    }


def new_encounter(boss: str, *, genre: str = "soulslike", attempts=(), phases=(),
                  confidence: float = 0.5, evidence=(), start: float = 0, end: float = 0) -> dict:
    return {
        "id": _ident("enc"),
        "boss": str(boss or "Boss")[:80],
        "genre": str(genre or "soulslike")[:30],
        "attempts": [str(x) for x in (attempts or ()) if str(x)],
        "phases": [int(x) for x in (phases or ()) if int(x) > 0],
        "start": round(max(0.0, _num(start)), 2),
        "end": round(max(_num(start), _num(end)), 2),
        "confidence": round(_clamp(_num(confidence, 0.5), 0.0, 1.0), 3),
        "evidence": [str(x)[:160] for x in (evidence or ()) if str(x).strip()][:8],
        "corrections": [],
    }


def new_sequence(kind: str, title: str, start: float, end: float, *, genre: str = "",
                 game: str = "", confidence: float = 0.5, evidence=(), events=(), shared=(),
                 parent: str = "", related=(), needs_review: bool = False, method: str = "",
                 **extra) -> dict:
    """One output-oriented sequence (story chapter, journey, boss/gauntlet, match, round, race).

    `events` are the primary event ids; `shared` are event ids deliberately also referenced by another
    sequence (a boss reveal can be both the boss intro and a story beat). Nothing here creates a clip or
    changes the existing encounter records.
    """
    a, b = _num(start), _num(end)
    if b <= a:
        b = a + 1.0
    kind = kind if kind in SEQUENCE_KINDS else "story_chapter"
    seq = {
        "id": _ident("seq"),
        "kind": kind,
        "title": str(title or kind.replace("_", " ").title())[:120],
        "start": round(max(0.0, a), 2),
        "end": round(max(a + 0.05, b), 2),
        "duration": round(max(0.05, b - a), 2),
        "genre": str(genre or "")[:30],
        "game": str(game or "")[:80],
        "confidence": round(_clamp(_num(confidence, 0.5), 0.0, 1.0), 3),
        "evidence": [str(x)[:160] for x in (evidence or ()) if str(x).strip()][:10],
        "events": [str(x) for x in (events or ()) if str(x)][:300],
        "shared": [str(x) for x in (shared or ()) if str(x)][:80],
        "parent": str(parent or ""),
        "related": [str(x) for x in (related or ()) if str(x)][:20],
        "needs_review": bool(needs_review),
        "method": str(method or "")[:160],
        "corrections": [],
        "created": time.time(),
    }
    if extra:
        for k, v in extra.items():
            if not str(k).startswith("_"):
                seq[k] = v
    return seq


def new_timeline(job_id: str, *, user: str = "", duration: float = 0, game: str = "",
                 genre: str = "", profile: str = "") -> dict:
    return {
        "v": 1,
        "job": str(job_id or ""),
        "user": str(user or ""),
        "duration": round(max(0.0, _num(duration)), 2),
        "game": str(game or "")[:80],
        "genre": str(genre or "")[:30],
        "profile": str(profile or "")[:60],
        "events": [],
        "attempts": [],
        "encounters": [],
        "sequences": [],
        "windows": [],
        "corrections": [],
        "source": {},
        "created": time.time(),
        "updated": time.time(),
        "status": "empty",
    }


def validate_event(ev) -> dict:
    """Return a cleaned event, raising ValueError for something that cannot be a real event."""
    if not isinstance(ev, dict):
        raise ValueError("An event must be an object.")
    kind = str(ev.get("kind") or "unknown").lower()
    if kind not in KINDS:
        kind = "unknown"
    a, b = _num(ev.get("start")), _num(ev.get("end"))
    if not math.isfinite(a) or not math.isfinite(b) or a < 0 or b < a:
        raise ValueError("An event needs a valid time range.")
    out = dict(ev)
    out["kind"] = kind
    out["start"] = round(a, 2)
    out["end"] = round(max(a + 0.05, b), 2)
    out["score"] = int(round(_clamp(_num(ev.get("score"), 50), 0, 100)))
    out["confidence"] = round(_clamp(_num(ev.get("confidence"), 0.5), 0.0, 1.0), 3)
    out["evidence"] = [str(x)[:160] for x in (ev.get("evidence") or ()) if str(x).strip()][:6]
    out["source"] = str(ev.get("source") or "inferred")
    if out["source"] not in SOURCES:
        out["source"] = "inferred"
    out.setdefault("corrections", [])
    return out


def sort_events(events) -> list:
    return sorted((validate_event(e) for e in (events or ())), key=lambda e: (e["start"], e["end"]))


def validate_sequence(seq) -> dict:
    """Return a cleaned sequence, raising ValueError for one that cannot be real."""
    if not isinstance(seq, dict):
        raise ValueError("A sequence must be an object.")
    kind = str(seq.get("kind") or "story_chapter").lower()
    if kind not in SEQUENCE_KINDS:
        kind = "story_chapter"
    a, b = _num(seq.get("start")), _num(seq.get("end"))
    if not math.isfinite(a) or not math.isfinite(b) or a < 0 or b < a:
        raise ValueError("A sequence needs a valid time range.")
    out = dict(seq)
    out["kind"] = kind
    out["title"] = str(seq.get("title") or kind.replace("_", " ").title())[:120]
    out["start"] = round(a, 2)
    out["end"] = round(max(a + 0.05, b), 2)
    out["duration"] = round(out["end"] - out["start"], 2)
    out["confidence"] = round(_clamp(_num(seq.get("confidence"), 0.5), 0.0, 1.0), 3)
    out["evidence"] = [str(x)[:160] for x in (seq.get("evidence") or ()) if str(x).strip()][:10]
    out["events"] = [str(x) for x in (seq.get("events") or ()) if str(x)][:300]
    out["shared"] = [str(x) for x in (seq.get("shared") or ()) if str(x)][:80]
    out["related"] = [str(x) for x in (seq.get("related") or ()) if str(x)][:20]
    out["needs_review"] = bool(seq.get("needs_review"))
    out.setdefault("corrections", [])
    return out


def sort_sequences(sequences) -> list:
    return sorted((validate_sequence(s) for s in (sequences or ())), key=lambda s: (s["start"], s["end"], s["kind"]))


def summary(tl: dict) -> dict:
    events = tl.get("events") or []
    seqs = tl.get("sequences") or []
    return {
        "events": len(events),
        "kinds": {k: sum(1 for e in events if e.get("kind") == k) for k in sorted({e.get("kind") for e in events if e.get("kind")})},
        "attempts": len(tl.get("attempts") or []),
        "encounters": len(tl.get("encounters") or []),
        "sequences": len(seqs),
        "sequence_kinds": {k: sum(1 for s in seqs if s.get("kind") == k) for k in sorted({s.get("kind") for s in seqs if s.get("kind")})},
        "game": tl.get("game", ""),
        "genre": tl.get("genre", ""),
        "profile": tl.get("profile", ""),
        "status": tl.get("status", ""),
        "needs_review": sum(1 for e in events if float(e.get("confidence", 0)) < 0.55),
    }
