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

KINDS = {"boss", "boss_intro", "boss_phase", "boss_victory", "victory", "clutch", "parry", "kill",
         "combat", "impact", "explosion", "chase", "stunt", "discovery", "dialogue", "near_death",
         "death", "fail", "glitch", "action", "unknown"}

CATEGORY = {"victory": "clutch", "boss_victory": "clutch", "clutch": "clutch", "parry": "clutch",
            "kill": "clutch", "boss": "clutch", "boss_intro": "clutch", "boss_phase": "clutch",
            "near_death": "clutch", "death": "fail",
            "impact": "shock", "explosion": "shock", "fail": "fail", "glitch": "funny", "combat": "other",
            "chase": "other", "stunt": "other", "discovery": "story", "dialogue": "story",
            "action": "other", "unknown": "other"}

# two variants each, so two clips of the same kind do not read the same
COPY = {
    "boss": [("That Boss Fight Was Insane", "A boss fight, start to finish."),
             ("This Boss Did Not Stand a Chance", "A boss fight that turned around.")],
    "victory": [("The Perfect Finish", "The moment the run was won."),
                ("That Was a Clean Win", "A win worth watching again.")],
    "clutch": [("Clutch of the Game", "A moment that could have gone either way."),
               ("That Was Too Close", "A clutch moment, caught live.")],
    "parry": [("Perfect Deflection", "A parry at exactly the right moment."),
              ("Read That Attack", "A perfect defensive play.")],
    "kill": [("Insane Elimination", "A fast elimination."),
             ("That Was One Shot", "An elimination worth a replay.")],
    "impact": [("The Impact Was Insane", "A hit that changed the moment."),
               ("You Heard That One", "A big impact, caught on the recording.")],
    "explosion": [("That Explosion Was Insane", "A big explosion in the middle of the action."),
                  ("Everything Went Up", "An explosion worth a replay.")],
    "chase": [("The Craziest Police Chase", "A chase that kept going."),
              ("They Almost Got Away", "A chase worth watching to the end.")],
    "stunt": [("That Stunt Actually Worked", "A stunt that paid off."),
              ("Absolutely Sent It", "A risky move, caught live.")],
    "discovery": [("Nobody Expected This", "A discovery in the middle of the game."),
                  ("Found Something Good", "A moment worth pausing for.")],
    "dialogue": [("This Conversation Was Wild", "A conversation from the recording."),
                 ("The Line That Landed", "A bit of dialogue worth hearing in full.")],
    "near_death": [("That Was Almost Over", "A near-death moment, caught live."),
                   ("One Hit From Disaster", "A recovery from the edge.")],
    "death": [("That Did Not Go Well", "An attempt that ended badly."),
              ("Back to the Start", "A death and retry.")],
    "boss_intro": [("The Boss Arrives", "The moment a boss appears."),
                   ("Meet the Boss", "A boss introduction.")],
    "boss_phase": [("The Fight Changes", "A boss phase transition."),
                   ("Second Phase", "The fight escalates.")],
    "boss_victory": [("Boss Defeated", "The boss goes down."),
                     ("That Boss Is Done", "A boss victory.")],
    "fail": [("That Really Did Not Work", "A plan that did not survive contact."),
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


ACTIVITY_KINDS = {"combat", "impact", "explosion", "kill", "boss", "boss_intro", "boss_phase",
                  "boss_victory", "finisher"}
CONTEXT_GAP = 8.0            # seconds: how close a weak moment must be to a sound-backed fight to be kept
SUSTAINED_VISUAL = 3         # activity events in a picture-only cluster that make a quiet fight
MIN_CLIP_SECONDS = 5.0       # floor for a short, event-centred clip (never pad a lone blip to min_len)
CRISP_FLOOR = 0.045          # audio this crisp (loud x fast-change) may stand in for missing picture context
VICTORY_NEARBY = 60.0        # seconds of other activity that means a victory needs fight context
VICTORY_CONTEXT = 30.0       # seconds of activity in front of a victory that counts as its fight
STATIC_MOTION = 3.0          # mean picture change below this is a still screen (map, menu), not action
SPEECH_SHARE = 0.6           # part of a clip covered by words that makes it a talking beat


def strong_audio(event) -> bool:
    """True when a sound attached to an event is real combat evidence.

    A footstep, a menu whoosh or the wind is a sharp sound too, but it is quiet and dull next to a
    weapon hit. `audioevents` marks those `movement`; they stay on the event as motion evidence and
    never make a moment a highlight on their own. Events whose audio was never measured (the tests,
    and audio a later pass attached by hand) count as strong, so nothing silently loses its sound.
    """
    a = (event or {}).get("audio")
    if not a:
        return False
    return not bool(a.get("movement"))


def _speech_share(event, words) -> float:
    """Part of the event covered by spoken words, 0-1. No words means 0 (never a guess)."""
    if not words:
        return 0.0
    s, e = _num(event.get("start"), 0), _num(event.get("end"), 0)
    span = e - s
    if span <= 0:
        return 0.0
    said = 0.0
    for w in words:
        ws, we = _num(w.get("s"), -1), _num(w.get("e"), -1)
        if we <= ws:
            continue
        said += max(0.0, min(e, we) - max(s, ws))
    return min(1.0, said / span)


def _clusters(events) -> list:
    """Contiguous activity stretches (gap <= 8 s): the context a moment actually sits in."""
    act = sorted((e for e in (events or ()) if str(e.get("kind") or "").lower() in ACTIVITY_KINDS),
                 key=lambda e: _num(e.get("start"), 0))
    out = []
    for e in act:
        s, d = _num(e.get("start"), 0), _num(e.get("end"), 0)
        scene = "scene cut" in {str(x).strip().lower() for x in (e.get("evidence") or [])}
        if out and s - out[-1]["end"] <= 8.0:
            c = out[-1]
            c["end"] = max(c["end"], d)
            c["count"] += 1
            c["audio"] = c["audio"] or strong_audio(e)
            c["hud"] = c["hud"] or bool(e.get("hud"))
            c["impact"] = c["impact"] or bool(e.get("impact"))
            c["scene"] = c["scene"] + (1 if scene else 0)
            c["mids"].append((s + d) / 2.0)
            c["events"].append(e)
        else:
            out.append({"start": s, "end": max(d, s), "count": 1,
                        "audio": strong_audio(e), "hud": bool(e.get("hud")),
                        "impact": bool(e.get("impact")), "scene": 1 if scene else 0,
                        "mids": [(s + d) / 2.0], "events": [e]})
    return out


def _distinct_count(cluster) -> int:
    """Events in a cluster whose midpoints are ≥1.5 s apart: two overlapping twins are one moment."""
    d, last = 0, None
    for m in sorted(cluster.get("mids") or []):
        if last is None or m - last >= 1.5:
            d += 1
            last = m
    return d


def _sound_gap(clusters, event, own=None) -> float:
    """Seconds between an event's span and the nearest *other* sound-backed fight cluster.

    This is the distinction the real 10-minute test needed: a sound-backed fight is the context; a
    walk or a sword swing 22 s away from any sound is not part of it. The event's own cluster never
    counts as its context — a map screen that beeps at itself is not a fight.
    """
    es = _num(event.get("start"), 0)
    ee = _num(event.get("end"), es)
    gaps = [max(0.0, max(es, c["start"]) - min(ee, c["end"]))
            for c in clusters if c["audio"] and c is not own]
    return min(gaps) if gaps else float("inf")


def _cluster_of(clusters, event):
    t = (_num(event.get("start"), 0) + _num(event.get("end"), 0)) / 2.0
    return next((c for c in clusters if c["start"] - 2.0 <= t <= c["end"] + 2.0), None)


def _near_strong(clusters, event, within=30.0, sound_only=True, own=None) -> int:
    """How many *other* fight clusters sit within `within` seconds.

    `sound_only` (the default) counts only sound-backed clusters: HUD-only sequences are menus/map
    changes. For a recording with no sound evidence at all, HUD/impact clusters are all there is.
    """
    t = (_num(event.get("start"), 0) + _num(event.get("end"), 0)) / 2.0
    return sum(1 for c in clusters if c is not own and (c["audio"] if sound_only else (c["audio"] or c["hud"]))
               and abs((c["start"] + c["end"]) / 2.0 - t) <= within)


def _activity_gap(events, event) -> float:
    """Seconds to the nearest *other* activity event that is not the same moment (overlap ignored).

    Large = an isolated blip. An overlapping twin (a picture event and its sound twin) is the same
    moment, not context, so it does not count here.
    """
    es = _num(event.get("start"), 0)
    ee = _num(event.get("end"), es)
    best = float("inf")
    for x in events or ():
        if x is event or not isinstance(x, dict) or kind_of(x) not in ACTIVITY_KINDS:
            continue
        xs = _num(x.get("start"), 0)
        xe = _num(x.get("end"), xs)
        gap = max(0.0, max(xs, es) - min(xe, ee))
        if gap <= 0.0:
            continue                                # overlapping twin: the same moment, not context
        best = min(best, gap)
    return best


def _crisp(event) -> float:
    """How crisp the sound on an event is (loud x fast-change), 0 when it was never measured."""
    a = (event or {}).get("audio") or {}
    if a.get("crisp") is not None:
        return _num(a.get("crisp"), 0.0)
    if a.get("movement"):
        return 0.0
    # never measured (a test, or an older attachment): treat it as a real hit rather than lose it
    return 1.0 if a else 0.0


def _before(events, event, within: float) -> bool:
    """True when real activity ends within `within` seconds in front of this moment."""
    es = _num(event.get("start"), 0)
    for x in events or ():
        if x is event or not isinstance(x, dict) or kind_of(x) not in ACTIVITY_KINDS:
            continue
        xe = _num(x.get("end"), _num(x.get("start"), 0))
        if 0.0 <= es - xe <= within:
            return True
    return False


def _any_within(events, event, within: float) -> bool:
    """True when any other activity moment sits within `within` seconds (either side)."""
    es, ee = _num(event.get("start"), 0), _num(event.get("end"), 0)
    for x in events or ():
        if x is event or not isinstance(x, dict) or kind_of(x) not in ACTIVITY_KINDS:
            continue
        xs, xe = _num(x.get("start"), 0), _num(x.get("end"), 0)
        if max(0.0, max(xs, es) - min(xe, ee)) <= within:
            return True
    return False


def _strong_near(events, event, within=10.0, skip=()):
    """The nearest meaningful event before/after a weak moment: a sound-backed hit, a discovery or
    dialogue. A transition that leads into one of these keeps its lead-in; a transition into menus does not.

    `skip` are events that belong to the same moment as this one: two flashes two seconds apart are one
    beat, and they must not vouch for each other.
    """
    es = _num(event.get("start"), 0)
    ee = _num(event.get("end"), es)
    skip = set(id(x) for x in (skip or ()))
    best, best_gap = None, within
    for x in events or ():
        if x is event or not isinstance(x, dict) or id(x) in skip:
            continue
        kind = kind_of(x)
        strong = strong_audio(x) or kind in ("discovery", "dialogue", "boss_intro", "boss_phase", "boss_victory")
        if not strong:
            continue
        xs = _num(x.get("start"), 0)
        xe = _num(x.get("end"), xs)
        gap = max(0.0, max(xs, es) - min(xe, ee))       # 0 when they touch/overlap
        if gap <= 0.0:
            continue                                    # same moment (e.g. a picture event and its
                                                        # sound twin) is not a separate meaningful event
        if gap <= best_gap:
            best, best_gap = x, gap
    return best


def _event_window(event, duration, min_len, max_len, cluster=None, bridge=None,
                  pad_to_min: bool = True) -> tuple[float, float]:
    """Where the clip starts and ends, from the event and the fight it belongs to.

    A sustained sound-backed fight gets its cluster's span (up to max_len); a short impact stays short;
    a victory with real combat in front of it keeps the finishing action and its aftermath. A weak
    transition that leads into a meaningful event extends to include it (lead-in).

    `pad_to_min=False` is used for a brief event whose cluster is a lone blip: the clip is centred on
    the event with a small lead/tail and is allowed to be shorter than `min_len` (floor
    `MIN_CLIP_SECONDS`) instead of being padded to 15 s with unrelated walking.
    """
    s = float(event.get("start", 0.0))
    e = float(event.get("end", s + min_len))
    peak = float(event.get("peak", (s + e) / 2.0))
    kind = kind_of(event)
    a, b = s, e
    if pad_to_min:
        lead = min(9.0, max(4.0, min_len * 0.3))
        tail = min(9.0, max(5.0, min_len * 0.3))
        if cluster and (cluster["audio"] or (cluster["impact"] and cluster["count"] >= SUSTAINED_VISUAL)):
            a, b = cluster["start"], cluster["end"]
            lead, tail = 5.0, 6.0
        if kind in ("victory", "boss_victory") and cluster and cluster["audio"]:
            a, b = cluster["start"], max(e, cluster["end"])
            tail = 10.0                                # the finishing action and its aftermath
    else:
        lead = min(3.0, max(1.5, (e - s) * 0.5))
        tail = min(4.0, max(1.5, (e - s) * 0.8))
    if bridge is not None:                         # transition/approach -> real event: keep the lead-in
        a = min(a, _num(bridge.get("start"), a))
        b = max(b, _num(bridge.get("end"), b))
        lead, tail = min(lead, 3.0), min(tail, 4.0)
    span = (b - a) + lead + tail
    floor = float(min_len) if pad_to_min else MIN_CLIP_SECONDS
    target = min(float(max_len), max(floor, span))
    if span > target:                              # a long fight: keep its strongest stretch
        start = peak - target * 0.55
    else:
        start = a - lead
    if duration and duration > 0:
        start = max(0.0, min(start, max(0.0, duration - target)))
        end = min(duration, start + target)
    else:
        start, end = max(0.0, start), start + target
    if end - start < floor:
        end = min(duration or (start + floor), start + floor)
        start = max(0.0, end - floor)
    return round(start, 2), round(end, 2)


def _score(event: dict, game: str | None, kind: str, cluster=None, near_strong: int = 0) -> int:
    base = _num(event.get("score"), 55.0)
    evidence = {str(x).strip().lower() for x in (event.get("evidence") or []) if str(x).strip()}
    audio = strong_audio(event)
    hud = bool(event.get("hud"))
    scene = "scene cut" in evidence
    flash = "bright flash" in evidence
    if audio:
        base += 10                                  # a real sound-backed hit
    if hud:
        base += 3
    if event.get("victory"):
        base += 4
    if kind in ("boss", "boss_intro", "boss_phase", "boss_victory", "clutch", "parry",
                "victory", "near_death", "death", "discovery", "kill"):
        base += 6
    if kind == "dialogue":
        base += 6
    if kind in ("action", "unknown"):
        base -= 8
    if game:
        base += 2
    if scene:                                       # a scene change is never a moment by itself
        base -= 10
    if cluster and cluster["audio"]:               # a sustained, sound-backed fight
        if cluster["count"] >= 3:
            base += 8
        if cluster["end"] - cluster["start"] >= 20.0:
            base += 4
    if near_strong >= 1:
        base += 4
    if kind == "victory" and not (audio or hud or near_strong):
        base -= 30                                   # a results screen away from any fight: a menu
    if kind in ("combat", "impact") and not (audio or hud) and near_strong == 0:
        base -= 8 if flash else 4                    # brief flash / camera noise without a fight
    if kind in ("combat", "impact") and event.get("quiet") and near_strong == 0:
        base -= 14                                   # a still screen (map, menu) is not action
    if kind == "combat" and evidence and evidence <= {"sustained action"} and not (audio or hud or near_strong):
        # A long silent burst (>= 5 s) is real action in a quiet game; a brief one is travelling.
        dur = max(0.0, _num(event.get("end"), 0) - _num(event.get("start"), 0))
        base -= 18 if dur < 5.0 else 6
    return int(max(0, min(98, round(base))))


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
               game: str | None = None, limit: int | None = None, min_score: float = 52.0,
               words: list | None = None) -> list[dict]:
    """Clip candidates for a whole video, best first. `limit=None` means every unique event.
    Events scoring below `min_score` (travel, transitions, weak motion) are left out of Shorts; they
    are still part of any Full Encounter that covers them. `words` (the transcript, when there is one)
    is only used to notice that a burst is somebody talking rather than fighting."""
    events = [e for e in (events or ()) if isinstance(e, dict)]
    if duration <= 0 or not events:
        return []
    out = []
    clusters = _clusters(events)
    # Context comes from the moments that could stand on their own. A still screen with no sound of
    # its own (a map being panned, a menu) does not make the stretch around it a fight, however many
    # flashes it carries — which is how a map browse kept getting three "combat" events and a window.
    viable = [e for e in events
              if not (kind_of(e) in ACTIVITY_KINDS and e.get("quiet") and not strong_audio(e))]
    vclusters = _clusters(viable) if len(viable) != len(events) else clusters
    sound_available = any(strong_audio(e) for e in events)
    for n, ev in enumerate(sorted(events, key=lambda e: -_num(e.get("score"), 0.0))):
        kind = kind_of(ev)
        evidence = {str(x).strip().lower() for x in (ev.get("evidence") or []) if str(x).strip()}
        audio = strong_audio(ev)
        hud = bool(ev.get("hud"))
        scene = "scene cut" in evidence
        flash = "bright flash" in evidence
        quiet = bool(ev.get("quiet"))
        center = (_num(ev.get("start"), 0) + _num(ev.get("end"), 0)) / 2.0
        cluster = _cluster_of(clusters, ev)             # the window this moment sits in
        own = _cluster_of(vclusters, ev)                # the context it may claim
        if own is None and kind in ("victory", "boss_victory"):
            # a victory just after a real fight keeps that fight in its window
            near_back = [c for c in vclusters if (c["audio"] or c["hud"]) and 0.0 <= center - c["end"] <= 12.0]
            own = max(near_back, key=lambda c: c["end"]) if near_back else None
            cluster = cluster or own
        near = _near_strong(vclusters, ev, within=12.0, sound_only=sound_available, own=own)
        gap = _sound_gap(vclusters, ev, own=own) if sound_available else 0.0
        bridge = _strong_near(events, ev, skip=list(own.get("events") or []) if own else [])
        visual_fight = bool(own and own["impact"] and own["count"] >= SUSTAINED_VISUAL)
        # A handful of scene cuts with no sound and no sustained picture is a cinematic, not a fight,
        # however many flashes it carries.
        if visual_fight and own and not own["audio"] and own["count"] >= 2 \
                and own["scene"] * 2 >= own["count"]:
            visual_fight = False
        ev_dur = max(0.0, _num(ev.get("end"), 0) - _num(ev.get("start"), 0))
        span_c = (cluster["end"] - cluster["start"]) if cluster else 0.0
        # "Sustained" means the cluster spans time (a real fight) or holds ≥2 distinct moments — a pair
        # of overlapping twins (one picture event + its sound twin) is a single moment, not a fight.
        sustained = bool(cluster and (span_c >= 8.0 or (_distinct_count(cluster) >= 2 and span_c >= 4.0)))
        context = visual_fight or near >= 1 or bridge is not None
        # A brief isolated blip with no activity around it is a scene transition / cinematic (the real
        # false positive: a 2 s flash + HUD + cinematic boom whose only "company" was an overlapping
        # twin, with the nearest other event 22 s away), not a highlight. A genuine lone hit keeps a
        # picture flash and no transition markers; an ambient/cinematic boom has no picture flash.
        if (kind in ACTIVITY_KINDS and ev_dur < 4.0 and not sustained
                and _activity_gap(events, ev) > CONTEXT_GAP and not context
                and (scene or hud or "bright flash" not in evidence)):
            continue
        # Somebody talking over a picture with no fight around it is a cutscene or a conversation: the
        # speech pipeline already clips those, so the picture pass must not call them combat. It only
        # applies where the recording has real hits elsewhere (a silent source has nothing else to go
        # on, and a burst inside a real fight keeps its words — a talkative streamer must not lose
        # their clips).
        talking = sound_available and _speech_share(ev, words) >= SPEECH_SHARE
        if kind in ("combat", "impact") and talking and not context:
            continue
        # A still screen (a map, a menu, a loading card) is not action whatever it flashes.
        if kind in ("combat", "impact") and quiet and near < 1 and bridge is None:
            continue
        # --- selection rules derived from the real 10-minute / 80-minute tests ---
        if sound_available:
            # 1. A measured results screen with no sound on it is a menu or map transition, even if a
            #    fight happens nearby. Label boss_victory is untouched.
            if kind == "victory" and not audio:
                continue
            # 1b. A victory with sound still has to sit in a fight: activity in front of it, another
            #     sound-backed cluster beside it, or a picture-only fight of its own. A quiet results
            #     screen far from any action (a menu, a cutscene card) is not a win.
            if kind == "victory" and not (visual_fight or near >= 1
                                          or _before(events, ev, VICTORY_CONTEXT)
                                          or not _any_within(events, ev, VICTORY_NEARBY)):
                continue
            # 2. A weak or soundless action moment with no fight around it is walking, a menu or
            #    random weapon testing — not combat. Keep it only inside a picture-only fight, when
            #    it leads into a real event (bridge), or when the sound on it is a real hit.
            if (kind in ("combat", "impact") and not context
                    and (not audio or _crisp(ev) < CRISP_FLOOR)):
                continue
            # 3. A scene change with no sound, no fight near it and no lead-in is a transition.
            if scene and not audio and gap > CONTEXT_GAP and not context:
                continue
        else:
            # Silent recording (no sound evidence at all): picture evidence is all there is. HUD and
            # flashes are meaningful, but a brief isolated swing/flash is still not a moment.
            if kind == "victory" and not (audio or hud):
                continue
            if scene and not (audio or hud) and near < 1 and not visual_fight:
                continue
            if (kind in ("combat", "impact") and not (audio or hud) and near < 1
                    and (scene or flash) and ev_dur < 3.0 and not visual_fight):
                continue
            # A brief isolated swing/flash in a silent recording is weapon testing or a single hit, not
            # a moment; a sustained burst or a picture-only fight (several attacks) stays eligible.
            if (kind in ("combat", "impact") and not (audio or hud) and near < 1
                    and not visual_fight and (cluster or {}).get("count", 0) < 2 and ev_dur < 5.0):
                continue
        score = _score(ev, game, kind, cluster, near)
        if score < float(min_score):
            continue
        # 4. Brief motion-only combat still needs a real bar; a longer silent burst is real action.
        if (kind == "combat" and not (audio or hud) and near < 1 and ev_dur < 5.0
                and score < 60 and bridge is None and not visual_fight):
            continue
        # A brief event whose cluster is a lone blip is centred, not padded to min_len with walking.
        pad_to_min = not (ev_dur < 8.0 and not sustained)
        a, b = _event_window(ev, duration, min_len, max_len, cluster,
                             bridge if kind != "victory" else None, pad_to_min=pad_to_min)
        floor = MIN_CLIP_SECONDS if not pad_to_min else min(min_len, duration)
        if b - a < floor - 1 or b <= a:
            continue
        copy = _copy_for(kind, game, n)
        shown = [str(x)[:80] for x in (ev.get("evidence") or []) if str(x).strip()][:4]
        out.append({
            "start": a, "end": b,
            "score": score,
            "category": CATEGORY.get(kind, "other"),
            "hook": copy["hook"], "title": copy["title"], "description": copy["description"],
            "hashtags": copy["hashtags"], "highlight_words": [],
            "reason": "; ".join(shown) or "a strong moment in the gameplay",
            "visual": True, "visual_kind": kind,
            "audio_hit": audio,
            "captions": False,
            "_mid": round(center, 2),
        })
    out.sort(key=lambda c: -c["score"])
    # One Short per continuous traversal: among weak (soundless, low-score) combat/impact clips, keep
    # only the best in any 20 s stretch, so a long walk does not produce several Shorts.
    kept = []
    for c in out:
        weak = (not c.get("audio_hit")) and c["score"] < 75 and c["visual_kind"] in ("impact", "combat")
        if weak and any((not p.get("audio_hit")) and p["score"] < 75
                        and p["visual_kind"] in ("impact", "combat")
                        and c["start"] <= p["end"] + 20 and p["start"] <= c["end"] + 20 for p in kept):
            continue
        kept.append(c)
    out = kept
    return out if limit is None or limit <= 0 else out[:limit]


def snap_to_speech(clip: dict, words: list, max_len: int | None = None) -> dict:
    """Move a Short's edges onto spoken-word/sentence boundaries when words overlap it.

    A start that cuts into a word moves to that word's beginning (or to a word ending just before);
    an end that stops mid-word moves to the word's end, then on to the next sentence break within a
    few seconds (and never past `max_len`). It never shortens the action and never invents words.
    """
    if not words:
        return clip
    try:
        ws = sorted((w for w in words if w.get("s") is not None), key=lambda w: float(w["s"]))
    except (TypeError, ValueError):
        return clip
    if not ws:
        return clip
    s, e = float(clip.get("start", 0)), float(clip.get("end", 0))
    # Only a clip with speech over it is adjusted; a silent stretch must not grow into later talking.
    if not any(float(w.get("s", 0)) < e and float(w.get("e", 0)) > s for w in ws):
        return clip
    inside = [w for w in ws if float(w.get("s", 0)) < s < float(w.get("e", 0))]
    if inside:
        s = min(float(w["s"]) for w in inside)
    else:
        before = [w for w in ws if 0.0 <= s - float(w.get("e", 0)) <= 1.2]
        if before:
            s = max(float(w["s"]) for w in before)
    # Start at the beginning of the sentence when it is close (at most 3 s earlier): a conversation
    # should not begin on its second line just because the action did.
    bounds = [float(ws[0].get("s", 0))]
    for prev, w in zip(ws, ws[1:]):
        gap = float(w.get("s", 0)) - float(prev.get("e", 0))
        if gap >= 0.45 or str(prev.get("w", "")).strip()[-1:] in (".", "?", "!", "۔", "؟"):
            bounds.append(float(w.get("s", 0)))
    close = [b for b in bounds if s - 3.0 <= b <= s + 0.05]
    if close:
        s = max(close)
    inside_e = [w for w in ws if float(w.get("s", 0)) < e < float(w.get("e", 0))]
    if inside_e:
        e = max(float(w["e"]) for w in inside_e)
    limit = e + 6.0
    if max_len:
        limit = min(limit, s + float(max_len))
    after = [w for w in ws if float(w.get("e", 0)) >= e - 0.05]
    for i, w in enumerate(after):
        we = float(w.get("e", 0))
        if float(w.get("s", 0)) > limit:
            break
        e = max(e, we)
        nxt = after[i + 1] if i + 1 < len(after) else None
        gap = (float(nxt["s"]) - we) if nxt else 9.0
        if str(w.get("w", "")).strip()[-1:] in (".", "?", "!", "۔", "؟") or gap >= 0.45:
            break
    if max_len:                       # the Shorts limit is still respected, even after finishing a sentence
        e = min(e, s + float(max_len))
    return {k: v for k, v in {**clip, "start": round(max(0.0, s), 2),
                              "end": round(max(s + 0.5, e), 2)}.items()}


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
            e["audio"] = {"t": best.get("t"), "kind": best.get("kind"), "score": best.get("score"),
                          "loud": best.get("loud"), "crisp": best.get("crisp"),
                          "movement": bool(best.get("movement"))}
            ev_text = list(e.get("evidence") or [])
            if best.get("evidence"):
                ev_text.append(str(best["evidence"][0]))
            e["evidence"] = list(dict.fromkeys(ev_text))
        out.append(e)
    return out


def add_audio_only(events: list[dict], impacts: list[dict], min_gap: float = 8.0) -> list[dict]:
    """Sharp *hits* with no picture event around them are moments too (a hit off screen).

    A footstep, a menu whoosh or the wind is left out: it is motion, not a moment, and letting it
    through is how a walk across an empty room became a Short.
    """
    out = list(events or ())
    for hit in impacts or ():
        if hit.get("movement"):
            continue
        t = float(hit.get("t", -1e9))
        if any(abs(float(e.get("peak", e.get("start", 0))) - t) <= min_gap for e in out):
            continue
        out.append({
            "kind": "impact", "start": max(0.0, t - 1.5), "end": t + 2.0, "peak": t,
            "strength": 0.6, "score": 58, "hud": False, "impact": True, "victory": False,
            "evidence": list(hit.get("evidence") or ["sharp sound"]), "source": "sound",
            "audio": {"t": t, "kind": hit.get("kind"), "score": hit.get("score"),
                      "loud": hit.get("loud"), "crisp": hit.get("crisp"), "movement": False},
        })
    return out


# ---------------------------------------------------------------- output quality and explanation
def _clip_speech(clip: dict, words) -> float:
    a, b = _num(clip.get("start")), _num(clip.get("end"))
    spans, last = [], None
    for w in words or ():
        try:
            s, e = max(a, float(w.get("s", 0))), min(b, float(w.get("e", 0)))
        except (TypeError, ValueError):
            continue
        if e > s:
            spans.append((s, e))
    spans.sort()
    total = 0.0
    for s, e in spans:
        if last is None or s > last:
            total += e - s
        elif e > last:
            total += e - last
        last = max(last or e, e)
    return total


def _near_activity(clip: dict, events) -> int:
    a, b = _num(clip.get("start")), _num(clip.get("end"))
    n = 0
    for e in events or ():
        k = kind_of(e)
        if k not in ACTIVITY_KINDS:
            continue
        s, t = _num(e.get("start")), _num(e.get("end", e.get("start")))
        if t >= a - 5 and s <= b + 5:
            n += 1
    return n


def quality_verdict(clip: dict, *, events=None, words=None) -> tuple[bool, str]:
    """Honest action/story gate for one Short. A score is not evidence of quality."""
    kind = kind_of(clip)
    a, b = _num(clip.get("start")), _num(clip.get("end"))
    span = max(0.5, b - a)
    speech = _clip_speech(clip, words)
    frac = speech / span
    evidence = {str(x).strip().lower() for x in (clip.get("evidence") or ())}
    audio = strong_audio(clip)
    near = _near_activity(clip, events)
    if kind in ("victory", "boss_victory"):
        if "quiet results screen" in evidence and not audio:
            return False, "a quiet results/menu card, not a victory"
        if frac >= 0.45 and near == 0:
            return True, "story moment (mostly dialogue, not a victory)"
        if not audio and near == 0:
            return False, "a victory needs sound or a fight beside it"
    if kind in ("combat", "impact"):
        if frac >= 0.55 and near == 0:
            return True, "story moment (mostly talking, not combat)"
        if not audio and near == 0 and not clip.get("hud"):
            return False, "no sound or fight context for an action Short"
    if kind in ("dialogue", "story"):
        return True, "story moment"
    return True, ""


def dedupe_story_clips(clips, *, words=None, window: float = 45.0):
    """Drop the lower-scored twin of a conversation/ending that sits within `window` seconds."""
    out, removed = [], []
    for c in sorted(clips or (), key=lambda x: -float(x.get("score", 0) or 0)):
        a, b = _num(c.get("start")), _num(c.get("end"))
        story_like = kind_of(c) in ("dialogue", "story") or bool(c.get("story"))
        twin = None
        if story_like:
            for kept in out:
                ka, kb = _num(kept.get("start")), _num(kept.get("end"))
                kspeech = _clip_speech(kept, words) / max(0.5, kb - ka)
                if (kspeech >= 0.45 or kind_of(kept) in ("dialogue", "story")) and abs(ka - a) <= window:
                    twin = kept
                    break
        if twin is not None:
            removed.append({"clip": c, "reason": "duplicate conversation/ending", "kept": twin})
            continue
        out.append(c)
    out.sort(key=lambda x: (_num(x.get("start")), _num(x.get("end"))))
    return out, removed


def filter_outputs(clips, *, events=None, words=None, fallback: bool = True):
    """Apply the honest gate, then remove duplicate story/ending clips.

    With `fallback`, an over-strict gate never leaves a job with zero clips: the best original survivor
    is kept and the trace says so. Returns (clips, trace).
    """
    trace, kept = [], []
    for c in clips or ():
        ok, why = quality_verdict(c, events=events, words=words)
        row = {"id": c.get("id"), "start": c.get("start"), "end": c.get("end"),
               "kind": kind_of(c), "score": c.get("score"), "accepted": bool(ok),
               "reason": why or "accepted"}
        if ok:
            if why.startswith("story moment"):
                c = dict(c)
                c["kind"] = "dialogue"
                c["story"] = True
                c["evidence"] = list(dict.fromkeys(list(c.get("evidence") or []) + ["dialogue, not combat"]))
            kept.append(c)
        trace.append(row)
    deduped, removed = dedupe_story_clips(kept, words=words)
    for r in removed:
        for row in trace:
            if row["id"] == r["clip"].get("id") or (row["start"] == r["clip"].get("start") and row["end"] == r["clip"].get("end")):
                row["accepted"] = False
                row["reason"] = r["reason"]
    if fallback and not deduped and clips:
        best = max(clips, key=lambda c: float(c.get("score", 0) or 0))
        deduped = [best]
        trace.append({"id": best.get("id"), "start": best.get("start"), "end": best.get("end"),
                      "kind": kind_of(best), "score": best.get("score"), "accepted": True,
                      "reason": "fallback: every candidate was filtered"})
    return deduped, trace


def selection_trace(candidates, selected, *, events=None, words=None) -> list[dict]:
    """Per-candidate explanation: accepted, filtered or simply not selected by the final quota."""
    chosen = {(round(_num(c.get("start")), 1), round(_num(c.get("end")), 1)) for c in (selected or ())}
    trace = []
    for c in candidates or ():
        key = (round(_num(c.get("start")), 1), round(_num(c.get("end")), 1))
        ok, why = quality_verdict(c, events=events, words=words)
        trace.append({
            "id": c.get("id"), "start": c.get("start"), "end": c.get("end"),
            "kind": kind_of(c), "score": c.get("score"), "audio": bool(strong_audio(c)),
            "accepted": bool(ok and key in chosen),
            "reason": ("selected" if ok and key in chosen else
                       (why or "not selected by the final quota")),
        })
    return trace
