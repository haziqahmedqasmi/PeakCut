"""From signals to clips: boundaries, scores, and words that are true.

The visual engine finds bursts of action and the sound engine finds sharp impacts.
Neither knows what a clip is. This module turns them into clip candidates that the
rest of PeakCut already understands (start, end, score, hook, title, description,
hashtags), and keeps two promises:

1. A clip holds the moment. It starts before the action and ends after the payoff,
   and it is never shorter than the minimum or longer than the maximum.
2. The words are earned. A generic burst is "intense gameplay", not a boss kill.
   Names of specific events (boss, parry, kill) are used only when a stronger pass
   labelled them. A silent but strong moment can outrank a weak talking one.

The copy is written here without an AI, so silent gameplay still gets titles and
tags. When an AI is available, studio/visionai.py may label the events first and
the copy follows those labels; it never invents one.
"""

from __future__ import annotations

import re

from . import games

KINDS = {"boss", "victory", "clutch", "parry", "kill", "combat", "impact", "explosion",
         "chase", "stunt", "discovery", "fail", "glitch", "action", "unknown"}

CATEGORY = {"victory": "clutch", "clutch": "clutch", "parry": "clutch", "kill": "clutch", "boss": "clutch",
            "impact": "shock", "explosion": "shock", "fail": "fail", "glitch": "funny", "combat": "other",
            "chase": "other", "stunt": "other", "discovery": "story", "action": "other", "unknown": "other"}

# two variants each, so two clips of the same kind do not read the same
COPY = {
    "boss": [("That Boss Fight Was Insane", "A boss fight, start to finish."),
             ("This Boss Did Not Stand a Chance", "A boss fight that turned around.")],
    "victory": [("The Perfect Finish", "The moment the run was won."),
                ("That Was a Clean Win", "A win worth watching again.")],
    "clutch": [("Clutch of the Game", "A moment that could have gone either way."),
               ("That Was Too Close", "A clutch moment, caught live.")],
    "parry": [("Perfect Deflection", "A parry at exactly the right moment."),
              ("He Read That Attack", "A perfect defensive play.")],
    "kill": [("Insane Elimination", "A fast elimination."),
             ("That Was One Shot", "An elimination worth a replay.")],
    "impact": [("The Impact Was Insane", "A hit that changed the moment."),
               ("You Heard That One", "A big impact, caught on the recording.")],
    "explosion": [("That Explosion Was Insane", "A big explosion in the middle of the action."),
                  ("Everything Went Up", "An explosion worth a replay.")],
    "chase": [("The Craziest Police Chase", "A chase that kept going."),
              ("They Almost Got Away", "A chase worth watching to the end.")],
    "stunt": [("That Stunt Actually Worked", "A stunt that paid off."),
              ("He Really Sent It", "A risky move, caught live.")],
    "discovery": [("Nobody Expected This", "A discovery in the middle of the game."),
                  ("He Found Something", "A moment worth pausing for.")],
    "fail": [("He Really Thought That Would Work", "A plan that did not survive contact."),
             ("That Went Wrong Fast", "A fail worth a replay.")],
    "glitch": [("This Game Broke", "A glitch in the middle of the action."),
               ("That Should Not Be Possible", "A strange moment in the game.")],
    "combat": [("This Fight Was Wild", "A burst of intense combat."),
               ("It Got Hectic Fast", "A hectic stretch of gameplay.")],
    "action": [("Pure Gameplay Chaos", "A wild stretch of gameplay."),
               ("Everything Happened at Once", "A busy, intense moment.")],
    "unknown": [("This Moment Was Wild", "A strong moment from the recording."),
                ("You Had to See This", "A moment worth a replay.")],
}
EVENT_TAG = {"victory": "clutch", "clutch": "clutch", "parry": "parry", "kill": "clutch", "boss": "bossfight",
             "impact": "insane", "explosion": "explosion", "chase": "chase", "stunt": "stunt",
             "fail": "fails", "glitch": "glitch", "combat": "gameplay", "action": "gameplay",
             "discovery": "gaming", "unknown": "gaming"}


def kind_of(event) -> str:
    k = str((event or {}).get("kind") or "action").lower()
    return k if k in KINDS else "action"


def _clean(text, limit=100) -> str:
    s = re.sub(r"\s{2,}", " ", str(text or "")).strip()
    return s[:limit].rstrip()


