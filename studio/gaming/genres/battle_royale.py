"""Battle royale and competitive survival shooters.

A kill-feed entry is not proof that the player got the kill. Only a feed marked as the player's own, or
an explicit player-kill label, becomes a `kill`; other feed entries stay unverified. Match grouping needs
a start/end/result label; without one, the generic measured events remain as they are.
"""
from __future__ import annotations

from .. import schema
from .base import Analyzer, has, make, norm

OWN = {"kill_feed_self", "own_kill", "player_kill", "you_killed", "elimination_self", "kill_self"}
ANY_KILL = {"kill", "elimination", "knockdown", "squad_wipe", "revive"}
ZONE = {"zone_change", "circle_change", "zone", "circle"}
RESULT = {"match_result", "match_end", "victory", "chicken_dinner", "win", "defeat", "lost"}
START = {"match_start", "drop", "landing", "plane"}


class BattleRoyale(Analyzer):
    genre = "battle_royale"

    def analyze(self, events: list, context: dict):
        events = sorted(events or (), key=lambda e: float(e.get("start", 0)))
        new = []
        match_start = next((e for e in events if has(e, *START)), None)
        result = next((e for e in events if has(e, *RESULT)), None)
        zones = [e for e in events if has(e, *ZONE)]
        encs = []
        if match_start or result or zones:
            anchor_start = match_start or (zones[0] if zones else (events[0] if events else None))
            anchor_end = result or (zones[-1] if zones else (events[-1] if events else None))
            start = float(anchor_start.get("start", 0)) if anchor_start else 0
            end = float(anchor_end.get("end", start)) if anchor_end else start
            enc = schema.new_encounter(
                "Match", genre="battle_royale", confidence=min(0.85, max([float(e.get("confidence", 0.5)) for e in (match_start, result, *zones) if e] or [0.4])),
                start=start, end=end,
                evidence=["match start/end or zone evidence"] if not result else list(result.get("evidence") or ["match result"]),
            )
            encs.append(enc)
            parent = enc["id"]
        else:
            parent = ""
        for ev in events:
            label = norm(ev.get("label") or ev.get("kind"))
            if label in OWN:
                new.append(make("kill", ev, parent=parent, confidence=min(0.9, float(ev.get("confidence", 0.6)))))
            elif label in ("kill_feed", "feed_kill", "elimination_feed"):
                # Unverified: keep it visible for review, but never promote it to the player's kill.
                new.append(make("unknown", ev, parent=parent, confidence=min(0.35, float(ev.get("confidence", 0.3))),
                                label="kill_feed_unverified",
                                evidence=list(ev.get("evidence") or []) + ["feed entry; the player's own kill is not proven"]))
            elif label in ("knockdown", "squad_wipe", "revive"):
                new.append(make("knockdown" if label == "knockdown" else label, ev, parent=parent))
            elif label in ZONE:
                new.append(make("zone_change", ev, parent=parent))
            elif label in RESULT:
                new.append(make("match_end", ev, parent=parent,
                                evidence=list(ev.get("evidence") or []) + ["match result"]))
            elif label in START:
                new.append(make("match_start", ev, parent=parent))
        return new, [], encs
