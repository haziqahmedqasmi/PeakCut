"""Grouping real gameplay into bounded boss encounters.

The picture/sound pass produces many short events (combat, impact, victory) and a few measured clues
(screen fade, red tint, dialogue). This module turns them into *bounded* encounter candidates: a
sustained fight, its failed attempts, and an ending — never "from the first fight to the last victory of
the recording".

Grouping is structural, not a single fixed window:

  * activity events are merged into fight segments when the gap between them is small;
  * segments are merged into one encounter while they stay close, unless a victory is followed by a
    *structural* break (a loading screen, or a gap too long to be the same fight) — a cutscene pause
    or a slow results screen inside a minute belongs to the fight it came from, so one boss is not cut
    in half — and a source span ceiling prevents one blob covering the whole recording;
  * a longer pause is still bridged when there is *positive* evidence that the same fight continues:
    continuous dialogue through the pause, or a cinematic/victory-like interval between two phases
    with at least a spoken line. This is never a bigger blind window: no bridge without evidence, no
    bridge across a loading screen, and the total span stays bounded. Ordinary travel or silence
    between two fights is still two encounters;
  * attempt boundaries come from labelled deaths/respawns, or from screen fades that are *not* part of
    an ending or a phase-transition cinematic (a cluster of fades, or a fade beside a victory card, is
    a cutscene, not a death), or (only when neither exists) a loading screen between resumed fight
    segments. A quiet minute inside one fight is a pause, not a death;
  * when the fight already carries measured activity after its victory (a victory animation or the
    aftermath itself), the aftermath walk does not stretch past that last measured beat into whatever
    results screen follows;
  * the introduction (talking, a cinematic card) in front of the first fight and the aftermath behind
    the last one are gathered in when the picture or the transcript says they are there, bounded and
    never across a loading screen or a neighbour;
  * a victory near the end makes the final attempt a win; a red tint or dialogue inside the span is kept
    as a child event for review.

Everything carries evidence, a method, a confidence and a support score. Nothing here claims a boss
kill from a loud sound; an uncertain encounter is kept and flagged for review rather than dropped.
"""

from __future__ import annotations

from .. import audioevents, signalintel
from . import schema


def _norm(v) -> str:
    return str(v or "").strip().lower().replace("-", "_").replace(" ", "_")


def _has(event, *labels) -> bool:
    return _norm(event.get("label") or event.get("kind")) in {_norm(x) for x in labels}


def _make(kind, event, *, parent="", confidence=None):
    return schema.new_event(
        kind, float(event.get("start", 0)), float(event.get("end", 0)),
        peak=event.get("peak"), score=event.get("score", 50),
        confidence=float(event.get("confidence", 0.5) if confidence is None else confidence),
        source=str(event.get("source") or "inferred"), method=str(event.get("method") or "gaming.structure"),
        evidence=list(event.get("evidence") or []), parent=parent)

GROUP_VERSION = 5

ACTIVITY = {"combat", "impact", "explosion", "kill", "boss_intro", "boss_phase", "boss_victory",
            "finisher", "combo", "knockdown"}
VICTORY = {"victory", "boss_victory", "match_end", "finish", "knockout", "perfect_round"}
DEATH = {"death", "respawn", "boss_reset", "retry"}
BOSS = {"boss_intro", "boss_phase", "boss_victory"}
CINEMATIC = {"cutscene", "story", "choice", "mission", "discovery"}

# struct-tuning knobs (seconds unless noted); conservative by design
SEG_GAP = 30.0            # activity closer together than this is one fight segment
MERGE_GAP = 90.0          # fight segments closer than this may belong to one encounter
POST_VICTORY_GAP = 20.0   # after a victory, a real pause means the next fight is a new encounter
BIG_GAP = 120.0           # a gap this long is a new encounter even with no scene break to prove it
MAX_ENCOUNTER_SPAN = 2400.0   # 40 min: one long boss fight is allowed, not a whole-recording blob
ATTEMPT_GAP = 25.0        # an inferred pause between resumed segments (used only with no better evidence)
MIN_SPAN = 30.0           # shorter than this is a highlight, not an encounter
MIN_ACTIVITY = 2
LEAD_MAX = 120.0          # how far back an introduction (talking, a still screen) may be gathered
AFTER_MAX = 90.0          # how far forward an aftermath may be gathered
STILL_ENCOUNTER = 0.5     # part of an encounter that is a still screen above which it is not rendered

