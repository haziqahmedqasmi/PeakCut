"""Generic gameplay: no game-specific claim; the shared measured events are the result."""
from __future__ import annotations

from .base import Analyzer


class Generic(Analyzer):
    genre = "generic"

    def analyze(self, events: list, context: dict):
        return [], [], []
