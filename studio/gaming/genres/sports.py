"""Sports: goals, saves, comebacks, match-winning moments."""
from __future__ import annotations

from .base import LabelAnalyzer


class Sports(LabelAnalyzer):
    genre = "sports"
    LEAD = 5.0
    TAIL = 6.0
    LABELS = {
        "goal": "goal", "score": "goal", "assist": "assist", "save": "save",
        "penalty": "penalty", "comeback": "comeback", "six": "goal", "boundary": "goal",
        "knockout": "knockout", "victory": "victory", "win": "victory", "defeat": "fail",
    }