# evidence that one fight continues across a pause (never a blind bigger window)
BRIDGE_MAX = 180.0        # a longer gap is not bridged by dialogue alone
BRIDGE_SPEECH = 0.35      # this much of the pause is actually talk: a cutscene/conversation
CINE_BRIDGE_MAX = 120.0   # a single cinematic victory card may bridge a shorter pause
PHASE_BRIDGE_MAX = 180.0  # two victory/cinematic cards may bridge a measured phase-transition pause
CINE_SPEECH = 0.02        # ...as long as at least somebody speaks across it
VICTORY_CONTEXT = 30.0    # a real win has fight activity this close in front of it
FADE_CLUSTER_GAP = 45.0   # fades this close are one cinematic/phase transition, not separate deaths
FADE_MERGE_GAP = 1.0      # overlapping/touching detections are one dark interval, not two deaths
FADE_VICTORY_GUARD = 20.0 # a fade beside a victory card is the transition, not a death
STRUCTURAL_FADE = 6.0     # a fade this long is a loading screen; a 4-5 s death fade is not
ATTEMPT_RESUME = 90.0     # a death/respawn resumes the fight within this; an ending does not


def _start(e):
    try:
        return float(e.get("start", 0))
    except (TypeError, ValueError):
        return 0.0


def _end(e):
    try:
        return float(e.get("end", e.get("start", 0)))
    except (TypeError, ValueError):
        return _start(e)


def _kind(e):
    return str(e.get("kind") or "").lower()


def _is_victory(e):
    return _kind(e) in VICTORY or _has(e, *VICTORY)


def _is_death(e):
    return _kind(e) in DEATH or _has(e, *DEATH)


def _is_fade(e):
    return _kind(e) == "screen_fade" or _has(e, "screen_fade")


def _is_boss(e):
    return _kind(e) in BOSS or _has(e, *BOSS)


def _is_movement(e) -> bool:
    """A footstep or a menu whoosh heard with no picture behind it: motion, not a fight beat.

    These used to open and close encounter segments on their own, which is how a walk across an empty
    room could end up inside (or instead of) a boss fight.
    """
    if str(e.get("source") or "") != "sound":
        return False
    a = e.get("audio") or {}
    return bool(a.get("movement")) or float(a.get("crisp") or 1.0) < audioevents.CRISP_FLOOR


def _real_hit(e) -> bool:
    """A sound loud and crisp enough to be a weapon hit rather than a footstep or a menu whoosh."""
    a = e.get("audio")
    if not a or a.get("movement"):
        return False
    crisp = a.get("crisp")
    if crisp is None:               # never measured (a test, or an older attachment): give it the benefit
        return True
    return float(crisp) >= 0.045


def _scene_break(digest, fades, a: float, b: float) -> bool:
    """True when a real scene break sits inside (a, b): a load screen, or a long fade.

    This is the structural difference between "the boss went down and the story continued" and "a new
    area started". Short dark beats (a cutscene fade, a blink) and a 4-5 s death transition are not
    breaks; only a full loading-screen-length dark stretch is, matching the digest's 6 s dark run.
    """
    for s, e in signalintel.dark_runs(digest, min_sec=STRUCTURAL_FADE):
        if s < b and e > a:
            return True
    for f in fades or ():
        if _start(f) < b and _end(f) > a and (_end(f) - _start(f)) >= STRUCTURAL_FADE:
            return True
    return False


def _words_in(words, a: float, b: float) -> bool:
    for w in words or ():
        try:
            if float(w.get("e", 0)) > a and float(w.get("s", 0)) < b:
                return True
        except (TypeError, ValueError):
            continue
    return False


