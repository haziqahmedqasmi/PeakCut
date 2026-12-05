"""One video's gameplay analysis, ready for the job pipeline.

This is the glue between the three signal modules and the rest of PeakCut:

  studio/vision.py       watches the picture (action, flashes, HUD changes, results screens)
  studio/audioevents.py  hears the sharp impacts (shots, explosions, crashes)
  studio/gameid.py       names the game, from the title and, when allowed, the frames
  studio/highlights.py   turns the events into clip candidates with honest copy

It is deliberately tolerant: any part can fail without stopping the video. The
analysis is cached beside the job, so re-running "pick the moments again" does not
watch the same recording twice.
"""

from __future__ import annotations

import time

from . import ai, audioevents, gameid, highlights, vision, visionai

MAX_AUDIO_ONLY = 8


def _range_ok(event: dict, start: float | None, end: float | None) -> bool:
    a = float(event.get("start", 0))
    b = float(event.get("end", a))
    if start is not None and b <= start:
        return False
    if end is not None and a >= end:
        return False
    return True


def _clamp(event: dict, start: float | None, end: float | None, duration: float) -> dict:
    e = dict(event)
    a, b = float(e.get("start", 0)), float(e.get("end", 0))
    lo = 0.0 if start is None else max(0.0, float(start))
    hi = duration if end is None else min(duration, float(end))
    e["start"], e["end"] = round(max(lo, a), 2), round(min(hi, b), 2)
    if e["end"] <= e["start"]:
        e["end"] = min(hi, e["start"] + 0.5)
    e["peak"] = round(max(e["start"], min(hi, float(e.get("peak", e["start"])))), 2)
    return e


def analyze(job: dict, source, duration: float, audio, lo: int, hi: int, log=print, progress=None,
            creator_game: str = "", chosen_game: str = "") -> dict:
    """Watch a video and return everything the pipeline needs. Never raises for a bad video."""
    opts = job.get("options") or {}
    cached = vision.load_cache(job.get("dir") or "", source) if source else None
    tokens = 0
    if cached and cached.get("ok") and cached.get("events") is not None:
        result = dict(cached)
        result["cached"] = True
    else:
        if not source:
            return {"ok": False, "events": [], "note": "There is no video file to watch."}
        result = vision.analyze(source, duration, progress=progress)
        result["cached"] = False
    # The optional vision pass is remembered: turning it on later must not reuse a cache that never had it.
    if result.get("ok") and opts.get("visual_ai", True) and not result.get("ai_tried"):
        try:
            seen = visionai.classify(source, result["events"], title=job.get("title") or "",
                                     known_game=job.get("game") or "", log=log)
        except Exception as e:  # noqa: BLE001 - a failed second look leaves the first pass alone
            seen = None
            log(f"Gameplay: the vision pass was skipped ({str(e)[-100:]})")
        if seen:
            tokens = int(seen.get("tokens") or 0)
            result["events"] = seen.get("events") or result["events"]
            result["game"] = seen.get("game") or result.get("game")
            result["ai_tried"] = True
            vision.save_cache(job.get("dir") or "", result)
    elif not result.get("cached"):
        vision.save_cache(job.get("dir") or "", result)

    # sharp sounds: always cheap, and useful even when the picture was not readable
    impacts = []
    try:
        if audio is not None and len(audio) > lo:
            impacts = audioevents.events(audio[lo:hi], offset=lo / 16000.0)
    except Exception as e:  # noqa: BLE001
        log(f"Gameplay: the sounds could not be read ({str(e)[-100:]})")
    events = result.get("events") or []
    if impacts:
        events = highlights.with_audio(events, impacts)
        extra = [e for e in highlights.add_audio_only([], impacts) if e.get("audio")]
        extra.sort(key=lambda e: -float((e.get("audio") or {}).get("score", 0)))
        events = events + extra[:MAX_AUDIO_ONLY]

    start, end = opts.get("range_start"), opts.get("range_end")
    events = [_clamp(e, start, end, duration) for e in events if _range_ok(e, start, end)]
    events.sort(key=lambda e: float(e.get("start", 0)))

    # which game this is, from every sign we have
    seen_raw = result.get("game") if isinstance(result.get("game"), dict) else None
    seen = None
    if seen_raw:
        inner = seen_raw.get("game")
        if isinstance(inner, dict):
            seen = {"game": inner.get("name"), "confidence": inner.get("confidence"),
                    "evidence": inner.get("evidence")}
    game = gameid.identify(title=job.get("title") or "",
                           filename=(job.get("source") or {}).get("name") or "",
                           creator_game=creator_game,
                           chosen_game=chosen_game,
                           seen=seen)
    summary = {
        "moments": len(events),
        "victories": sum(1 for e in events if e.get("victory")),
        "flashes": sum(1 for e in events if e.get("impact")),
        "hud_changes": sum(1 for e in events if e.get("hud")),
        "audio_hits": len(impacts),
        "labelled": sum(1 for e in events if e.get("label_confidence")),
    }
    return {
        "ok": bool(result.get("ok")),
        "events": events,
        "game": game,
        "summary": summary,
        "seconds": round(time.time(), 1),
        "tokens": tokens,
        "cached": bool(result.get("cached")),
        "note": result.get("note", ""),
        # the raw measured signals, for the gaming engine's evidence-stamped picture read. None when the
        # analysis came from the cache (its numbers are not kept, only its events).
        "signals": result.get("signals") if result.get("ok") else None,
    }


def clips(job: dict, analysis: dict, duration: float, game: str | None = None, words=None) -> list[dict]:
    """The video's visual clip candidates, with boundaries and copy, best first.

    `words` (the transcript, when there is one) lets the picker notice that a burst of picture is
    somebody talking rather than fighting; it never invents a speech event.
    """
    opts = job.get("options") or {}
    return highlights.candidates(
        analysis.get("events") or [], duration,
        int(opts.get("min_len", 15)), int(opts.get("max_len", 60)),
        game=game or (analysis.get("game") or {}).get("name"),
        words=words,
    )
