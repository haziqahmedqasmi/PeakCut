"""Gaming-intelligence orchestration.

The engine is additive. It reads the events the existing picture/sound pass already found, adds speech
and optional OCR evidence, selects a profile, runs the genre modules, and writes `gaming.json`. It does
not create clips, render, publish or change the existing job result.
"""
from __future__ import annotations

from pathlib import Path

from .. import config, games, signalintel, vision, visionai
from . import duplicates, encounters as enc_tools, genres, profiles, resources, scanner, schema, sequences as sequence_tools, sources, timeline
from .adapters import hud, ocr


def _event(raw: dict) -> dict | None:
    try:
        return schema.new_event(
            str(raw.get("kind") or "action"),
            float(raw.get("start", 0)),
            float(raw.get("end", 0)),
            peak=raw.get("peak"),
            score=raw.get("score", 50),
            confidence=float(raw.get("confidence", 0.6)),
            source=str(raw.get("source") or "measured"),
            method=str(raw.get("method") or "vision.signals"),
            evidence=raw.get("evidence") or [],
            label=str(raw.get("label") or raw.get("kind") or ""),
        )
    except (TypeError, ValueError):
        return None


def _base_events(visual: dict | None, words, audio, lo: int, hi: int, duration: float = 0.0) -> list:
    events = [e for e in (_event(raw) for raw in ((visual or {}).get("events") or [])) if e]
    # Measured clues from the picture numbers: a screen fading to black, a lasting red tint, a quiet
    # stretch of talking. They are evidence, never labels; the genre analyzers may use one only as a
    # supporting sign and always flag inference for review.
    clues = signalintel.clue_events(visual, words, duration if duration > 0 else (max(0.0, hi - lo) / 16000.0))
    if clues:
        events = events + clues
    if audio is not None:
        events = scanner.attach_audio(events, audio, lo, hi)
    events = scanner.attach_speech(events, words)
    return duplicates.choose(events, limit=None)


def _ocr_events(source: str, events: list, genre: str, log=print) -> list:
    """Look at a few event peaks with the optional OCR adapter; never a frame pump."""
    if not getattr(config, "GAMING_OCR", False) or not source or not Path(source).is_file():
        return []
    if not ocr.available() or resources.defer():
        return []
    times = sorted({round(float(e.get("peak", e.get("start", 0))), 2) for e in (events or [])})[:8]
    if not times:
        return []
    frames = vision.frame_jpegs(source, times, width=768, quality=4)
    blocks = []
    for t, jpeg in frames:
        try:
            with resources.slot("ocr", timeout=20):
                for b in ocr.read(jpeg):
                    b = dict(b)
                    b["t"] = t
                    blocks.append(b)
        except (TimeoutError, OSError):
            break
    if not blocks:
        return []
    extra = hud.attach(events, blocks, genre=genre)
    log(f"Gaming: OCR read {len(blocks)} block(s), {len(extra)} HUD label(s).")
    return extra