def _num(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _window(event: dict, duration: float, min_len: int, max_len: int) -> tuple[float, float]:
    """Where the clip starts and ends: before the action, after the payoff, inside the limits."""
    start = float(event.get("start", 0.0))
    end = float(event.get("end", start + min_len))
    peak = float(event.get("peak", (start + end) / 2))
    dur = max(0.5, end - start)
    lead = min(9.0, max(4.0, min_len * 0.3))
    tail = min(9.0, max(5.0, min_len * 0.3))
    target = min(max_len, max(min_len, dur + lead + tail))
    if dur >= max_len:                      # a long fight: keep the strongest part, not the whole thing
        a = peak - target * 0.55
    else:
        a = start - lead
    a = max(0.0, min(a, max(0.0, duration - target)))
    b = min(duration, a + target)
    if b - a < min_len:                     # the end of the video: take the minimum before it
        b = min(duration, a + min_len)
        a = max(0.0, b - min_len)
    return round(a, 2), round(b, 2)


def _score(event: dict, game: str | None, kind: str) -> int:
    base = _num(event.get("score"), 55.0)
    if event.get("audio"):
        base += 6
    if event.get("hud"):
        base += 3
    if event.get("victory"):
        base += 8
    if event.get("impact"):
        base += 4
    if kind in ("boss", "clutch", "parry", "victory"):
        base += 5
    if kind in ("action", "unknown"):
        base -= 4
    if game:
        base += 2
    return int(max(40, min(98, round(base))))


def _copy_for(kind: str, game: str | None, n: int) -> dict:
    options = COPY.get(kind) or COPY["unknown"]
    hook, description = options[n % len(options)]
    game_name = games.name_of(game) if game else ""
    title = f"{hook} – {game_name}" if game_name and len(hook) + len(game_name) < 85 else hook
    desc = description
    if game_name:
        desc = f"{description} {game_name} gameplay, caught in the recording."
    tags = []
    for t in games.tags_of(game)[:2]:
        t = re.sub(r"\W", "", t or "")[:30]
        if t:
            tags.append(t)
    for t in (EVENT_TAG.get(kind, "gaming"), "GamingShorts", "Gameplay"):
        if t.lower() not in {x.lower() for x in tags}:
            tags.append(t)
    return {
        "hook": _clean(hook, 64),
        "title": _clean(title, 100),
        "description": _clean(desc, 300),
        "hashtags": tags[:6],
    }


def candidates(events: list[dict], duration: float, min_len: int = 15, max_len: int = 60,
               game: str | None = None, limit: int = 20) -> list[dict]:
    """Clip candidates for a whole video, best first."""
    events = [e for e in (events or ()) if isinstance(e, dict)]
    if duration <= 0 or not events:
        return []
    out = []
    for n, ev in enumerate(sorted(events, key=lambda e: -_num(e.get("score"), 0.0))):
        a, b = _window(ev, duration, min_len, max_len)
        if b - a < min(min_len, duration) - 1 or b <= a:
            continue
        kind = kind_of(ev)
        copy = _copy_for(kind, game, n)
        evidence = [str(x)[:80] for x in (ev.get("evidence") or []) if str(x).strip()][:4]
        out.append({
            "start": a, "end": b,
            "score": _score(ev, game, kind),
            "category": CATEGORY.get(kind, "other"),
            "hook": copy["hook"], "title": copy["title"], "description": copy["description"],
            "hashtags": copy["hashtags"], "highlight_words": [],
            "reason": "; ".join(evidence) or "a strong moment in the gameplay",
            "visual": True, "visual_kind": kind,
            "audio_hit": bool(ev.get("audio")),
            "captions": False,
            "_mid": round((float(ev.get("start", 0)) + float(ev.get("end", 0))) / 2, 2),
        })
    out.sort(key=lambda c: -c["score"])
    return out[:limit]


def overlap(a: dict, b: dict) -> float:
    lo = max(float(a["start"]), float(b["start"]))
    hi = min(float(a["end"]), float(b["end"]))
    return max(0.0, hi - lo)


def _clashes(c: dict, others) -> bool:
    span = max(0.5, float(c["end"]) - float(c["start"]))
    return any(overlap(c, o) > 0.35 * span for o in others or ())


def choose(found: list[dict], existing=(), limit: int = 10) -> list[dict]:
    """Best candidates first, without overlaps, then back in playing order."""
    picked = []
    for c in sorted(found or (), key=lambda x: -_num(x.get("score"), 0.0)):
        if _clashes(c, picked) or _clashes(c, existing):
            continue
        picked.append(c)
        if len(picked) >= limit:
            break
    picked.sort(key=lambda x: float(x["start"]))
    return picked


def for_block(found: list[dict], block_start: float, block_end: float, existing=(), limit: int = 10) -> list[dict]:
    """Candidates whose moment falls inside one block, still on the video's clock."""
    inside = [c for c in found or () if block_start <= _num(c.get("_mid"), -1.0) < block_end]
    return choose(inside, existing, limit)


def local(clip: dict, shift: float) -> dict:
    """A candidate moved onto the block's own clock (the job adds the shift back)."""
    out = dict(clip)
    out["start"] = round(float(clip["start"]) - shift, 2)
    out["end"] = round(float(clip["end"]) - shift, 2)
    out.pop("_mid", None)
    return out


def with_audio(events: list[dict], impacts: list[dict]) -> list[dict]:
    """Give picture events the evidence of a sharp sound near their peak."""
    out = []
    for ev in events or ():
        e = dict(ev)
        best, best_key = None, None
        for hit in impacts or ():
            d = abs(_num(hit.get("t"), -1e9) - _num(e.get("peak"), _num(e.get("start"), 0.0)))
            if d <= 2.0:
                key = (_num(hit.get("score"), 0.0), -d)
                if best_key is None or key > best_key:
                    best, best_key = hit, key
        if best:
            e["audio"] = {"t": best.get("t"), "kind": best.get("kind"), "score": best.get("score")}
            ev_text = list(e.get("evidence") or [])
            if best.get("evidence"):
                ev_text.append(str(best["evidence"][0]))
            e["evidence"] = list(dict.fromkeys(ev_text))
        out.append(e)
    return out


def add_audio_only(events: list[dict], impacts: list[dict], min_gap: float = 8.0) -> list[dict]:
    """Sharp sounds with no picture event around them are moments too (a hit off screen)."""
    out = list(events or ())
    for hit in impacts or ():
        t = float(hit.get("t", -1e9))
        if any(abs(float(e.get("peak", e.get("start", 0))) - t) <= min_gap for e in out):
            continue
        out.append({
            "kind": "impact", "start": max(0.0, t - 1.5), "end": t + 2.0, "peak": t,
            "strength": 0.6, "score": 58, "hud": False, "impact": True, "victory": False,
            "evidence": list(hit.get("evidence") or ["sharp sound"]), "source": "sound",
            "audio": {"t": t, "kind": hit.get("kind"), "score": hit.get("score")},
        })
    return out
