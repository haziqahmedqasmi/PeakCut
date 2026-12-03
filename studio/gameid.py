"""Which game is this?

The title is the first and cheapest answer, and studio/games.py already reads it.
This module adds the second answer: what is on the screen. It never decides from
one ambiguous sign, and it distinguishes the pairs that are easy to confuse
(GTA V from GTA VI, BGMI from PUBG, Sekiro from other sword games).

Evidence is kept with the answer, so the dashboard can say why it thinks so, and
the person can correct it. With no evidence the answer is "unknown", which is a
real answer: unknown footage still gets clips, just without a game's tags.

The vision model is optional and arrives as an already-parsed answer (`seen`), so
this file stays free of network code and can be tested exactly.
"""

from __future__ import annotations

import re

from . import games

_WORD = re.compile(r"[^a-z0-9]+")

# what appears on screen, how much it means, and for which game
HUD_HINTS: list[tuple[str, list[tuple[str, int]]]] = [
    ("Grand Theft Auto VI", [("vice city", 3), ("leonida", 3), ("gta vi", 3), ("gta 6", 3),
                             ("jason duval", 2), ("lucia caminos", 2), ("lucia", 1), ("jason", 1)]),
    ("Grand Theft Auto V", [("los santos", 3), ("franklin", 2), ("michael de santa", 3), ("trevor", 2),
                            ("mission passed", 2), ("wasted", 1), ("busted", 1), ("lester", 2)]),
    ("Sekiro: Shadows Die Twice", [("deathblow", 3), ("deflection", 3), ("mikiri counter", 3),
                                    ("posture", 2), ("shinobi execution", 3), ("sekiro", 3)]),
    ("Black Myth Wukong", [("wukong", 3), ("yaoguai", 2), ("staff stance", 2), ("erlang", 2),
                           ("black myth", 3)]),
    ("Phantom Blade Zero", [("phantom blade", 4), ("phantom blade zero", 4)]),
    ("BGMI", [("bgmi", 4), ("battlegrounds mobile india", 4), ("chicken dinner", 2)]),
    ("PUBG", [("playerunknown", 3), ("chicken dinner", 1), ("pubg", 2), ("erangel", 1), ("livik", 1)]),
]

# words that make a version specific when the title only says "GTA"
_GTA_V = ("los santos", "franklin", "michael", "trevor", "gta online", "gta 5", "gta v")
_GTA_VI = ("vice city", "leonida", "gta 6", "gta vi", "jason", "lucia")


def _norm(text) -> str:
    return _WORD.sub(" ", str(text or "").lower()).strip()


def known(name) -> str | None:
    """The proper name of a game PeakCut knows, from any spelling of it, or None."""
    g = _norm(name)
    if not g:
        return None
    for proper, aliases, _tags in games.GAMES:
        if g == _norm(proper) or g in {_norm(a) for a in aliases}:
            return proper
    return None


def clean_name(value, limit: int = 60) -> str:
    """A game name typed by a person: readable, one line, and never empty spaces."""
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or "")).strip()
    return re.sub(r"\s{2,}", " ", text)[:limit]


def names() -> list[str]:
    return [proper for proper, _a, _t in games.GAMES]


def _title_answer(title, filename, creator_game) -> tuple[str | None, float, str]:
    if creator_game:
        named = known(creator_game) or games.name_of(creator_game)
        if named:
            return named, 0.99, "set on the streamer"
    named, _tags = games.detect(title, filename)
    if named:
        return named, 0.80, "named in the title"
    return None, 0.0, ""


def _hud_answer(hud_text) -> tuple[str | None, float, list[str]]:
    text = _norm(hud_text)
    if not text:
        return None, 0.0, []
    best, best_score, best_hits = None, 0, []
    for proper, hints in HUD_HINTS:
        hits = [phrase for phrase, weight in hints if _norm(phrase) and re.search(
            r"(?:^| )" + re.escape(_norm(phrase)) + r"(?: |$)", text)]
        score = sum(weight for phrase, weight in hints if phrase in hits)
        if score > best_score:
            best, best_score, best_hits = proper, score, hits
    if not best:
        return None, 0.0, []
    return best, min(0.85, 0.45 + 0.10 * best_score), [f"saw “{h}” on screen" for h in best_hits[:2]]