def analyze(job: dict, *, visual: dict | None = None, words=None, audio=None, lo: int = 0, hi: int = 0,
            game: str = "", log=print, progress=None, force: bool = False) -> dict:
    """Build/refresh the gaming timeline for this job. Never raises for analysis problems."""
    if not getattr(config, "GAMING", False):
        return {"ok": False, "enabled": False, "note": "Gaming intelligence is off (PEAKCUT_GAMING=0)."}
    job_dir = job.get("dir") or ""
    source = job.get("source_path") or ((job.get("source") or {}).get("path") if isinstance(job.get("source"), dict) else "")
    title = job.get("title") or ""
    opts = job.get("options") or {}
    game = game or str(job.get("game") or opts.get("game") or "")
    chosen_genre = str(opts.get("genre") or "")
    prof = profiles.select(game=game, genre=chosen_genre, title=title,
                           filename=Path(source).name if source else ((job.get("source") or {}).get("name") or ""))
    tl = timeline.load(job_dir, job_id=job.get("id", ""), user=job.get("user", ""),
                       duration=float(job.get("duration") or 0), source=source,
                       game=prof.get("game", ""), genre=prof.get("genre", ""), profile=prof.get("profile", ""))
    tl["game"], tl["genre"], tl["profile"] = prof.get("game", ""), prof.get("genre", ""), prof.get("profile", "")
    # A small storable read of the picture (how dark, still and edgy each 10 s was). It is written once
    # when the numbers are in hand and kept, so a later run — or a cache with no signals left — can
    # still tell a loading screen from a pause instead of guessing.
    if isinstance(visual, dict) and visual.get("signals"):
        dig = signalintel.digest(visual.get("signals") or {}, float(job.get("duration") or 0))
        if dig:
            tl["signal"] = dig
    digest = tl.get("signal") if isinstance(tl.get("signal"), dict) else None
    cached = bool(tl.get("events")) and not force and tl.get("profile") == prof.get("profile")
    need_group = force or (not cached) or int(tl.get("group_version") or 0) != enc_tools.GROUP_VERSION \
        or (getattr(config, "SEQUENCES", True) and not tl.get("sequences"))
    if not cached:
        events = _base_events(visual, words, audio, lo, hi,
                              duration=float(job.get("duration") or ((hi - lo) / 16000.0)))
        timeline.merge_events(tl, events)
        # If the per-frame clue pass produced no fade but the stored digest shows short dark buckets,
        # recover them conservatively. This keeps the golden death evidence when raw frame arrays are
        # gone, without naming a death or inventing an event.
        if digest and not any(e.get("kind") == "screen_fade" for e in (tl.get("events") or [])):
            recovered = signalintel.recover_screen_fades(digest)
            if recovered:
                timeline.merge_events(tl, recovered)
        ocr_events = _ocr_events(source, tl.get("events") or [], prof.get("genre", "generic"), log=log)
        if ocr_events:
            timeline.merge_events(tl, ocr_events)
        timeline.mark_window(tl, lo / 16000.0, (hi or lo) / 16000.0,
                             quality=resources.quality(), fps=resources.quality_settings()["fps"])
    if need_group:
        # Grouping is cheap and deterministic. It is rebuilt whenever the grouping logic changes, so an
        # older timeline (e.g. one whole-recording "encounter") is replaced on the next run instead of
        # being trusted. Child events carry a parent, so they are rebuilt too; base events are kept.
        tl["events"] = [e for e in (tl.get("events") or []) if not e.get("parent")]
        tl["attempts"] = []
        tl["encounters"] = []
        analyzer = genres.get(prof.get("genre", "generic"))
        try:
            new_events, attempts, encounters = analyzer.analyze(tl.get("events") or [], {
                "job": job, "profile": prof, "title": title, "game": prof.get("game", ""),
                "digest": digest, "words": words or [],
            })
        except Exception as e:  # noqa: BLE001 - one analyzer must not lose the timeline
            log(f"Gaming: {prof.get('genre', 'generic')} analyzer skipped ({str(e)[-120:]})")
            new_events, attempts, encounters = [], [], []
        timeline.merge_events(tl, new_events)
        for a in attempts or ():
            timeline.add_attempt(tl, a)
        for e in encounters or ():
            timeline.add_encounter(tl, e)
        # Additive sequence layer: story/journey/gauntlet outputs are built beside the existing boss
        # encounters. The encounter path above (including the golden reference) is never rewritten.
        if getattr(config, "SEQUENCES", True):
            try:
                tl["sequences"] = sequence_tools.build(
                    tl.get("events") or [],
                    float(job.get("duration") or 0),
                    digest=digest,
                    words=words or [],
                    encounters=tl.get("encounters") or [],
                    genre=prof.get("genre", ""),
                    game=prof.get("game", "") or str(job.get("game") or ""),
                )
            except Exception as e:  # noqa: BLE001 - sequences must never lose the timeline
                log(f"Gaming: sequence pass skipped ({str(e)[-120:]})")
                tl["sequences"] = []
        tl["group_version"] = enc_tools.GROUP_VERSION
        timeline.save(job_dir, tl)
    summary = schema.summary(tl)
    summary.update({"ok": True, "cached": cached, "source": tl.get("source") or {},
                    "source_info": sources.describe(job),
                    "profile_evidence": prof.get("evidence") or [], "ocr": ocr.status(),
                    "resources": resources.state(), "vision": visionai.status(),
                    "picture_read": bool(digest),
                    "encounter_records": tl.get("encounters") or [],
                    "sequence_records": tl.get("sequences") or []})
    return summary