def _speech_seconds(words, a: float, b: float) -> float:
    """Seconds of actual speech inside (a, b), with overlapping words counted once."""
    spans = []
    for w in words or ():
        try:
            s, e = max(a, float(w.get("s", 0))), min(b, float(w.get("e", 0)))
        except (TypeError, ValueError):
            continue
        if e > s:
            spans.append((s, e))
    spans.sort()
    total, last = 0.0, None
    for s, e in spans:
        if last is None or s > last:
            total += e - s
            last = e
        elif e > last:
            total += e - last
            last = e
    return total


def _bridge(a: float, b: float, *, digest, words, events) -> str:
    """A reason the same fight continues across the pause (a, b), or "" when there is none.

    This is deliberately positive evidence, not a wider blind gap: a conversation running through the
    pause (an introduction or a cutscene between phases), or a cinematic/victory-like interval with at
    least one spoken line. A loading screen still separates areas; plain silence or unrelated travel
    does not qualify, so two different fights stay apart.

    A *single* victory card only bridges a short pause. A longer pause (the observed 139 s
    phase-transition cinematic in the real Phantom Blade Zero fight) needs two measured
    victory/cinematic cards plus a spoken line: a boss that "died" twice while the same fight continues,
    not a results screen followed by a new area. Without those two cards the long pause stays a split,
    so genuinely different fights are not merged just because they are close.
    """
    gap = float(b) - float(a)
    if gap <= 0 or gap > BRIDGE_MAX:
        return ""
    fades = [e for e in (events or ()) if _is_fade(e)]
    if _scene_break(digest, fades, a, b):
        return ""                                      # a loading screen is the door to a new area
    inside = [e for e in (events or ()) if a < _start(e) < b]
    if any(_kind(e) == "boss_intro" or _has(e, "boss_intro") for e in inside):
        return ""                                      # a new boss begins in the pause: never the same fight
    if any(_kind(e) == "boss_phase" or _has(e, "boss_phase", "phase_transition") for e in inside):
        return "a labelled phase transition"
    cards = [e for e in inside if _is_victory(e) or _is_boss(e) or _kind(e) in CINEMATIC]
    anchor = bool(cards)
    frac = _speech_seconds(words, a, b) / gap
    if frac >= BRIDGE_SPEECH and not anchor:
        # a conversation/cutscene runs through the pause, with no victory card in it: an introduction
        # or a story beat in the same fight, not a results screen followed by something new
        return "dialogue across the pause"
    if CINE_SPEECH <= frac < BRIDGE_SPEECH:
        if gap <= CINE_BRIDGE_MAX and anchor:
            # a sparse spoken line with one victory-like/cinematic screen between two bursts: a phase
            # transition. Dense talk plus a victory card is a results screen, and that is not bridged.
            return "a cinematic between phases"
        if gap <= PHASE_BRIDGE_MAX and len(cards) >= 2:
            # the longer phase-transition cinematic: two measured victory/cinematic cards (the boss
            # falls, transforms, and the fight resumes as the same encounter) plus a spoken line.
            return "a long cinematic between phases"
    return ""


def _choose_victory(vics, spans, a: float, b: float):
    """The measured win of this encounter, or None.

    A results-like screen in a cutscene is not a win. Prefer the last victory with fight activity just
    in front of it (a boss goes down during the fight); if nothing has that context, fall back to the
    old behaviour rather than dropping a win the recording plainly shows.
    """
    inside = [v for v in sorted(vics or (), key=_start) if a - 5.0 <= _start(v) <= b + 25.0]
    if not inside:
        return None

    def has_context(v) -> bool:
        t = _start(v)
        ev_text = " ".join(str(x).lower() for x in (v.get("evidence") or ()))
        scene_cut = "scene cut" in ev_text
        for span in spans or ():
            try:
                s, e = float(span[0]), float(span[1])
            except (TypeError, IndexError, ValueError):
                continue
            # A real winner has fight activity in the 30 s before it. A 7 s combat stretch is enough;
            # a 3 s measured burst plus an explicit scene cut also counts (that is the observed win).
            # A 3.5 s impact before an ending card with no scene cut does not. The fallback below still
            # returns the last victory when nothing has this context.
            if s <= t + 2.0 and e <= t + 2.0 and e >= t - VICTORY_CONTEXT and ((e - s) >= 4.0 or scene_cut):
                return True
        return False

    with_context = [v for v in inside if has_context(v)]
    return with_context[-1] if with_context else inside[-1]


