"""Profile selection: game first, genre fallback, generic last.

The result is deliberately explicit about confidence and evidence. A game typed by the person wins; a
title match is strong; a genre chosen by hand wins over an unknown game; otherwise the generic profile
is used. No profile is ever presented as "supported" just because it exists.
"""
from __future__ import annotations

import re

from . import profiles_data
from .. import gameid, games

_WORD = re.compile(r"[^a-z0-9]+")


def _n(text) -> str:
    return _WORD.sub(" ", str(text or "").lower()).strip()


def _genre(key: str) -> dict:
    data = profiles_data.GENRES.get(key) or profiles_data.GENRES["generic"]
    return {"genre": key if key in profiles_data.GENRES else "generic", **data}


def genre_for_game(name: str) -> str:
    want = _n(gameid.known(name) or games.name_of(name) or name)
    if not want:
        return ""
    for proper, aliases, genre in profiles_data.GAMES:
        names = {_n(proper)} | {_n(a) for a in aliases}
        if want in names:
            return genre
    # a title such as "Elden Ring launch stream" is matched by the same word-boundary rule games.py uses
    for proper, aliases, genre in profiles_data.GAMES:
        for alias in [proper, *aliases]:
            a = _n(alias)
            if a and re.search(r"(?:^| )" + re.escape(a) + r"(?: |$)", want):
                return genre
    return ""


def game_record(name: str) -> dict | None:
    want = _n(gameid.known(name) or games.name_of(name) or name)
    if not want:
        return None
    for proper, aliases, genre in profiles_data.GAMES:
        if want in ({_n(proper)} | {_n(a) for a in aliases}):
            return {"name": proper, "genre": genre, "aliases": list(aliases)}
    return None


def select(game: str = "", genre: str = "", title: str = "", filename: str = "") -> dict:
    """Return {game, genre, profile, confidence, evidence, kinds, lead, tail, notes}."""
    game = str(game or "").strip()[:80]
    genre = str(genre or "").strip().lower()
    evidence = []
    conf = 0.0
    if genre in profiles_data.GENRES:
        profile = _genre(genre)
        evidence.append("genre chosen by hand")
        conf = 1.0
        return {**profile, "game": game, "profile": genre, "confidence": conf, "evidence": evidence}
    if game:
        rec = game_record(game)
        if rec:
            profile = _genre(rec["genre"])
            evidence.append("game named by hand")
            return {**profile, "game": rec["name"], "profile": rec["genre"], "confidence": 1.0, "evidence": evidence}
        # An unknown game still has a name; it gets the generic profile, not an invented genre.
        return {**_genre("generic"), "game": game, "profile": "generic", "confidence": 0.5,
                "evidence": ["game named by hand; no genre profile is known"]}
    name, tags = games.detect(title, filename)
    if name:
        rec = game_record(name)
        if rec:
            profile = _genre(rec["genre"])
            evidence.append("game named in the title")
            return {**profile, "game": rec["name"], "profile": rec["genre"], "confidence": 0.8,
                    "evidence": evidence, "tags": list(tags)}
        return {**_genre("generic"), "game": name, "profile": "generic", "confidence": 0.6,
                "evidence": ["game named in the title; no genre profile is known"], "tags": list(tags)}
    return {**_genre("generic"), "game": "", "profile": "generic", "confidence": 0.0,
            "evidence": ["no game evidence"]}


def all_genres() -> list:
    return [{"key": k, **v} for k, v in profiles_data.GENRES.items()]


def all_games() -> list:
    return [{"name": n, "genre": g} for n, _a, g in profiles_data.GAMES]