def clip_from_event(event: dict, game: str = "", options: dict | None = None) -> dict:
    """A clip-like dictionary for the existing renderer. The caller must add it explicitly."""
    options = options or {}
    kind = str(event.get("kind") or "action")
    label = str(event.get("label") or kind).replace("_", " ").strip()
    title = label[:80].title()
    if game:
        title = f"{title} – {game}"[:100]
    tags = [t for t in games.tags_of(game)[:2] if t]
    for t in ("GamingShorts", "Gameplay"):
        if t.lower() not in {x.lower() for x in tags}:
            tags.append(t)
    return {
        "start": round(float(event.get("start", 0)), 2),
        "end": round(float(event.get("end", 0)), 2),
        "score": int(event.get("score", 50)),
        "title": title or "Gaming moment",
        "description": " ".join(str(x) for x in (event.get("evidence") or []))[:2000],
        "hashtags": tags[:6],
        "hook": label[:64],
        "collection": str(options.get("collection") or "gaming"),
    }


def collections(tl: dict, options: dict | None = None) -> dict:
    """Independent candidate collections from one timeline. No rendering and no publishing."""
    options = options or {}
    limit = int(options.get("max_clips") or 0)
    events = sorted(tl.get("events") or [], key=lambda e: float(e.get("start", 0)))

    def pick(*kinds):
        out = [e for e in events if not kinds or e.get("kind") in kinds]
        out = duplicates.choose(out, limit=limit or None)
        return out

    return {
        "all": pick(),
        "best": pick(),
        "boss": pick("boss_intro", "boss_phase", "boss_victory"),
        "victories": pick("victory", "boss_victory", "match_end", "finish", "knockout"),
        "fails": pick("death", "fail", "crash", "glitch"),
        "story": pick("mission", "mission_complete", "story", "cutscene", "discovery", "choice", "dialogue"),
        "match": pick("match_start", "kill", "knockdown", "squad_wipe", "revive", "zone_change", "match_end"),
        "action": pick("combat", "impact", "explosion", "kill", "overtake", "combo", "scare", "near_death"),
        "clutch": pick("near_death", "victory", "boss_victory", "perfect_round", "finisher"),
        "encounters": tl.get("encounters") or [],
        "attempts": tl.get("attempts") or [],
        "sequences": tl.get("sequences") or [],
        "stories": [s for s in (tl.get("sequences") or ()) if s.get("kind") in sequence_tools.STORY_KINDS],
        "bosses": [s for s in (tl.get("sequences") or ()) if s.get("kind") in sequence_tools.BOSS_KINDS],
        "gauntlets": [s for s in (tl.get("sequences") or ()) if s.get("kind") == "gauntlet"],
        "combat_sequences": [s for s in (tl.get("sequences") or ()) if s.get("kind") in sequence_tools.COMBAT_KINDS],
    }


def correct(job: dict, item_id: str, field: str, value, *, by: str = "user") -> dict:
    tl = timeline.load(job.get("dir") or "", job_id=job.get("id", ""), user=job.get("user", ""),
                       source=job.get("source_path"))
    item = timeline.correct(tl, item_id, field, value, by=by)
    timeline.save(job.get("dir") or "", tl)
    return item


def status(job: dict) -> dict:
    tl = timeline.load(job.get("dir") or "", job_id=job.get("id", ""), user=job.get("user", ""),
                       source=job.get("source_path"))
    outputs = [{"id": c.get("id"), "encounter": c.get("encounter") or "", "status": c.get("status") or "",
                "file": c.get("file") or "", "cover": c.get("cover") or "", "title": c.get("title") or "",
                "start": c.get("start"), "end": c.get("end"),
                "confidence": c.get("confidence"), "needs_review": bool(c.get("needs_review"))}
               for c in (job.get("clips") or []) if c.get("long")]
    return {"timeline": tl, "summary": schema.summary(tl), "collections": collections(tl, job.get("options") or {}),
            "resources": resources.state(), "ocr": ocr.status(), "vision": visionai.status(),
            "outputs": outputs}