def _version(title, hud_text, vision_name, vision_evidence) -> str | None:
    """GTA without a version: use anything that names one; otherwise the versionless name."""
    hay = _norm(" ".join(str(x or "") for x in (title, hud_text, vision_evidence)))
    if any(_norm(w) in hay for w in _GTA_VI):
        return "Grand Theft Auto VI"
    if any(_norm(w) in hay for w in _GTA_V):
        return "Grand Theft Auto V"
    if _norm(vision_name).startswith("grand theft auto"):
        return "Grand Theft Auto"
    return "Grand Theft Auto"


def _vision_answer(seen) -> tuple[str | None, float, list[str]]:
    """What the optional vision pass said, checked against the games PeakCut knows."""
    if not isinstance(seen, dict):
        return None, 0.0, []
    named = known(seen.get("game")) or known(seen.get("name"))
    if not named:
        return None, 0.0, []
    try:
        conf = float(seen.get("confidence", 0.0))
    except (TypeError, ValueError):
        conf = 0.0
    conf = max(0.0, min(1.0, conf)) * 0.95
    evidence = [str(x)[:120] for x in (seen.get("evidence") or []) if str(x).strip()][:3]
    return named, conf, evidence or ["the model recognised the game"]


def identify(title="", filename="", creator_game="", chosen_game="", hud_text="", seen=None) -> dict:
    """The game, how sure we are, why, and which kind of sign decided it.

    `chosen_game` is the game the person typed for this video: it wins over every guess, even when it is a
    game PeakCut does not know yet (its own words still become the title and the tag).
    `seen` is an already-parsed vision answer: {"game", "confidence", "evidence"}.
    Returns {'name', 'confidence', 'evidence', 'source'}; name is None when unknown."""
    if chosen_game:
        named = known(chosen_game) or clean_name(chosen_game)
        if named:
            return {"name": named[:60], "confidence": 1.0, "evidence": ["set for this video"], "source": "video"}
    title_name, title_conf, title_why = _title_answer(title, filename, creator_game)
    hud_name, hud_conf, hud_why = _hud_answer(hud_text)
    vis_name, vis_conf, vis_why = _vision_answer(seen)
    candidates = [
        (title_name, title_conf, [title_why] if title_why else [], "creator" if creator_game else "title"),
        (hud_name, hud_conf, hud_why, "hud"),
        (vis_name, vis_conf, vis_why, "vision"),
    ]
    candidates = [c for c in candidates if c[0]]
    if not candidates:
        return {"name": None, "confidence": 0.0, "evidence": [], "source": "unknown"}
    candidates.sort(key=lambda c: (-c[1], {"creator": 0, "title": 1, "vision": 2, "hud": 3}[c[3]]))
    name, conf, why, source = candidates[0]
    # A versionless GTA answer is made as specific as the evidence allows.
    if _norm(name) == "grand theft auto":
        better = _version(title, hud_text, vis_name, " ".join(vis_why))
        if better and better != name:
            name = better
            conf = max(conf, 0.6 if better != "Grand Theft Auto" else 0.5)
    # When two strong answers disagree, say so instead of hiding it.
    for other, other_conf, other_why, other_src in candidates[1:]:
        if other != name and other_conf >= 0.7:
            why = list(why) + [f"but {other_src} evidence points to {other}"]
            conf = max(0.0, conf - 0.1)
            break
    return {"name": name, "confidence": round(min(0.99, conf), 2),
            "evidence": [w for w in why if w][:4], "source": source}


def same(a, b) -> bool:
    """Two names are the same game, allowing 'GTA V' and 'Grand Theft Auto V'."""
    na, nb = known(a), known(b)
    return bool(na and nb and na == nb)
