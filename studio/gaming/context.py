"""Scene/context classification from numbers and speech.

This is deliberately evidence-first: it names a stretch `dialogue`, `cutscene`, `exploration`,
`combat`, `menu`, `loading` or `results` only from several weak signs together (brightness, motion,
scene cuts, speech density and existing event labels). It is not a game detector and it never invents
a boss or a victory from one flash. Downstream sequence builders use it to route footage into Story,
Boss/Gauntlet, Combat and Shorts outputs.
"""
from __future__ import annotations

from . import schema

CONTEXTS = {
    "menu", "world_map", "loading", "cutscene", "dialogue", "exploration", "traversal",
    "combat", "boss_fight", "boss_intro", "boss_phase_transition", "death", "respawn",
    "victory", "results", "epilogue", "match", "round", "race",
}
STORY_CONTEXTS = {"cutscene", "dialogue", "exploration", "traversal", "story"}
COMBAT_CONTEXTS = {"combat", "boss_fight", "boss_intro", "boss_phase_transition", "death", "victory",
                   "match", "round", "race"}
MENU_CONTEXTS = {"menu", "world_map", "loading", "results"}


def _num(v, default=0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return float(default)


def _overlaps(e, a, b) -> bool:
    return _num(e.get("start")) < b and _num(e.get("end", e.get("start"))) > a


def _speech(words, a, b) -> float:
    total, spans = 0.0, []
    for w in words or ():
        try:
            s, e = max(a, float(w.get("s", 0))), min(b, float(w.get("e", 0)))
        except (TypeError, ValueError):
            continue
        if e > s:
            spans.append((s, e))
    spans.sort()
    last = None
    for s, e in spans:
        if last is None or s > last:
            total += e - s
            last = e
        elif e > last:
            total += e - last
            last = e
    return total


def _event_counts(events, a, b):
    out = {"combat": 0, "impact": 0, "boss": 0, "boss_intro": 0, "boss_phase": 0,
           "victory": 0, "story": 0, "death": 0, "match": 0, "round": 0, "race": 0}
    for e in events or ():
        if not _overlaps(e, a, b):
            continue
        kind = str(e.get("kind") or "").lower()
        label = str(e.get("label") or "").lower()
        if kind in ("combat", "chase"):
            out["combat"] += 1
        if kind in ("impact", "explosion", "kill", "knockdown", "squad_wipe", "finisher"):
            out["impact"] += 1
        if kind in ("boss", "boss_victory") or "boss" in label:
            out["boss"] += 1
        if kind == "boss_intro" or "boss_intro" in label:
            out["boss_intro"] += 1
        if kind == "boss_phase" or "phase_transition" in label:
            out["boss_phase"] += 1
        if kind in ("victory", "match_end", "finish", "knockout", "perfect_round") or e.get("victory"):
            out["victory"] += 1
        if kind in ("story", "cutscene", "dialogue", "mission", "mission_complete", "discovery", "choice"):
            out["story"] += 1
        if kind in ("death", "respawn", "boss_reset"):
            out["death"] += 1
        if kind in ("match_start", "match_end", "zone_change", "squad_wipe", "revive"):
            out["match"] += 1
        if kind in ("perfect_round", "knockout", "finisher"):
            out["round"] += 1
        if kind in ("lap", "overtake", "drift", "finish", "crash"):
            out["race"] += 1
    return out


def _bucket_context(row, speech_frac: float, counts: dict) -> tuple[str, float, list[str]]:
    bright = _num(row.get("bright"), 120.0)
    dark = _num(row.get("dark"))
    motion = _num(row.get("motion"))
    cut = _num(row.get("cut"))
    ev = []
    if dark >= 0.5 or (bright < 14 and motion < 3):
        ev.append(f"dark {dark:.2f}, bright {bright:.0f}")
        return "loading", 0.7, ev
    if counts["boss_intro"]:
        ev.append("boss-intro label")
        return "boss_intro", 0.7, ev
    if counts["boss_phase"]:
        ev.append("boss-phase label")
        return "boss_phase_transition", 0.7, ev
    if counts["death"] and motion < 8:
        ev.append("death/respawn evidence")
        return "death", 0.55, ev
    if counts["round"]:
        ev.append("round/knockout evidence")
        return "round", 0.6, ev
    if counts["match"]:
        ev.append("match/zone evidence")
        return "match", 0.55, ev
    if counts["race"]:
        ev.append("race/lap evidence")
        return "race", 0.55, ev
    if counts["boss"] and (counts["impact"] or counts["combat"] or counts["victory"]):
        ev.append("boss evidence with combat")
        return "boss_fight", 0.7, ev
    if counts["victory"] and counts["combat"] and motion >= 6:
        ev.append("victory inside measured combat")
        return "victory", 0.65, ev
    if counts["victory"] and not counts["combat"] and motion < 10:
        ev.append("victory evidence, little motion")
        return "results", 0.55, ev
    if (counts["impact"] or counts["combat"]) and motion >= 6:
        ev.append("action events with motion")
        return "combat", 0.65, ev
    if speech_frac >= 0.55 and motion < 8:
        ev.append(f"speech {speech_frac:.0%}, motion {motion:.0f}")
        return ("cutscene" if motion < 3 else "dialogue"), 0.65, ev
    if speech_frac >= 0.2:
        ev.append(f"speech {speech_frac:.0%}")
        return "cutscene", 0.5, ev
    if motion >= 10 or cut >= 0.6:
        ev.append(f"motion {motion:.0f}, cut {cut:.2f}")
        return "traversal", 0.45, ev
    if motion <= 3:
        ev.append(f"still screen (motion {motion:.0f})")
        return "menu", 0.4, ev
    return "exploration", 0.4, ["moving picture, no combat or speech"]


def classify(events, words, digest, duration: float, *, bucket: float | None = None) -> list[dict]:
    """Return merged context intervals for the whole video.

    `digest` is `signalintel.digest` (one row per bucket). Without it the classifier still works from
    events and speech, with lower confidence. Rows are merged only when the context is identical.
    """
    duration = max(0.0, _num(duration))
    bucket = float(bucket or (digest or {}).get("bucket") or 10.0)
    if duration <= 0:
        return []
    rows = (digest or {}).get("rows") or []
    by_t = {round(_num(r.get("t")), 1): r for r in rows if isinstance(r, dict)}
    out, cur = [], None
    t = 0.0
    while t < duration:
        b = min(duration, t + bucket)
        row = by_t.get(round(t, 1)) or {"t": t, "bright": 120.0, "dark": 0.0, "motion": 0.0, "cut": 0.0}
        speech = _speech(words, t, b)
        frac = speech / max(0.05, b - t)
        ctx, conf, ev = _bucket_context(row, frac, _event_counts(events, t, b))
        if ctx == "menu" and t == 0:
            ctx, conf = "menu", 0.45
        if cur and cur["context"] == ctx and abs(cur["end"] - t) <= 0.6:
            cur["end"] = round(b, 2)
            cur["confidence"] = round(max(cur["confidence"], conf), 3)
            for x in ev:
                if x not in cur["evidence"]:
                    cur["evidence"].append(x)
            cur["evidence"] = cur["evidence"][:6]
        else:
            cur = {"start": round(t, 2), "end": round(b, 2), "context": ctx,
                   "confidence": round(conf, 3), "evidence": ev[:6]}
            out.append(cur)
        t = b
    return out


def at(intervals, t: float) -> str:
    for x in intervals or ():
        if _num(x.get("start")) <= t <= _num(x.get("end")):
            return str(x.get("context") or "")
    return ""


def describe(intervals) -> list[dict]:
    return [{"start": x["start"], "end": x["end"], "context": x["context"],
             "confidence": x["confidence"]} for x in (intervals or ())]
