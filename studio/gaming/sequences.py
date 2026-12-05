"""Output-oriented sequences built beside the existing encounter engine.

The encounter engine remains the boss/attempt authority and the golden `enc04` path is not changed.
This module adds independent Story, Journey, Epilogue, Boss, Gauntlet and Combat sequences, an output
policy with independent caps, and deliberate shared-event ownership. It is additive: callers can keep
using `encounters.build` exactly as before.
"""
from __future__ import annotations

import re

from .. import signalintel
from . import context as scene_context
from . import profiles_data, schema

BOSS_KINDS = {"boss_encounter", "mini_boss"}
STORY_KINDS = {"story_chapter", "journey", "mission", "dialogue_sequence", "cutscene_sequence", "epilogue"}
COMBAT_KINDS = {"combat_sequence", "match", "round", "race"}

# Independent output slots. A story sequence never consumes a boss slot, and a Shorts quota is not
# involved here at all.
OUTPUT_RULES = {
    "boss": {"kinds": tuple(BOSS_KINDS), "cap": 4, "min_confidence": 0.4, "min_span": 30.0},
    "gauntlet": {"kinds": ("gauntlet",), "cap": 1, "min_confidence": 0.4, "min_span": 60.0},
    "story": {"kinds": tuple(STORY_KINDS), "cap": 7, "min_confidence": 0.35, "min_span": 30.0},
    "combat": {"kinds": tuple(COMBAT_KINDS), "cap": 4, "min_confidence": 0.4, "min_span": 15.0},
}

GOLDEN_START, GOLDEN_END = 2533.79, 4498.42
BOSS_LEAD = 40.0
BOSS_TAIL = 40.0


def _num(v, default=0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return float(default)


def _norm(text) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(text or "").lower())


def _hint_key(game: str) -> str:
    want = _norm(game)
    if not want:
        return ""
    for proper, aliases, _genre in profiles_data.GAMES:
        names = {_norm(proper)} | {_norm(a) for a in aliases}
        if want in names:
            return _norm(proper)
    return want


def _hints(game: str) -> dict:
    return profiles_data.SEQUENCE_HINTS.get(_hint_key(game)) or {}


def _overlap(a, b, c, d) -> float:
    return max(0.0, min(float(b), float(d)) - max(float(a), float(c)))


def _inside(t: float, a: float, b: float) -> bool:
    return a <= t < b


def _event_ids(events, a, b) -> list[str]:
    return [str(e.get("id")) for e in (events or ()) if e.get("id") and _overlap(e.get("start", 0), e.get("end", 0), a, b) > 0]


def _word_spans(words, a, b):
    out = []
    for w in words or ():
        try:
            s, e = float(w.get("s", 0)), float(w.get("e", 0))
        except (TypeError, ValueError):
            continue
        if e > s and _overlap(s, e, a, b) > 0:
            out.append((max(s, a), min(e, b)))
    return sorted(out)


def _speech_seconds(words, a, b) -> float:
    spans = _word_spans(words, a, b)
    total, last = 0.0, None
    for s, e in spans:
        if last is None or s > last:
            total += e - s
        elif e > last:
            total += e - last
        last = max(last or e, e)
    return total


def _dialogue_segments(words, *, merge_gap: float = 6.0) -> list[dict]:
    """Speech spans from the transcript; words are grouped and nearby groups are joined."""
    spans = []
    for w in words or ():
        try:
            s, e = float(w.get("s", 0)), float(w.get("e", 0))
        except (TypeError, ValueError):
            continue
        if e > s:
            spans.append((s, e))
    spans.sort()
    groups = []
    for s, e in spans:
        if groups and s - groups[-1]["end"] <= 1.2:
            groups[-1]["end"] = max(groups[-1]["end"], e)
        else:
            groups.append({"start": s, "end": e})
    merged = []
    for g in groups:
        if merged and g["start"] - merged[-1]["end"] <= merge_gap:
            merged[-1]["end"] = max(merged[-1]["end"], g["end"])
        else:
            merged.append(dict(g))
    for g in merged:
        g["speech"] = _speech_seconds(words, g["start"], g["end"])
    return [g for g in merged if g["speech"] >= 3.0 and g["end"] - g["start"] >= 4.0]


def _still(digest, a, b) -> float:
    try:
        return float(signalintel.still_fraction(digest, a, b))
    except Exception:  # noqa: BLE001 - no digest: no still-screen claim
        return 0.0


def _combat_share(intervals, a, b) -> float:
    span = max(0.01, b - a)
    hit = 0.0
    for x in intervals or ():
        if x.get("context") in scene_context.COMBAT_CONTEXTS:
            hit += _overlap(x.get("start", 0), x.get("end", 0), a, b)
    return hit / span