def _end_of(span) -> float:
    try:
        return float(span[1])
    except (TypeError, IndexError, ValueError):
        return float(span[0])


def _fade_boundaries(fades, *, a: float, b: float, final_victory, vics, spans):
    """Screen fades that really sit between attempts.

    A single dark interval with the fight resuming afterwards is a death/respawn pause. Overlapping or
    touching detections are the *same* dark interval, so they are merged before anything else: a death
    screen can produce two overlapping fades at the sampled fps and must not become two attempts (or be
    mistaken for a cinematic). A cluster of distinct fades, a fade beside a victory card, or anything
    after the fight's final victory is a cutscene or phase transition — kept as a child clue, never a
    failed attempt.
    """
    cand = []
    for f in fades or ():
        t = _start(f)
        if not (a < t < b):
            continue
        if final_victory is not None and t >= _start(final_victory) - 1.0:
            continue                                   # ending cutscene, after the fight was won
        cand.append(f)
    cand.sort(key=_start)
    # 1) one dark interval = one candidate, even when the detector split it in two
    merged = []
    for f in cand:
        if merged and _start(f) - _end(merged[-1]) <= FADE_MERGE_GAP:
            m = merged[-1]
            m["end"] = round(max(_end(m), _end(f)), 2)
            m["confidence"] = max(float(m.get("confidence", 0) or 0),
                                  float(f.get("confidence", 0) or 0))
            ev = list(m.get("evidence") or [])
            for x in f.get("evidence") or ():
                if x not in ev:
                    ev.append(x)
            m["evidence"] = ev[:6]
        else:
            m = dict(f)
            m["start"] = round(_start(f), 2)
            m["end"] = round(_end(f), 2)
            merged.append(m)
    # 2) distinct intervals close together are a cinematic/phase transition, not separate deaths
    groups = []
    for f in merged:
        if groups and _start(f) - _end(groups[-1][-1]) <= FADE_CLUSTER_GAP:
            groups[-1].append(f)
        else:
            groups.append([f])
    out = []
    for group in groups:
        if len(group) >= 2:
            continue                                   # one cinematic/phase transition, not two deaths
        f = group[0]
        if any(v is not final_victory and _start(v) - 1.0 <= _start(f) <= _end(v) + FADE_VICTORY_GUARD
               for v in vics or ()):
            continue                                   # the transition just after a victory card
        if not (any(s > _end(f) and s - _end(f) <= ATTEMPT_RESUME for s, _e in spans or ())
                or (final_victory is not None
                    and 0 < _start(final_victory) - _end(f) <= ATTEMPT_RESUME)):
            continue                                   # nothing resumes: the end of the fight, not a death
        out.append(f)
    return out


class _Seg:
    __slots__ = ("start", "end", "events", "max_score", "impact", "has_victory", "victory_end", "boss_intros")

    def __init__(self, e):
        self.start, self.end = _start(e), max(_end(e), _start(e))
        self.events = [e]
        self.max_score = float(e.get("score", 0) or 0)
        self.impact = _kind(e) in ("impact", "explosion")
        self.has_victory = False
        self.victory_end = 0.0
        self.boss_intros = []


def _segments(events, gap):
    out = []
    for e in sorted(events, key=_start):
        if out and _start(e) - out[-1].end <= gap:
            s = out[-1]
            s.end = max(s.end, _end(e))
            s.events.append(e)
            s.max_score = max(s.max_score, float(e.get("score", 0) or 0))
            s.impact = s.impact or _kind(e) in ("impact", "explosion")
        else:
            out.append(_Seg(e))
    return out


