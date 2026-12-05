"""Competitive shooters: kills, objectives, clutch rounds.

Only explicit labels become these events. A measured burst stays `combat` from the shared pass.
"""
from __future__ import annotations

from .base import LabelAnalyzer


class Shooter(LabelAnalyzer):
    genre = "shooter"
    LEAD = 3.0
    TAIL = 4.0
    LABELS = {
        "kill": "kill", "elimination": "kill", "headshot": "kill", "assist": "kill",
        "knockdown": "knockdown", "multi_kill": "kill", "team_wipe": "squad_wipe",
        "objective": "mission", "capture": "mission", "plant": "mission", "defuse": "mission",
        "clutch": "victory", "round_win": "victory", "match_win": "victory",
        "death": "death", "defeat": "fail",
    }
