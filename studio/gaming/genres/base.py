"""The small interface every genre module implements.

An analyzer receives measured events and may add game-specific events, attempts or encounters. It must
never invent evidence: if the labels it needs are absent, it returns nothing. The engine handles storage,
dedupe and profile selection.
"""
from __future__ import annotations

from .. import schema


def norm(value) -> str:
    return str(value or "").strip().lower().replace("-", "_").replace(" ", "_")


def label_of(event: dict) -> str:
    return norm(event.get("label") or event.get("kind") or "")


def has(event: dict, *labels) -> bool:
    return label_of(event) in {norm(x) for x in labels}


def make(kind: str, event: dict, *, start=None, end=None, confidence=None, evidence=None, **extra) -> dict:
    return schema.new_event(
        kind,
        float(event.get("start", 0) if start is None else start),
        float(event.get("end", 0) if end is None else end),
        peak=event.get("peak"),
        score=event.get("score", 50),
        confidence=float(event.get("confidence", 0.5) if confidence is None else confidence),
        source=str(event.get("source") or "inferred"),
        method=str(event.get("method") or f"analyzer:{kind}"),
        evidence=list(evidence or event.get("evidence") or []),
        **extra,
    )


class Analyzer:
    genre = "generic"

    def analyze(self, events: list, context: dict):
        """Return (new_events, attempts, encounters)."""
        return [], [], []


class LabelAnalyzer(Analyzer):
    """A genre module that maps explicit labels (OCR/vision/manual) to event kinds.

    It adds context around a labelled moment but does not create a label from measured motion. That keeps
    an unvalidated module honest: it can only act on evidence another pass produced.
    """

    LABELS: dict = {}
    LEAD = 4.0
    TAIL = 5.0

    def analyze(self, events: list, context: dict):
        out = []
        for ev in events or ():
            kind = self.LABELS.get(label_of(ev))
            if not kind:
                continue
            start = max(0.0, float(ev.get("start", 0)) - self.LEAD)
            end = float(ev.get("end", 0)) + self.TAIL
            out.append(make(kind, ev, start=start, end=end,
                            confidence=min(0.9, float(ev.get("confidence", 0.5)))))
        return out, [], []
