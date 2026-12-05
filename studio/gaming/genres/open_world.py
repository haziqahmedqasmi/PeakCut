"""Open-world, story and exploration moments.

Slow exploration is not automatically a highlight. This module only acts on explicit labels — mission,
discovery, cutscene, story, choice — and gives them enough lead-in and tail so the moment is not cut
in the middle of a line, a reveal or a transition.
"""
from __future__ import annotations

from .base import LabelAnalyzer


class OpenWorld(LabelAnalyzer):
    genre = "open_world"
    LEAD = 6.0
    TAIL = 8.0
    LABELS = {
        "mission": "mission", "mission_start": "mission", "quest": "mission",
        "mission_complete": "mission_complete", "quest_complete": "mission_complete",
        "discovery": "discovery", "found": "discovery", "rare_item": "discovery",
        "cutscene": "cutscene", "cinematic": "cutscene",
        "story": "story", "story_beat": "story", "dialogue": "story",
        "choice": "choice", "decision": "choice",
        "chase": "chase", "police_chase": "chase",
    }
