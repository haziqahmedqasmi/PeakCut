"""Fighting games: combos, finishers, rounds, knockouts."""
from __future__ import annotations

from .base import LabelAnalyzer


class Fighting(LabelAnalyzer):
    genre = "fighting"
    LEAD = 3.0
    TAIL = 4.0
    LABELS = {
        "combo": "combo", "counter": "combat", "perfect_round": "perfect_round",
        "special": "combat", "finisher": "finisher", "fatality": "finisher",
        "knockout": "knockout", "round_start": "match_start", "round_win": "victory",
        "match_win": "victory", "defeat": "fail",
    }
