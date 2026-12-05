"""Racing: overtakes, drifts, crashes, finishes."""
from __future__ import annotations

from .base import LabelAnalyzer


class Racing(LabelAnalyzer):
    genre = "racing"
    LEAD = 4.0
    TAIL = 5.0
    LABELS = {
        "overtake": "overtake", "pass": "overtake", "drift": "drift", "jump": "jump",
        "crash": "crash", "collision": "crash", "finish": "finish", "photo_finish": "finish",
        "lap_record": "lap", "victory": "victory", "win": "victory", "defeat": "fail",
    }
