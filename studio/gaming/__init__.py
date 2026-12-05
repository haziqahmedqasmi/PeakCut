"""Gaming Intelligence, an additive layer on top of PeakCut's existing clipping pipeline.

Public entry points:
    analyze(job, ...)  build/refresh gaming.json from the events the existing pass found
    collections(tl)    independent highlight collections
    correct(job, ...)  record a manual correction
    status(job)        timeline + collections + resource state
"""
from __future__ import annotations

from .engine import analyze, clip_from_event, collections, correct, status
from . import profiles, resources, schema, timeline

__all__ = ["analyze", "clip_from_event", "collections", "correct", "status", "profiles", "resources", "schema", "timeline"]
