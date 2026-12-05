"""Soulslike boss encounters, attempts, phases and the honest measured fallback.

This module is deliberately conservative. It does not call a burst a boss, and it does not assume that a
death ends an attempt. Attempt boundaries are created only when a death is followed by a respawn, a boss
reset or a new boss introduction. Without those markers it keeps one encounter flagged for review and
creates no attempt count.

When no boss/death/respawn labels exist at all (no OCR, no vision), `_measured` still recognises a
*structure* on a soulslike profile: sustained fights separated by screens that faded to black, ending in
a measured results screen. That produces a clearly-flagged "Boss encounter (review)" with low
confidence — never a claim. Individual near-death tints and screen fades are kept as child events.
"""
from __future__ import annotations

from .. import encounters as enc_tools
from .. import schema
from .base import Analyzer, has, make

DEATH = {"death", "you_died", "player_death"}
RESET = {"respawn", "boss_reset", "retry", "checkpoint"}
BOSS = {"boss_intro", "boss_health", "boss_phase", "phase_transition", "phase", "boss_victory"}
VICTORY = {"boss_victory", "boss_defeated", "victory"}
COMBAT = {"combat", "impact", "explosion"}   # measured bursts the picture pass can see without any label


def _phase_no(ev: dict, n: int) -> int:
    for key in ("phase", "phase_no", "phase_number"):
        try:
            v = int(ev.get(key))
            if v > 0:
                return v
        except (TypeError, ValueError):
            pass
    return n


class Soulslike(Analyzer):
    genre = "soulslike"

    def analyze(self, events: list, context: dict):
        events = sorted(events or (), key=lambda e: float(e.get("start", 0)))
        boss = [e for e in events if has(e, *BOSS) or str(e.get("kind", "")) in ("boss_intro", "boss_phase", "boss_victory")]
        if not boss:
            return self._measured(events, context or {})
        deaths = [e for e in events if has(e, *DEATH) or e.get("kind") == "death"]
        resets = [e for e in events if has(e, *RESET) or e.get("kind") in ("respawn", "boss_reset")]
        victories = [e for e in events if has(e, *VICTORY) or e.get("kind") in ("boss_victory", "victory")]
        name = next((str(e.get("boss") or "").strip() for e in boss if e.get("boss")), "") or "Boss encounter"
        phases = []
        phase_points = []
        for n, ev in enumerate([e for e in events if has(e, "boss_phase", "phase_transition", "phase") or e.get("kind") == "boss_phase"], 1):
            p = _phase_no(ev, n)
            if p not in phases:
                phases.append(p)
            phase_points.append((p, float(ev.get("start", 0))))
        phases.sort()

        attempts = []
        start = float(boss[0].get("start", 0))
        for death in deaths:
            after = next((r for r in resets if float(r.get("start", 0)) > float(death.get("end", 0))
                          and float(r.get("start", 0)) - float(death.get("end", 0)) <= 180), None)
            if after is None:
                continue                       # no reliable boundary: do not invent an attempt
            victory = next((v for v in victories if start <= float(v.get("start", 0)) <= float(after.get("start", 0))), None)
            highest = max([p for p, at in phase_points if start <= at <= float(after.get("start", 0))] or [0])
            conf = min(float(death.get("confidence", 0.5)), float(after.get("confidence", 0.5)))
            attempts.append(schema.new_attempt(
                len(attempts) + 1, start, float(after.get("start", 0)),
                outcome="victory" if victory else "failed", highest_phase=highest,
                death=float(death.get("end", 0)), confidence=conf,
                evidence=list(death.get("evidence") or []) + list(after.get("evidence") or []),
                events=[death.get("id"), after.get("id")],
            ))
            start = float(after.get("start", 0))
        final = next((v for v in victories if float(v.get("start", 0)) >= start), None)
        if final and (not attempts or float(final.get("start", 0)) >= attempts[-1]["start"]):
            attempts.append(schema.new_attempt(
                len(attempts) + 1, start, float(final.get("end", final.get("start", start))),
                outcome="victory", highest_phase=max(phases or [0]), confidence=float(final.get("confidence", 0.5)),
                evidence=list(final.get("evidence") or ["boss victory"]), events=[final.get("id")],
            ))
        conf = min([float(e.get("confidence", 0.5)) for e in boss] or [0.5])
        if not attempts:
            conf = min(conf, 0.4)
        enc = schema.new_encounter(
            name, genre="soulslike", attempts=[a["id"] for a in attempts], phases=phases,
            confidence=conf, start=float(boss[0].get("start", 0)),
            end=max(float(e.get("end", 0)) for e in boss + victories),
            evidence=(list(boss[0].get("evidence") or []) + (["attempt boundaries are not reliable; review needed"] if not attempts else [])),
        )
        # The labels give the fight; the picture and the transcript still give its introduction and
        # its aftermath, so the full video does not start on the boss's first swing.
        try:
            enc_tools._extend([enc],
                              digest=(context or {}).get("digest"),
                              words=(context or {}).get("words") or [],
                              activity=[(float(e.get("start", 0)), float(e.get("end", 0))) for e in events],
                              duration=float((context or {}).get("duration") or 0) or enc["end"] + 1.0)
        except Exception:  # noqa: BLE001 - an extension must never lose a labelled encounter
            pass
        enc["support"] = round(min(1.0, 0.5 * min(1.0, (enc["end"] - enc["start"]) / 300.0)
                                  + 0.35 * min(1.0, len(attempts) / 2.0)
                                  + (0.15 if (attempts and attempts[-1]["outcome"] == "victory") else 0.0)), 3)
        enc["method"] = "labels"
        enc["needs_review"] = bool(conf < 0.55 or not attempts)
        new = []
        for ev in boss:
            kind = "boss_phase" if has(ev, "boss_phase", "phase_transition", "phase") else (
                "boss_victory" if has(ev, "boss_victory", "boss_defeated") else
                "boss_intro" if has(ev, "boss_intro") else "")
            if kind:
                new.append(make(kind, ev, parent=enc["id"], confidence=ev.get("confidence", 0.5)))
        for ev in deaths + resets:
            kind = "death" if (has(ev, *DEATH) or ev.get("kind") == "death") else "respawn"
            new.append(make(kind, ev, parent=enc["id"]))
        return new, attempts, [enc]

    def _measured(self, events: list, context: dict):
        """A soulslike profile with no boss/death/respawn labels: group the measured structure only.

        The grouping (`gaming/encounters.py`) builds bounded encounters from sustained fights, pauses,
        screen fades, measured victories and (when nothing better exists) resumed-fight pauses. Each is
        clearly flagged for review; a lone burst is never promoted to a boss encounter.
        """
        genre = str((context.get("profile") or {}).get("genre") or "")
        if genre != "soulslike":
            return [], [], []
        dur = float((context.get("job") or {}).get("duration") or 0)
        return enc_tools.build(events, dur, genre="soulslike",
                               digest=context.get("digest"), words=context.get("words") or [])