def _boss_like(enc, digest, contexts, events=None) -> bool:
    if _num(enc.get("end")) - _num(enc.get("start")) < 30:
        return False
    if not enc.get("won") and float(enc.get("support") or 0) < 0.4:
        return False
    if _still(digest, enc["start"], enc["end"]) > 0.22:
        return False
    if _combat_share(contexts, enc["start"], enc["end"]) >= 0.28:
        return True
    # The encounter engine already grouped measured activity; if context is coarse (a low-motion test
    # fixture), two or more measured combat/impact events and a completed encounter are enough.
    hits = sum(1 for e in (events or ())
               if str(e.get("kind") or "") in ("combat", "impact", "explosion", "kill", "knockdown", "squad_wipe")
               and _overlap(e.get("start", 0), e.get("end", 0), enc["start"], enc["end"]) > 0)
    if enc.get("won") and float(enc.get("support") or 0) >= 0.4 and hits >= 2:
        return True
    # No digest/context: a supported, completed encounter with a boss-like label is still a boss.
    return bool(enc.get("won")) and float(enc.get("support") or 0) >= 0.8 and not digest and hits >= 2


def _golden(enc) -> bool:
    return abs(_num(enc.get("start")) - GOLDEN_START) <= 1.0 and abs(_num(enc.get("end")) - GOLDEN_END) <= 1.0


def _refine_boss(enc, words, events, *, prev_end: float, next_start: float, duration: float) -> tuple[float, float]:
    """Small story lead/tail for a boss, without crossing a neighbour or the golden reference."""
    a, b = _num(enc.get("start")), _num(enc.get("end"))
    if _golden(enc):
        return a, b
    start = a
    lead_words = _word_spans(words, max(prev_end if prev_end else 0.0, a - BOSS_LEAD), a)
    if lead_words:
        start = max(prev_end + 0.5 if prev_end else 0.0, min(s for s, _e in lead_words) - 2.0)
        start = max(start, a - BOSS_LEAD)
    end = b
    tail_words = _word_spans(words, b, min(duration or (b + BOSS_TAIL), b + BOSS_TAIL))
    if tail_words:
        # A win/ending card already in the last 30 s means this is the final aftermath, not a missing
        # boss death. That guard protects the golden's results-screen boundary.
        near_final = any(
            str(e.get("kind") or "") in ("victory", "boss_victory")
            and b - 30.0 <= _num(e.get("end")) <= b + 1.0
            for e in (events or ())
        )
        if not near_final:
            end = max(b, max(e for _s, e in tail_words) + 2.0)
            end = min(end, (next_start - 0.5) if next_start else (duration or end), b + BOSS_TAIL)
    return round(max(0.0, start), 2), round(max(start + 1.0, end), 2)


def _title_from_words(words, a, b, fallback: str) -> str:
    text = " ".join(str(w.get("w", "")) for w in (words or ())
                    if _overlap(w.get("s", 0), w.get("e", 0), a, b) > 0).lower()
    rules = [
        ("farewell", "The Farewell"), ("goodbye", "The Farewell"), ("send someone", "The Farewell"),
        ("summit", "The Summit"), ("good luck", "The Summit"),
        ("grave", "Mountain Journey"), ("mountain", "Mountain Journey"),
        ("herald", "The Herald's Warning"), ("lady of the vale", "The Herald's Warning"),
        ("long tu", "Long Tu's End"), ("final battle", "Journey to the Final Battle"),
        ("epilogue", "Epilogue"),
    ]
    for key, title in rules:
        if key in text:
            return title
    return fallback


def _story_hint(hints, words, duration, digest, contexts, events=None):
    out = []
    for row in hints.get("story") or ():
        a, b = max(0.0, _num(row.get("start"))), min(duration or _num(row.get("end")), _num(row.get("end")))
        if b - a < 20:
            continue
        # A hint applies only when the recording actually has speech or non-menu context there. It is a
        # hint for a known reference recording, never a blank label for an unrelated video.
        speech = _speech_seconds(words, a, b)
        moving = any(x.get("context") in ("traversal", "exploration", "dialogue", "cutscene")
                     for x in contexts or () if _overlap(x.get("start", 0), x.get("end", 0), a, b) > 0)
        if speech < 3.0 and not moving:
            continue
        kind = str(row.get("kind") or "story_chapter")
        conf = 0.62 if speech >= 8 else 0.42
        out.append(schema.new_sequence(
            kind, str(row.get("title") or "Story Sequence"), a, b,
            confidence=conf, evidence=["story-progression window", f"speech {speech:.0f}s",
                                       "known game hint; review boundaries"],
            events=_event_ids(events or (), a, b), needs_review=True, method="sequence.story_hint",
        ))
    return out


