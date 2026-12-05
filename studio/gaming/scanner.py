"""Long-video windows for the gaming pass.

The existing `vision.sample` already streams frames and keeps only numbers, so memory does not grow with
the recording. This module splits those numbers into overlapping windows, runs the existing event
detector on each window, shifts the times back onto the video's clock, and merges the overlaps. It does
not decode the video a second time when the caller already has signals.
"""
from __future__ import annotations

from .. import audioevents, highlights, vision
from . import duplicates, resources

DEFAULT_WINDOW = 600.0       # 10 minutes
DEFAULT_OVERLAP = 15.0       # enough to see a burst that crosses a boundary


def _slice(sig: dict, a: int, b: int) -> dict:
    out = {"fps": sig["fps"], "frames": b - a}
    for key in ("motion", "edge", "colour", "bright", "red", "white", "cut"):
        out[key] = sig[key][a:b]
    out["cells"] = {k: v[a:b] for k, v in (sig.get("cells") or {}).items()}
    return out


def scan_signals(sig: dict, duration: float, *, window_sec: float = DEFAULT_WINDOW,
                 overlap_sec: float = DEFAULT_OVERLAP) -> dict:
    """Events for a sampled signal, window by window. No ffmpeg, no extra memory."""
    if not sig or int(sig.get("frames") or 0) < 3:
        return {"ok": False, "events": [], "windows": [], "note": "No frames to watch."}
    fps = float(sig["fps"])
    n = int(sig["frames"])
    win = max(10, int(float(window_sec) * fps))
    overlap = max(0, min(win // 2, int(float(overlap_sec) * fps)))
    step = max(1, win - overlap)
    events, windows = [], []
    for a in range(0, n, step):
        b = min(n, a + win)
        if b - a < 3:
            break
        sub = _slice(sig, a, b)
        local = vision.events_from_signals(sub, (b - a) / fps)
        shift = a / fps
        for ev in local:
            ev = dict(ev)
            for key in ("start", "end", "peak"):
                ev[key] = round(float(ev[key]) + shift, 2)
            ev["window"] = [round(shift, 2), round(b / fps, 2)]
            ev["source"] = ev.get("source") or "measured"
            events.append(ev)
        windows.append({"start": round(shift, 2), "end": round(b / fps, 2), "fps": round(fps, 3)})
        if b >= n:
            break
    events = duplicates.choose(events, limit=None)
    events.sort(key=lambda e: (e["start"], e["end"]))
    return {"ok": True, "events": events, "windows": windows, "fps": round(fps, 3), "frames": n,
            "duration": round(float(duration or n / fps), 2)}


def scan(path: str, duration: float, *, fps: float | None = None, window_sec: float = DEFAULT_WINDOW,
         overlap_sec: float = DEFAULT_OVERLAP, progress=None) -> dict:
    """Sample the picture once at the chosen analysis quality, then window the signals."""
    q = resources.quality_settings()
    use_fps = float(fps or q["fps"])
    sig = vision.sample(path, duration, fps=use_fps, width=q["width"], height=q["height"], progress=progress)
    if not sig:
        return {"ok": False, "events": [], "windows": [], "note": "The video could not be watched."}
    return scan_signals(sig, duration, window_sec=window_sec, overlap_sec=overlap_sec)


def attach_audio(events: list, audio, lo: int, hi: int, *, offset: float = 0.0) -> list:
    """Attach a nearby sharp sound to each picture event; add sound-only events when nothing is near."""
    if audio is None or len(audio) <= lo:
        return list(events or ())
    try:
        hits = audioevents.events(audio[lo:hi], offset=lo / 16000.0)
    except Exception:
        return list(events or ())
    out = [dict(e) for e in (events or ())]
    if not hits:
        return out
    for e in out:
        best, best_d = None, 2.0
        for hit in hits:
            d = abs(float(hit.get("t", -1e9)) - float(e.get("peak", e.get("start", 0))))
            if d <= best_d:
                best, best_d = hit, d
        if best:
            e["audio"] = {"t": best.get("t"), "kind": best.get("kind"), "score": best.get("score")}
            e["evidence"] = list(dict.fromkeys(list(e.get("evidence") or []) + [str((best.get("evidence") or ["sharp sound"])[0])]))[:6]
    extra = highlights.add_audio_only([], hits)
    for ev in extra[:8]:
        ev = dict(ev)
        ev["source"] = "audio"
        ev["window"] = [round(lo / 16000.0, 2), round(hi / 16000.0, 2)]
        out.append(ev)
    return duplicates.choose(out, limit=None)


def attach_speech(events: list, words) -> list:
    """Add a quiet evidence note when someone speaks during the event; never invents a story event."""
    if not words:
        return list(events or ())
    out = []
    for e in events or ():
        e = dict(e)
        said = [w for w in words if float(w.get("s", 0)) <= float(e.get("end", 0)) and float(w.get("e", 0)) >= float(e.get("start", 0))]
        if said:
            e["speech"] = " ".join(str(w.get("w", "")) for w in said[:20])[:200]
            e["evidence"] = list(dict.fromkeys(list(e.get("evidence") or []) + ["someone spoke"]))[:6]
        out.append(e)
    return out
