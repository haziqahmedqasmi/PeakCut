"""Turn OCR text into a few grounded HUD labels.

This is intentionally a small, auditable list of phrases that game HUDs actually show. It does not
guess from a single word when the phrase is ambiguous, and every label keeps the OCR text as evidence.
A generic "VICTORY" becomes a generic victory; only "GREAT ENEMY FELLED" becomes a boss victory.
"""
from __future__ import annotations

import re

# (pattern, kind, label, confidence, phases?) — patterns are matched against normalised upper-case text.
RULES = [
    (r"\bYOU (HAVE )?DIED\b", "death", "death", 0.85, None),
    (r"\bDEATH\b", "death", "death", 0.6, None),
    (r"\bRESPAWN\b|\bCHECKPOINT\b|\bBONFIRE\b", "respawn", "respawn", 0.7, None),
    (r"\bGREAT ENEMY FELLED\b|\bENEMY FELLED\b|\bBOSS DEFEATED\b|\bVICTORY ACHIEVED\b", "boss_victory", "boss_victory", 0.9, None),
    (r"\bPHASE\s*([23])\b|\b(?:SECOND|THIRD)\s+PHASE\b", "boss_phase", "boss_phase", 0.6, "phase"),
    (r"\bCHICKEN DINNER\b|\bWINNER WINNER\b|\bMATCH COMPLETE\b|\bMATCH WON\b", "match_end", "match_end", 0.85, None),
    (r"\bDEFEAT\b|\bYOU LOSE\b|\bMATCH LOST\b", "match_end", "defeat", 0.75, None),
    (r"\bMISSION PASSED\b|\bMISSION COMPLETE\b|\bQUEST COMPLETE\b|\bQUEST PASSED\b", "mission_complete", "mission_complete", 0.85, None),
    (r"\bITEM ACQUIRED\b|\bNEW AREA\b|\bAREA DISCOVERED\b|\bDISCOVERY\b", "discovery", "discovery", 0.7, None),
    (r"\bYOU KILLED\b|\bYOU ELIMINATED\b|\bELIMINATED BY YOU\b", "kill", "kill_self", 0.8, None),
    (r"\bKNOCKED OUT\b|\bKNOCKDOWN\b", "knockdown", "knockdown", 0.7, None),
    (r"\bSQUAD (WIPED|ELIMINATED)\b", "squad_wipe", "squad_wipe", 0.8, None),
    (r"\bZONE (SHRINKING|CLOSING)\b|\bCIRCLE (SHRINKING|CLOSING)\b", "zone_change", "zone_change", 0.7, None),
    (r"\bFATALITY\b|\bFINISHER\b", "finisher", "finisher", 0.8, None),
    (r"\bPERFECT\b", "perfect_round", "perfect_round", 0.55, None),
    (r"\bVICTORY\b|\bYOU WIN\b|\bWINNER\b", "victory", "victory", 0.65, None),
]

_CTRL = re.compile(r"[\x00-\x1f\x7f]+")


def _text(block) -> str:
    return " ".join(_CTRL.sub(" ", str((block or {}).get("text", ""))).split()).upper()


def labels(blocks) -> list[dict]:
    """Match phrases; returns label records with the OCR text and confidence."""
    out = []
    for block in blocks or ():
        text = _text(block)
        if not text:
            continue
        for pattern, kind, label, conf, phase_kind in RULES:
            m = re.search(pattern, text)
            if not m:
                continue
            rec = {"kind": kind, "label": label, "confidence": float(block.get("confidence", conf) or conf),
                   "text": str(block.get("text", ""))[:200], "t": block.get("t"),
                   "region": block.get("region"), "method": "ocr.hud"}
            if phase_kind == "phase":
                try:
                    rec["phase"] = int(m.group(1)) if m.groups() and m.group(1) else (3 if "THIRD" in text else 2)
                except (TypeError, ValueError):
                    rec["phase"] = 2
            out.append(rec)
            break
    return out


def attach(events: list, blocks, *, genre: str = "", window: float = 3.0) -> list:
    """Create label events at their OCR time. Existing measured events are never overwritten."""
    from .. import schema
    out = []
    for rec in labels(blocks):
        t = rec.get("t")
        if t is None:
            continue
        try:
            t = float(t)
        except (TypeError, ValueError):
            continue
        # A label belongs to the moment it was seen; it does not claim the whole encounter.
        kind = rec["kind"]
        if genre == "battle_royale" and kind == "victory":
            kind = "match_end"
        ev = schema.new_event(
            kind, max(0.0, t - 1.0), t + 2.0, peak=t, score=70 if kind in
            ("boss_victory", "match_end", "mission_complete") else 60,
            confidence=rec["confidence"], source="ocr", method=rec.get("method", "ocr.hud"),
            evidence=[f"OCR: {rec.get('text', '')}"], label=rec.get("label", kind),
        )
        if rec.get("phase"):
            ev["phase"] = rec["phase"]
        out.append(ev)
    return out