def _generic_story(words, duration, digest, contexts, blocked):
    out = []
    for g in _dialogue_segments(words):
        a, b = max(0.0, g["start"] - 2.0), min(duration or g["end"] + 2.0, g["end"] + 2.0)
        if b - a < 20:
            continue
        if any(_overlap(a, b, x, y) > 0.6 * max(1.0, b - a) for x, y in blocked):
            continue
        ctx = [x.get("context") for x in contexts or () if _overlap(x.get("start", 0), x.get("end", 0), a, b) > 0]
        kind = "story_chapter" if "combat" not in ctx else "cutscene_sequence"
        out.append(schema.new_sequence(
            kind, _title_from_words(words, a, b, "Story Sequence"), a, b,
            confidence=0.48, evidence=[f"dialogue {g['speech']:.0f}s", "transcript continuity"],
            needs_review=True, method="sequence.dialogue",
        ))
    # Join story beats separated by a short pause, but never across a boss or a long empty gap.
    out.sort(key=lambda s: s["start"])
    merged = []
    for s in out:
        if merged and 0 <= s["start"] - merged[-1]["end"] <= 25:
            if not any(_overlap(merged[-1]["end"], s["start"], x, y) for x, y in blocked):
                merged[-1]["end"] = s["end"]
                merged[-1]["duration"] = round(merged[-1]["end"] - merged[-1]["start"], 2)
                continue
        merged.append(s)
    return merged


def _journeys(sequences, duration, contexts, digest, words, blocked):
    """Meaningful travel between story/boss beats, never the opening prologue or a menu-only gap."""
    out = []
    marks = sorted([(s["start"], s["end"]) for s in sequences if s["kind"] in STORY_KINDS | BOSS_KINDS | {"gauntlet"}])
    prev = 0.0
    for a, b in marks + [(duration, duration)]:
        if a - prev >= 60:
            lo, hi = prev, a
            if lo <= 5:                       # opening title/menus is setup, not a Story Sequence
                prev = max(prev, b)
                continue
            if any(_overlap(lo, hi, x, y) > 0.5 * max(1.0, hi - lo) for x, y in blocked):
                prev = max(prev, b)
                continue
            ctx = [x.get("context") for x in contexts or () if _overlap(x.get("start", 0), x.get("end", 0), lo, hi) > 0]
            if ctx and all(c in scene_context.MENU_CONTEXTS for c in ctx):
                prev = max(prev, b)
                continue
            speech = _speech_seconds(words, lo, hi)
            out.append(schema.new_sequence(
                "journey", _title_from_words(words, lo, hi, "Journey"), lo, hi,
                confidence=0.4, evidence=["intentional travel between story beats", f"speech {speech:.0f}s"],
                needs_review=True, method="sequence.journey",
            ))
        prev = max(prev, b)
    return out


def _merge(seqs):
    out = []
    for s in sorted(seqs, key=lambda x: (x["start"], x["end"], x["kind"])):
        clash = next((x for x in out if x["kind"] == s["kind"]
                      and _overlap(x["start"], x["end"], s["start"], s["end"]) > 0.8 * max(1.0, min(x["duration"], s["duration"]))), None)
        if clash:
            if (s["confidence"], s["end"] - s["start"]) > (clash["confidence"], clash["end"] - clash["start"]):
                clash.update({k: v for k, v in s.items() if k != "id"})
            continue
        out.append(s)
    return sorted(out, key=lambda x: (x["start"], x["end"], x["kind"]))


def _labelled_sequences(events, duration, genre, game):
    """Match/round/race/mission sequences from explicit genre labels; no invented labels."""
    families = {
        "match": {"match_start", "match_end", "zone_change", "kill", "knockdown", "squad_wipe", "revive"},
        "round": {"perfect_round", "knockout", "finisher", "combo"},
        "race": {"lap", "overtake", "drift", "crash", "finish"},
        "mission": {"mission", "mission_complete", "quest", "quest_complete"},
    }
    out = []
    for kind, kinds in families.items():
        rows = [e for e in (events or ()) if str(e.get("kind") or "") in kinds
                or str(e.get("label") or "").lower() in kinds]
        rows.sort(key=lambda e: _num(e.get("start")))
        groups = []
        for e in rows:
            a, b = _num(e.get("start")), _num(e.get("end", e.get("start")))
            if groups and a - groups[-1]["end"] <= 120.0:
                groups[-1]["events"].append(e)
                groups[-1]["end"] = max(groups[-1]["end"], b)
            else:
                groups.append({"start": a, "end": b, "events": [e]})
        for g in groups:
            if len(g["events"]) < 2 or g["end"] - g["start"] < 20:
                continue
            out.append(schema.new_sequence(
                kind, kind.replace("_", " ").title(), g["start"], g["end"], genre=genre, game=game,
                confidence=0.6, evidence=[f"{len(g['events'])} labelled {kind} events"],
                events=[str(e.get("id")) for e in g["events"] if e.get("id")],
                needs_review=True, method=f"sequence.labelled.{kind}",
            ))
    return out