def support(span, activity, has_victory, fades, has_labels) -> float:
    """0–1: how much structure supports this being a real, reviewable encounter."""
    s = 0.45 * min(1.0, span / 300.0)
    s += 0.25 * min(1.0, activity / 10.0)
    s += 0.20 * (1.0 if has_victory else 0.0)
    s += 0.10 * min(1.0, fades / 2.0)
    if has_labels:
        s += 0.10
    return round(min(1.0, s), 3)


def _walk(start: float, *, digest, words, activity, duration: float, backwards: bool,
          max_sec: float) -> float:
    """Gather the introduction (backwards) or the aftermath (forwards) around a fight.

    Included: stretches where somebody is talking, and still screens (a cinematic card, a menu).
    Stopped by: real action, a loading screen (that is the door into the area, not part of it), or the
    first ordinary bucket — the walk is contiguous, so ordinary travel in front of a fight is never
    swallowed just because a quiet map screen sits further back.
    """
    bucket = float((digest or {}).get("bucket") or signalintel.BUCKET)
    if bucket <= 0:
        bucket = signalintel.BUCKET
    rows = {float(r.get("t", -1e9)): r for r in ((digest or {}).get("rows") or [])}
    if backwards:
        t = (int(start / bucket)) * bucket - bucket      # the bucket just in front of the fight
        last = start - max_sec
        step = -bucket
    else:
        t = (int(start / bucket)) * bucket + bucket      # the bucket just after it
        last = min(duration or (start + max_sec), start + max_sec)
        step = bucket
    best = start
    guard = 0
    while guard < 400 and ((t >= last - 1e-6) if backwards else (t < last - 1e-6)):
        guard += 1
        if t < -0.5:
            break
        a, b = t, t + bucket
        if any(not (e <= a or s >= b) for s, e in activity):
            break                                       # real action: the fight already starts/continues here
        row = rows.get(t)
        if row is None:
            for rt, rr in rows.items():
                if rt <= a < rt + bucket:
                    row = rr
                    break
        if row is not None and float(row.get("dark") or 0) >= signalintel.DARK_BUCKET:
            break                                       # a load screen is the boundary, not the content
        talking = _words_in(words, a, b)
        still = bool(row is not None and float(row.get("motion") or 0) <= signalintel.STATIC_MOTION)
        if not (talking or still):
            break                                       # ordinary picture: this is not part of the encounter
        best = a if backwards else b
        t += step
    if backwards:
        return max(0.0, min(start, best))
    return min(duration or (start + max_sec), max(start, best))


def _extend(encounters, *, digest, words, activity, duration: float, vics=None) -> None:
    """Pull each encounter's introduction and aftermath in, without touching its neighbours.

    The aftermath is only walked when the encounter does not already carry measured activity after its
    victory. When it does (a victory animation, the aftermath itself), that last measured beat is the
    honest end — the walk must not stretch past it into whatever results screen follows.
    """
    for i, enc in enumerate(encounters):
        lo = float(encounters[i - 1]["end"]) if i > 0 else 0.0
        hi = float(encounters[i + 1]["start"]) if i + 1 < len(encounters) else float("inf")
        before = float(enc["start"])
        after = float(enc["end"])
        lead = _walk(before, digest=digest, words=words, activity=activity, duration=duration,
                     backwards=True, max_sec=LEAD_MAX)
        lead = max(lead, lo)
        if lead < before - 0.5:
            enc["start"] = round(lead, 2)
            enc.setdefault("evidence", []).append("includes the approach and introduction")
        victory = _choose_victory(vics or (), activity, before, after)
        already_aftermath = bool(victory is not None and any(
            s >= _start(victory) - 0.5 and e <= after + 1.0 for s, e in (activity or ())))
        tail = after
        if not already_aftermath:
            tail = _walk(after, digest=digest, words=words, activity=activity,
                         duration=min(duration or after + AFTER_MAX, hi),
                         backwards=False, max_sec=AFTER_MAX)
            tail = min(tail, hi)
        if tail > after + 0.5:
            enc["end"] = round(tail, 2)
            enc.setdefault("evidence", []).append("includes the aftermath")
        enc["end"] = round(max(enc["end"], enc["start"] + 1.0), 2)


