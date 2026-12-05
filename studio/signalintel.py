"""Honest, measurable clues the picture pass already leaves in its numbers.

`vision.sample` keeps only numbers per sampled frame: motion, edge, colour, brightness, red, white and
scene-cut. That is not understanding, but it is real evidence. This module turns straightforward
patterns in those numbers into low-confidence event *clues* that any later pass may use as supporting
evidence:

  screen_fade  - the screen went dark for a moment (a load screen, a death fade, a game-over screen).
                 Never called a death by itself.
  near_death   - the screen carried a lasting red excess (a damage or low-health tint).
  dialogue     - a stretch that is mostly speech with little motion (a story or quiet-talking window).

Every clue keeps the exact evidence string, a source and a method, and the analyzers that use a clue
say when it was only inferred. No clue claims a boss, a kill or a phase.
"""

from __future__ import annotations

import math

import numpy as np

DARK = 14.0                    # mean luma low enough to be a real dark screen (0-255 scale)
RED_TINT = 42.0                # mean red excess high enough to be a strong red screen (0-255 scale)
MOTION_ACTIVE = 14.0           # mean per-frame difference above which a stretch counts as active


def _runs(hot) -> list:
    """Index runs where the boolean array is true."""
    out = []
    i, n = 0, len(hot)
    while i < n:
        if not hot[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and hot[j + 1]:
            j += 1
        out.append((i, j))
        i = j + 1
    return out


def screen_fades(sig, *, dark: float = DARK, min_sec: float = 0.8, gap_sec: float = 0.6,
                 margin_sec: float = 0.4, intro_sec: float = 4.0, cap_sec: float = 60.0) -> list:
    """Places the picture went dark: a death fade, a load screen, a game-over. Evidence, not a label.

    Runs of dark frames, merged when a gap of `gap_sec` or less separates them. Runs at the very start
    of the video (the opening loading screen) and very long dark stretches (dead air) are left out.
    """
    fps = float(sig.get("fps") or 2.0) or 1.0
    bright = np.asarray(sig.get("bright"), dtype=np.float32)
    if bright.size < 3:
        return []
    hot = bright < dark
    runs = _runs(hot)
    merged = []
    for a, b in runs:
        if merged and (a - merged[-1][1]) / fps <= gap_sec:
            merged[-1] = (merged[-1][0], b)
        else:
            merged.append((a, b))
    out = []
    for a, b in merged:
        start = max(0.0, a / fps - margin_sec)
        end = (b + 1) / fps + margin_sec
        dur = end - start
        if dur < min_sec or dur > cap_sec:
            continue
        if start < intro_sec:                     # the opening loading screen is not a gameplay cue
            continue
        frac = float(bright[a:b + 1].size and (bright[a:b + 1] < dark).mean())
        confidence = round(0.45 + 0.3 * frac, 3)
        out.append({
            "kind": "screen_fade", "start": round(start, 2), "end": round(end, 2),
            "peak": round((start + end) / 2, 2), "score": 58, "confidence": confidence,
            "evidence": [f"screen went dark for {dur:.1f}s"], "source": "measured",
            "method": "signal.screen_fade",
        })
    return out


def recover_screen_fades(dig, *, min_dark: float = 0.25, max_dark: float = 0.60,
                         max_bright: float = 45.0) -> list:
    """Approximate fades from the stored 10 s picture digest.

    `visual.json` keeps only the events, not the raw frame arrays. When a timeline was built without
    the per-frame fade clue (the golden job's three death fades are the known case), the digest still
    records the portion of each bucket that was dark. This recovers a low-confidence, deliberately
    conservative fade so later attempt grouping can use it; it never claims a death and it skips the
    long load-screen/results buckets (dark >= max_dark).
    """
    if not isinstance(dig, dict):
        return []
    bucket = float(dig.get("bucket") or BUCKET)
    rows = [r for r in (dig.get("rows") or []) if isinstance(r, dict)]
    out = []
    for r in rows:
        dark = float(r.get("dark") or 0)
        bright = float(r.get("bright") or 999)
        if dark < min_dark or dark >= max_dark or bright > max_bright:
            continue
        t = float(r.get("t") or 0)
        dur = max(0.8, min(bucket, dark * bucket))
        start = round(t + (bucket - dur) / 2.0, 2)
        end = round(start + dur, 2)
        out.append({"kind": "screen_fade", "start": start, "end": end,
                    "peak": round((start + end) / 2, 2), "score": 58,
                    "confidence": 0.35,
                    "evidence": [f"stored picture read: {dark:.0%} of a bucket dark"],
                    "source": "measured", "method": "signal.digest_fade"})
    # Merge adjacent recovered buckets (a fade that straddles a bucket boundary).
    out.sort(key=lambda e: e["start"])
    merged = []
    for e in out:
        if merged and e["start"] - merged[-1]["end"] <= 1.0:
            merged[-1]["end"] = max(merged[-1]["end"], e["end"])
            merged[-1]["peak"] = round((merged[-1]["start"] + merged[-1]["end"]) / 2, 2)
        else:
            merged.append(e)
    return merged


def red_tints(sig, *, red_min: float = RED_TINT, min_sec: float = 1.2, cap_sec: float = 40.0) -> list:
    """A lasting red screen: a damage flash held on screen, a low-health tint. Never called damage itself."""
    fps = float(sig.get("fps") or 2.0) or 1.0
    red = np.asarray(sig.get("red"), dtype=np.float32)
    if red.size < 3:
        return []
    out = []
    for a, b in _runs(red >= red_min):
        start, end = a / fps, (b + 1) / fps
        dur = end - start
        if dur < min_sec or dur > cap_sec:
            continue
        confidence = round(min(0.6, 0.4 + 0.04 * (dur / min_sec)), 3)
        out.append({
            "kind": "near_death", "start": round(start, 2), "end": round(end, 2),
            "peak": round((start + end) / 2, 2), "score": 55, "confidence": confidence,
            "evidence": [f"screen stayed red for {dur:.1f}s (a damage or low-health tint)"],
            "source": "measured", "method": "signal.red_tint",
        })
    return out


def dialogue_windows(words, duration, sig=None, *, bucket: float = 10.0, min_group: int = 2,
                     speech_frac: float = 0.55) -> list:
    """Quiet stretches that are mostly talking: a story, a cutscene, pre-fight dialogue.

    A window is speech-dense (people talking most of the bucket) and, on the recorded motion signal,
    not constantly active. Low-motion alone is never a moment; speech density is required.
    """
    dur = max(0.0, float(duration or 0))
    if dur <= 0 or not words:
        return []
    n = max(1, int(math.ceil(dur / bucket)))
    speech = [0.0] * n
    for w in words or ():
        s, e = float(w.get("s", 0)), float(w.get("e", 0))
        if e <= s or e <= 0 or s < 0:
            continue
        i = int(s // bucket)
        while i < n and i * bucket < e:
            a = max(i * bucket, s)
            b = min((i + 1) * bucket, e)
            if b > a:
                speech[i] += b - a
            i += 1
    motion = np.asarray(sig.get("motion"), dtype=np.float32) if isinstance(sig, dict) else None
    fps = float((sig or {}).get("fps") or 2.0) or 1.0
    groups = []
    for i in range(n):
        if i * bucket >= dur:
            break
        seg_len = min(bucket, dur - i * bucket)
        frac = speech[i] / seg_len if seg_len > 0 else 0.0
        active = False
        if motion is not None and motion.size:
            a, b = int(i * bucket * fps), int(min((i + 1) * bucket * fps, motion.size))
            if b > a:
                active = float(np.median(motion[a:b])) >= MOTION_ACTIVE
        if frac >= speech_frac and not active:
            groups.append(i)
    merged = []
    for i in groups:
        if merged and i - merged[-1][1] <= 1:
            merged[-1][1] = i
        else:
            merged.append([i, i])
    out = []
    for ga, gb in merged:
        if gb - ga + 1 < min_group:
            continue
        start, end = ga * bucket, min(dur, (gb + 1) * bucket)
        out.append({
            "kind": "dialogue", "start": round(start, 2), "end": round(end, 2),
            "peak": round((start + end) / 2, 2), "score": 60, "confidence": 0.5,
            "evidence": [f"mostly talking for {end - start:.0f}s"], "source": "measured",
            "method": "signal.dialogue",
        })
    return out


def clue_events(visual, words, duration, *, limit: int = 40) -> list:
    """All measured clues for a job's picture, best first, capped."""
    sig = (visual or {}).get("signals") if isinstance(visual, dict) else None
    if not isinstance(sig, dict) or "bright" not in sig:
        return []
    out = screen_fades(sig) + red_tints(sig) + dialogue_windows(words, duration, sig)
    out.sort(key=lambda e: e["start"])
    return out[:limit]


# ------------------------------------------------------------------ a storable read of the picture
# `visual.json` keeps only events (the raw numbers are too big to write beside every job), so a later
# run — or the encounter grouper, which may run when the numbers are gone — would otherwise have
# nothing to tell a loading screen from a pause. The digest is a few hundred small rows: cheap to
# make once, cheap to keep, and honest about what it is (medians, not understanding).
DIGEST_VERSION = 1
BUCKET = 10.0
STATIC_MOTION = 3.0          # median picture change at or below this is a still screen
DARK_BUCKET = 0.5            # part of a bucket dark enough to count as darkness


def digest(signals, duration: float = 0.0, bucket: float = BUCKET) -> dict | None:
    """One row per `bucket` seconds: how dark, how still and how edgy the picture was.

    Returns None when there is no signal to read. Nothing here labels an event; it is only the
    numbers a later pass needs to notice a load screen or a static menu.
    """
    if not isinstance(signals, dict) or "bright" not in signals:
        return None
    try:
        fps = float(signals.get("fps") or 2.0) or 1.0
        bright = np.asarray(signals.get("bright"), dtype=np.float32)
        motion = np.asarray(signals.get("motion"), dtype=np.float32) if signals.get("motion") is not None else None
        edge = np.asarray(signals.get("edge"), dtype=np.float32) if signals.get("edge") is not None else None
        cut = np.asarray(signals.get("cut"), dtype=np.float32) if signals.get("cut") is not None else None
    except (TypeError, ValueError):
        return None
    n = int(bright.size)
    if n < 3:
        return None
    dur = float(duration or signals.get("duration") or (n / fps))
    rows = []
    t = 0.0
    while t < dur and int(t * fps) < n:
        a, b = int(t * fps), int(min(n, (t + bucket) * fps))
        if b <= a:
            break
        seg = bright[a:b]
        row = {"t": round(t, 1),
               "bright": round(float(np.median(seg)), 1),
               "dark": round(float((seg < DARK).mean()), 3),
               "motion": round(float(np.median(motion[a:b])), 2) if motion is not None and motion.size >= b else 0.0,
               "edge": round(float(np.median(edge[a:b])), 2) if edge is not None and edge.size >= b else 0.0,
               "cut": round(float(np.max(cut[a:b])), 3) if cut is not None and cut.size >= b else 0.0}
        rows.append(row)
        t += bucket
    if not rows:
        return None
    return {"v": DIGEST_VERSION, "bucket": round(float(bucket), 1), "fps": round(fps, 3),
            "duration": round(dur, 2), "rows": rows}


def dark_runs(dig, min_sec: float = 6.0) -> list:
    """(start, end) of stretches the picture stayed dark: a load screen, a scene break.

    A loading screen is what separates two areas, so it is the one structural break an encounter
    grouper may trust. Short dark beats (a cutscene fade, a blink) are not breaks.
    """
    if not isinstance(dig, dict):
        return []
    bucket = float(dig.get("bucket") or BUCKET)
    out, run = [], None
    for row in dig.get("rows") or []:
        dark = float(row.get("dark") or 0) >= DARK_BUCKET
        t = float(row.get("t") or 0)
        if dark:
            run = [t, t + bucket] if run is None else [run[0], t + bucket]
        elif run is not None:
            out.append(tuple(run))
            run = None
    if run is not None:
        out.append(tuple(run))
    return [(a, b) for a, b in out if b - a >= float(min_sec)]


def still_at(dig, start: float, end: float) -> bool:
    """True when every bucket the span touches is a still screen (a map, a menu, a card)."""
    if not isinstance(dig, dict):
        return False
    rows = [r for r in (dig.get("rows") or [])
            if float(r.get("t", -1e9)) < end and float(r.get("t", 0)) + float(dig.get("bucket") or BUCKET) > start]
    if not rows:
        return False
    return all(float(r.get("motion") or 0) <= STATIC_MOTION for r in rows)


def still_fraction(dig, start: float, end: float) -> float:
    """Part of a span where the picture barely moved, 0-1. 0 when there is nothing to read."""
    if not isinstance(dig, dict):
        return 0.0
    rows = [r for r in (dig.get("rows") or [])
            if float(r.get("t", -1e9)) < end and float(r.get("t", 0)) + float(dig.get("bucket") or BUCKET) > start]
    if not rows:
        return 0.0
    return sum(1 for r in rows if float(r.get("motion") or 0) <= STATIC_MOTION) / float(len(rows))


def quiet_runs(dig, max_motion: float = STATIC_MOTION) -> list:
    """(start, end) of stretches where the picture barely moved: cutscenes, menus, loading cards."""
    if not isinstance(dig, dict):
        return []
    bucket = float(dig.get("bucket") or BUCKET)
    out, run = [], None
    for row in dig.get("rows") or []:
        still = float(row.get("motion") or 0) <= max_motion
        t = float(row.get("t") or 0)
        if still:
            run = [t, t + bucket] if run is None else [run[0], t + bucket]
        elif run is not None:
            out.append(tuple(run))
            run = None
    if run is not None:
        out.append(tuple(run))
    return out