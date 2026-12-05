"""Survival, horror and strategy: scares, milestones, crafting, puzzles."""
from __future__ import annotations

from .base import LabelAnalyzer


class SurvivalHorror(LabelAnalyzer):
    genre = "survival_horror"
    LEAD = 5.0
    TAIL = 7.0
    LABELS = {
        "scare": "scare", "jump_scare": "scare", "encounter": "combat",
        "survival": "survival", "milestone": "survival", "craft": "craft",
        "build": "build", "puzzle": "puzzle", "solve": "puzzle",
        "discovery": "discovery", "story": "story", "death": "death", "defeat": "fail",
    }