def build(events, duration, *, genre="soulslike", boss_name="", digest=None, words=None):
    """(child_events, attempts, encounters) for one profile's event list. Never raises for odd input.

    `digest` is the storable picture read (`signalintel.digest`) and `words` the transcript: both are
    optional, and grouping still works without them — it is just less sure of where a fight begins
    and ends.
    """
    evs = sorted((e for e in (events or ()) if isinstance(e, dict)), key=_start)
    duration = max(0.0, float(duration or 0))
    acts = [e for e in evs if (_kind(e) in ACTIVITY or _is_boss(e)) and not _is_movement(e)]
    if not acts:
        return [], [], []
    vics = [e for e in evs if _is_victory(e)]
    deaths = [e for e in evs if _is_death(e)]
    fades = [e for e in evs if _is_fade(e)]
    near = [e for e in evs if _kind(e) == "near_death" or _has(e, "near_death")]
    dialogue = [e for e in evs if _kind(e) == "dialogue" or _has(e, "dialogue")]
    boss_evs = [e for e in evs if _is_boss(e)]
    has_labels = bool(boss_evs or deaths)

    segs = _segments(acts, SEG_GAP)
    for s in segs:
        wins = [v for v in vics if s.start - 2.0 <= _start(v) <= s.end + 25.0]
        s.has_victory = bool(wins)
        s.victory_end = max([_end(v) for v in wins], default=0.0)
        s.boss_intros = [b for b in boss_evs if _kind(b) == "boss_intro" and s.start <= _start(b) <= s.end]

    # merge segments into bounded encounters
    merged = []
    cur = None
    for s in segs:
        if cur is not None:
            gap = s.start - cur["end"]
            span = cur["end"] - cur["start"]
            victory_end = cur.get("victory_end") or cur["end"]
            after_victory = bool(cur["has_victory"]) and (s.start - victory_end) > POST_VICTORY_GAP
            # Positive evidence that this is the same fight, not a wider blind window: continuous
            # dialogue through the pause, or a cinematic/victory interval with a spoken line. A loading
            # screen, silence, or unrelated travel is never bridged.
            bridge = _bridge(cur["end"], s.start, digest=digest, words=words, events=evs) \
                if gap > MERGE_GAP else ""
            # A victory only ends an encounter when something structural follows it: a loading screen
            # (a new area) or a gap too long to be the same fight. A cutscene pause, a slow results
            # screen or a retry inside a minute belongs to the fight it came from — the real
            # 80-minute recording was cut in half at a 38 s cinematic pause.
            if after_victory and (bridge or not (_scene_break(digest, fades, victory_end, s.start)
                                                 or gap > BIG_GAP)):
                after_victory = False
            # a fade keeps a fight together only across a short gap: a one-second blink in the middle
            # of two stretches a minute and a half apart is not a bridge
            fade_bridge = any(cur["end"] - 3.0 <= _start(f) <= s.start + 3.0 for f in fades) and gap <= MERGE_GAP
            new_boss = bool(s.boss_intros) and bool(cur["boss_intros"])
            fits = span + gap + (s.end - s.start) <= MAX_ENCOUNTER_SPAN
            if (gap <= MERGE_GAP or fade_bridge or bridge) and not after_victory and not new_boss and fits:
                cur["end"] = max(cur["end"], s.end)
                cur["segs"].append(s)
                cur["has_victory"] = cur["has_victory"] or s.has_victory
                cur["victory_end"] = max(cur.get("victory_end") or 0.0, s.victory_end or 0.0)
                cur["activity"] += len(s.events)
                cur["boss_intros"] += s.boss_intros
                if bridge:
                    cur.setdefault("bridges", []).append(bridge)
                continue
        cur = {"start": s.start, "end": s.end, "segs": [s], "has_victory": s.has_victory,
               "victory_end": s.victory_end, "activity": len(s.events),
               "boss_intros": list(s.boss_intros), "bridges": []}
        merged.append(cur)

    child, attempts, encounters = [], [], []
    spans = [(_start(x), _end(x)) for x in acts]
    for e in merged:
        span = e["end"] - e["start"]
        if span < MIN_SPAN or e["activity"] < MIN_ACTIVITY:
            continue
        # attempt boundaries: labelled deaths, measured fades that are really pauses (not a cutscene,
        # a phase transition or the ending), else a real scene break between resumed fights. A quiet
        # minute inside one fight is a pause, not a death.
        bounds = []
        for d in deaths:
            if e["start"] < _start(d) < e["end"]:
                bounds.append((_start(d), "death/respawn", float(d.get("confidence", 0.6) or 0.6), "labelled", d))
        death_start = bounds[-1][0] if bounds else e["start"]
        final_vic = _choose_victory(vics, spans, death_start, e["end"])
        for f in _fade_boundaries(fades, a=e["start"], b=e["end"], final_victory=final_vic,
                                  vics=vics, spans=spans):
            bounds.append((_start(f), "screen faded to black between attempts",
                           float(f.get("confidence", 0.45) or 0.45), "measured", f))
        if not bounds:
            for a, b in zip(e["segs"], e["segs"][1:]):
                if b.start - a.end >= ATTEMPT_GAP and _scene_break(digest, None, a.end, b.start):
                    bounds.append((b.start, "loading screen between attempts", 0.5, "measured", None))
        bounds.sort(key=lambda x: x[0])
        atts = []
        seg_start = e["start"]
        for n, (t, why, conf, how, src) in enumerate(bounds, 1):
            if t <= seg_start:
                continue
            atts.append(schema.new_attempt(
                n, seg_start, t, outcome="failed", confidence=min(0.55, conf), death=t,
                evidence=[why, "inferred from the picture" if how == "inferred" else how],
                events=[str((src or {}).get("id", ""))]))
            seg_start = t
        if final_vic:
            vend = max(_end(final_vic), seg_start + 3.0)
            atts.append(schema.new_attempt(
                len(atts) + 1, seg_start, vend, outcome="victory",
                highest_phase=max([int(b.get("phase", 0) or 0) for b in boss_evs if _start(b) <= vend] or [0]),
                confidence=min(0.75, float(final_vic.get("confidence", 0.5) or 0.5) + 0.1),
                evidence=list(final_vic.get("evidence") or []) + ["measured results/quiet screen"],
                events=[str(final_vic.get("id", ""))]))
            e["end"] = max(e["end"], vend)
        elif not atts:
            atts.append(schema.new_attempt(
                1, seg_start, e["end"], outcome="unknown", confidence=0.4,
                evidence=["measured combat", "pauses inside the fight are not treated as deaths"]))
        # an encounter must have structure: a victory, more than one attempt, or a substantial fight.
        # A lone burst or a pair of travel moments stays a Short (or nothing) instead.
        has_structure = bool(final_vic or e["has_victory"]) or len(atts) >= 2 or e["activity"] >= 4
        if span < MIN_SPAN or e["activity"] < MIN_ACTIVITY or not has_structure:
            continue
        phases = sorted({int(b.get("phase", 0) or 0) for b in boss_evs
                         if e["start"] <= _start(b) <= e["end"] and int(b.get("phase", 0) or 0) > 0})
        conf = round(min(0.55, 0.35 + 0.2 * min(1.0, e["activity"] / 12.0)
                         + (0.15 if (final_vic or e["has_victory"]) else 0.0)), 3)
        name = boss_name or next((str(b.get("boss") or "").strip() for b in boss_evs
                                  if e["start"] <= _start(b) <= e["end"] and b.get("boss")), "") or "Boss encounter"
        sup = support(e["end"] - e["start"], e["activity"], bool(final_vic or e["has_victory"]),
                      len([f for f in fades if e["start"] <= _start(f) <= e["end"]]), has_labels)
        bridge_note = sorted(set(e.get("bridges") or []))
        enc = schema.new_encounter(
            name if has_labels else "Boss encounter (review)", genre=genre or "soulslike",
            attempts=[a["id"] for a in atts], phases=phases, confidence=conf,
            evidence=["sustained fights grouped by structure"]
                     + ([f"one continued fight across a pause ({', '.join(bridge_note)})"] if bridge_note else [])
                     + (["measured results screen"] if (final_vic or e["has_victory"]) else [])
                     + (["screen fades between attempts"] if any(_is_fade(f) for f in evs if e["start"] <= _start(f) <= e["end"]) else [])
                     + (["labels present"] if has_labels else ["inferred from the picture; review boundaries"]),
            start=e["start"], end=e["end"])
        enc["support"] = sup
        enc["won"] = bool(final_vic or e["has_victory"])
        enc["sound"] = any(_real_hit(x) for x in e["segs"] for x in x.events)
        enc["needs_review"] = bool((not has_labels) or conf < 0.55)
        enc["method"] = "labels+structure" if has_labels else "measured.structure"
        encounters.append(enc)
        attempts.extend(atts)
        # keep the clues inside the encounter as child events for review
        for src in near + dialogue + fades:
            if e["start"] <= _start(src) <= e["end"]:
                child.append(_make(_kind(src) or "action", src, parent=enc["id"],
                                  confidence=src.get("confidence", 0.5)))
        for b in boss_evs:
            if e["start"] <= _start(b) <= e["end"]:
                child.append(_make("boss_phase" if _kind(b) == "boss_phase" else
                                  "boss_victory" if _kind(b) == "boss_victory" else "boss_intro",
                                  b, parent=enc["id"], confidence=b.get("confidence", 0.5)))
    if encounters:
        _extend(encounters, digest=digest, words=words,
                activity=[(_start(a), _end(a)) for a in acts], duration=duration, vics=vics)
        for enc in encounters:            # measured after the extension: the whole span is judged
            enc["still"] = round(signalintel.still_fraction(digest, enc["start"], enc["end"]), 3)
    return child, attempts, encounters


