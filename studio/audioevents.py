"""Sounds that mark a moment: a gunshot, an explosion, a crash, a hard hit.

PeakCut already measures how loud each second is, but loudness alone cannot tell a
gunshot from someone shouting. A shot or an impact is short and sharp: it rises
far above the sound around it in a few milliseconds, and it carries a lot of
high-frequency energy. Speech and music do not.

This module works on the 16 kHz mono samples the job already has, so it costs no
extra decoding and no model. It answers one question: where are the sharp impacts?
The answer is evidence for the highlight picker, never a reason to make a clip on
its own.

It also says when a sharp sound is *not* a hit: a footstep, a menu whoosh or the
wind is quiet and dull compared with a weapon impact, and is flagged `movement`
so the picker can treat it as motion evidence instead of combat evidence.
"""

from __future__ import annotations

import numpy as np

RATE = 16000
HOP = 0.25                 # seconds of sound looked at together
MIN_GAP = 0.5              # impacts closer than this are one event
THRESHOLD = 0.22           # how sharp a sound must be, after its own local baseline is removed
PEAK_FLOOR = 0.02          # quieter than this (of full scale) is not an impact

# How sharp a sound has to be *in absolute terms* before it counts as evidence of a hit.
#
# A prominence score alone cannot tell a weapon impact from a footstep: a footstep in a quiet
# stretch stands out from its own neighbourhood just as much as a sword clash does. Measured on the
# real 80-minute Phantom Blade Zero recording (loud = peak slice RMS, high = mean fast-change ratio
# over the hit): a map/menu whoosh 0.006, a footstep in snow 0.010-0.025, a cutscene whoosh 0.023,
# real weapon hits 0.035-0.057. So `loud * high` below CRISP_FLOOR is movement/ambience, not a hit.
# `highlights.CRISP_FLOOR` (0.045) is a second, higher bar: how crisp a sound must be before it may
# stand in for picture context the picker does not have.
CRISP_FLOOR = 0.028
BOOM_LOW = 0.62            # slow-energy share above which a hit is a boom rather than a crack


def _windows(pcm: np.ndarray, rate: int, hop: float) -> np.ndarray:
    x = np.asarray(pcm, dtype=np.float32).reshape(-1)
    n = max(1, int(rate * hop))
    if x.size < n:
        return np.zeros((0, n), dtype=np.float32)
    count = x.size // n
    return x[:count * n].reshape(count, n)


def features(pcm: np.ndarray, rate: int = RATE, hop: float = HOP) -> dict:
    """Per-slice measurements: (rms, crest, high, low) as float arrays.

    rms    - how loud the slice is, 0 to 1 of full scale
    crest  - peak divided by rms: high for a hit, low for a held note
    high   - how much the signal changes from sample to sample, divided by rms:
             high for a crack or a shot, low for a voice or a bass line
    low    - how much of the sound is slow movement (a boom), 0 to 1
    """
    w = _windows(pcm, rate, hop)
    if not len(w):
        empty = np.zeros(0, dtype=np.float32)
        return {"rms": empty, "crest": empty, "high": empty, "low": empty}
    x = w / 32768.0
    peak = np.abs(x).max(axis=1)
    rms = np.sqrt((x * x).mean(axis=1) + 1e-12)
    crest = peak / (rms + 1e-9)
    high = np.abs(np.diff(x, axis=1)).mean(axis=1) / (rms + 1e-9)
    # a 4-sample average keeps the slow part of the sound: a boom keeps it, a crack does not
    slow = x[:, :-3] + x[:, 1:-2] + x[:, 2:-1] + x[:, 3:]
    low = np.sqrt((slow * slow).mean(axis=1) / 16.0) / (rms + 1e-9)
    return {"rms": rms, "crest": crest, "high": high, "low": np.clip(low, 0.0, 1.0)}


def _prominence(v: np.ndarray, width: int = 9) -> np.ndarray:
    """Each value minus the median around it: a hit that stands out from its own moment."""
    if len(v) < 3:
        return v.copy()
    pad = width // 2
    padded = np.pad(v, pad, mode="edge")
    win = np.lib.stride_tricks.sliding_window_view(padded, width)
    return v - np.median(win, axis=1)


def _strength_from(f: dict) -> np.ndarray:
    if not len(f["rms"]):
        return np.zeros(0, dtype=np.float32)
    loud = np.clip(f["rms"] / PEAK_FLOOR, 0.0, 1.0)          # ignore near-silence
    sharp = np.clip((f["crest"] - 1.8) / 6.0, 0.0, 1.0)     # a hit peaks well above its average
    bright = np.clip(f["high"] / 0.8, 0.0, 1.0)             # ...and changes fast
    raw = loud * sharp * bright
    return np.clip(_prominence(raw), 0.0, 1.0)


def strength(pcm: np.ndarray, rate: int = RATE, hop: float = HOP) -> np.ndarray:
    """How much each slice sounds like a sharp impact, 0 to about 1."""
    return _strength_from(features(pcm, rate, hop))


def events(pcm: np.ndarray, offset: float = 0.0, rate: int = RATE, hop: float = HOP,
           threshold: float = THRESHOLD) -> list[dict]:
    """Impact events: [{'t', 'start', 'end', 'kind', 'score', 'evidence'}].

    `offset` is where this sound sits on the video's clock."""
    f = features(pcm, rate, hop)
    v = _strength_from(f)
    if not len(v):
        return []
    hits = np.where(v >= threshold)[0]
    if not len(hits):
        return []
    runs: list[list[int]] = []
    for i in hits:
        if runs and (i - runs[-1][-1]) * hop <= MIN_GAP:
            runs[-1].append(int(i))
        else:
            runs.append([int(i)])
    out = []
    for run in runs:
        a, b = run[0], run[-1]
        peak = int(max(run, key=lambda i: v[i]))
        loud = float(np.max(f["rms"][a:b + 1]))
        high = float(np.mean(f["high"][a:b + 1]))
        low = float(np.mean(f["low"][a:b + 1]))
        # Movement/ambience is quiet *and* dull: footsteps, running, menu whooshes, wind. It is kept
        # as evidence of motion (and may still be attached to a picture event inside a real fight) but
        # it never promotes a moment on its own and never earns the word "boom".
        movement = (loud * high) < CRISP_FLOOR
        boom = (not movement) and low > BOOM_LOW and loud > PEAK_FLOOR
        out.append({
            "t": round(offset + peak * hop, 2),
            "start": round(offset + a * hop, 2),
            "end": round(offset + (b + 1) * hop, 2),
            "kind": "explosion" if boom else "impact",
            "score": round(float(v[peak]), 3),
            "loud": round(loud, 4),
            "crisp": round(loud * high, 4),
            "movement": bool(movement),
            "evidence": ["quiet movement sound" if movement else "deep boom" if boom else "sharp, loud sound"],
        })
    return out


def near(seconds: float, events_: list[dict], within: float = 2.0) -> dict | None:
    """The strongest impact within a few seconds of a moment, if there is one."""
    best, best_d = None, within
    for e in events_ or ():
        d = abs(float(e.get("t", -1e9)) - seconds)
        if d <= best_d:
            best, best_d = e, d
    return best