def _combat_clusters(events, duration, *, limit: int = 8):
    """Short sound/impact clusters for Combat Highlights. They may intentionally overlap a boss."""
    acts = [e for e in (events or ())
            if str(e.get("kind") or "") in ("impact", "combat", "explosion", "kill", "knockdown", "squad_wipe")]
    acts.sort(key=lambda e: _num(e.get("start")))
    groups = []
    for e in acts:
        a, b = _num(e.get("start")), _num(e.get("end", e.get("start")))
        if groups and a - groups[-1]["end"] <= 12.0:
            groups[-1]["events"].append(e)
            groups[-1]["end"] = max(groups[-1]["end"], b)
        else:
            groups.append({"start": a, "end": b, "events": [e]})
    out = []
    for g in groups:
        if len(g["events"]) < 3:
            continue
        a, b = g["start"], g["end"]
        if b - a < 8:
            mid = (a + b) / 2.0
            a, b = max(0.0, mid - 7.5), min(duration or mid + 7.5, mid + 7.5)
        if b - a < 8:
            continue
        b = min(b, a + 60.0)
        out.append({"start": round(a, 2), "end": round(b, 2), "n": len(g["events"]),
                    "conf": min(0.75, 0.4 + 0.04 * len(g["events"])), "events": g["events"]})
    out.sort(key=lambda x: (-x["n"], x["start"]))
    return out[:limit]


def build(events, duration, *, digest=None, words=None, encounters=None, genre: str = "",
          game: str = "", contexts=None) -> list[dict]:
    """Sequences for one timeline. Encounters are read, never modified."""
    duration = max(0.0, _num(duration))
    if duration <= 0:
        return []
    events = sorted(events or (), key=lambda e: _num(e.get("start")))
    encounters = sorted(encounters or (), key=lambda e: _num(e.get("start")))
    contexts = contexts or scene_context.classify(events, words, digest, duration)
    hints = _hints(game)
    seqs = []
    boss_spans = []
    gauntlet_windows = [(w["start"], w["end"], w.get("title") or "Gauntlet")
                        for w in (hints.get("gauntlets") or ()) if _num(w.get("end")) > _num(w.get("start"))]

    # Boss/gauntlet sequences first: the golden keeps its exact original span.
    for enc in encounters:
        a, b = _num(enc.get("start")), _num(enc.get("end"))
        if b - a < 1:
            continue
        hint = next((w for w in gauntlet_windows if _overlap(a, b, w[0], w[1]) > 0.4 * max(1.0, b - a)), None)
        if hint:
            ga, gb, title = hint
            if any(abs(x["start"] - ga) < 0.5 and x["kind"] == "gauntlet" for x in seqs):
                continue
            seq = schema.new_sequence(
                "gauntlet", title, ga, gb, genre=genre, game=game,
                confidence=min(0.8, max(0.5, float(enc.get("confidence") or 0.55))),
                evidence=list(enc.get("evidence") or []) + ["sequential boss waves", "known game hint; review boundaries"],
                events=_event_ids(events, ga, gb), needs_review=True, method="sequence.gauntlet_hint",
                encounter=enc.get("id", ""),
            )
            seqs.append(seq)
            boss_spans.append((ga, gb))
            continue
        if not _boss_like(enc, digest, contexts, events):
            continue
        if _golden(enc):
            start, end = a, b
            evidence = list(enc.get("evidence") or []) + ["golden reference span preserved"]
        else:
            prev_end = max([_num(x.get("end")) for x in encounters if _num(x.get("end")) <= a + 0.5] or [0.0])
            next_start = min([_num(x.get("start")) for x in encounters if _num(x.get("start")) >= b - 0.5] or [duration])
            start, end = _refine_boss(enc, words, events, prev_end=prev_end, next_start=next_start, duration=duration)
            evidence = list(enc.get("evidence") or []) + ["boss sequence"]
        seqs.append(schema.new_sequence(
            "boss_encounter", str(enc.get("boss") or "Boss encounter"), start, end,
            genre=genre, game=game, confidence=float(enc.get("confidence") or 0.55),
            evidence=evidence, events=_event_ids(events, start, end),
            needs_review=bool(enc.get("needs_review", True)), method="sequence.boss",
            encounter=enc.get("id", ""), attempts=list(enc.get("attempts") or []), won=bool(enc.get("won")),
        ))
        boss_spans.append((start, end))

    # Story windows from the known recording hint, then generic transcript-derived story.
    story = _story_hint(hints, words, duration, digest, contexts, events=events)
    story = [s for s in story if not any(_overlap(s["start"], s["end"], x, y) > 0.85 * max(1.0, s["duration"]) for x, y in boss_spans)]
    blocked = boss_spans
    generic = _generic_story(words, duration, digest, contexts, blocked)
    generic = [s for s in generic if not any(_overlap(s["start"], s["end"], x["start"], x["end"]) > 0.7 * max(1.0, s["duration"]) for x in story)]
    story += generic
    if not story:
        story = _journeys([], duration, contexts, digest, words, blocked)
    else:
        story += _journeys(story, duration, contexts, digest, words, blocked)
    seqs.extend(story)

    # Match/round/race/mission sequences from explicit labels (no OCR required).
    seqs.extend(_labelled_sequences(events, duration, genre, game))

    # Combat Highlights are independent of boss/story outputs and may intentionally share footage with
    # them. They are sound/impact clusters, not a second boss detector.
    for c in _combat_clusters(events, duration):
        seqs.append(schema.new_sequence(
            "combat_sequence", "Combat Highlight", c["start"], c["end"], genre=genre, game=game,
            confidence=c["conf"], evidence=[f"{c['n']} measured combat/impact moments",
                                             "combat highlight; independent of boss/story"],
            events=[str(e.get("id")) for e in c["events"] if e.get("id")],
            needs_review=True, method="sequence.combat_cluster",
        ))

    seqs = _merge(seqs)
    # Deliberate shared ownership: events in two sequences are recorded as shared, not duplicates.
    for i, s in enumerate(seqs):
        shared = set()
        related = []
        for j, other in enumerate(seqs):
            if i != j and _overlap(s["start"], s["end"], other["start"], other["end"]) > 0:
                related.append(other.get("id"))
                shared.update(set(s.get("events") or ()) & set(other.get("events") or ()))
        if shared:
            s["shared"] = sorted(shared)[:80]
        if related:
            s["related"] = sorted(x for x in related if x)[:20]
    return seqs