def auto_select(encounters, *, cap=4, min_support=0.5, min_span=60.0):
    """The encounters worth rendering automatically, strongest first, capped, then in playing order.

    Two things are preferred over raw length: an encounter that contains a real hit (a weapon impact,
    not a footstep or a menu whoosh) and one that ends in a measured win — a walk across an empty map
    is not a boss video, and half a fight is not a complete one. When nothing is both, it falls back
    to what there is, so a silent or unfinished recording still gets its best encounter rendered.
    """
    ok = []
    for e in encounters or ():
        span = float(e.get("end", 0)) - float(e.get("start", 0))
        sup = float(e.get("support") or 0)
        if not sup:                        # a labelled encounter (OCR/vision) has no structural score yet
            atts = e.get("attempts") or []
            sup = min(1.0, 0.5 * min(1.0, span / 300.0) + 0.35 * min(1.0, len(atts) / 2.0))
        if span >= min_span and sup >= float(min_support):
            ok.append((sup + (0.06 if e.get("won") else 0.0), e))
    if not ok:
        return []
    # What is rendered without asking is a *complete* fight: it has a real hit in it and it ends in a
    # measured win. Anything less is still in the timeline and still has the "Full video" button — it
    # just does not take one of the few automatic slots from a fight that finished.
    complete = [pair for pair in ok if pair[1].get("sound") and pair[1].get("won")]
    pool = complete or [pair for pair in ok if pair[1].get("sound")] or ok
    # a stretch whose picture is mostly still (a map, a menu) is not a boss video, whatever its score
    moving = [pair for pair in pool if float(pair[1].get("still") or 0.0) < STILL_ENCOUNTER]
    if moving:
        pool = moving
    pool.sort(key=lambda pair: (-pair[0], float(pair[1].get("start", 0))))
    picked = [e for _s, e in pool[: max(0, int(cap))]]
    picked.sort(key=lambda e: float(e.get("start", 0)))
    return picked