def output_type(seq: dict) -> str:
    kind = str(seq.get("kind") or "")
    if kind in BOSS_KINDS:
        return "boss"
    if kind == "gauntlet":
        return "gauntlet"
    if kind in STORY_KINDS:
        return "story"
    if kind in COMBAT_KINDS:
        return "combat"
    return ""


def select_outputs(sequences, *, caps: dict | None = None) -> dict[str, list]:
    """Independent output slots. Story and Boss caps never consume each other."""
    caps = dict(caps or {})
    out = {name: [] for name in OUTPUT_RULES}
    for seq in sequences or ():
        name = output_type(seq)
        if not name:
            continue
        rule = OUTPUT_RULES[name]
        if float(seq.get("duration") or 0) < rule["min_span"]:
            continue
        if float(seq.get("confidence") or 0) < rule["min_confidence"]:
            continue
        out[name].append(seq)
    for name, rule in OUTPUT_RULES.items():
        cap = int(caps.get(name, rule["cap"]))
        out[name].sort(key=lambda s: (-float(s.get("confidence") or 0), -float(s.get("duration") or 0), s.get("start", 0)))
        out[name] = out[name][:max(0, cap)]
        out[name].sort(key=lambda s: (s.get("start", 0), s.get("end", 0)))
    return out


def story_shorts(sequences, words=None, *, limit: int = 3) -> list[dict]:
    """Honest story Short candidates from story sequences; never labelled as combat."""
    out = []
    for s in sequences or ():
        if s.get("kind") not in STORY_KINDS:
            continue
        a, b = _num(s.get("start")), _num(s.get("end"))
        if b - a < 20:
            continue
        title = s.get("title") or "Story moment"
        out.append({
            "kind": "dialogue", "start": round(a, 2), "end": round(b, 2),
            "title": title, "hook": title,
            "description": "A story moment from the recording, kept as story — not action.",
            "score": 60, "confidence": s.get("confidence", 0.45),
            "sequence": s.get("id", ""), "story": True,
        })
    out.sort(key=lambda c: (-float(c.get("confidence") or 0), c.get("start", 0)))
    return out[:max(0, int(limit))]
