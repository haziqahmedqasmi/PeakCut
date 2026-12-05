"""Genre analyzer registry."""
from __future__ import annotations

from .battle_royale import BattleRoyale
from .fighting import Fighting
from .generic import Generic
from .open_world import OpenWorld
from .racing import Racing
from .shooter import Shooter
from .soulslike import Soulslike
from .sports import Sports
from .survival_horror import SurvivalHorror

ANALYZERS = {
    "generic": Generic(),
    "soulslike": Soulslike(),
    "battle_royale": BattleRoyale(),
    "open_world": OpenWorld(),
    "shooter": Shooter(),
    "racing": Racing(),
    "sports": Sports(),
    "fighting": Fighting(),
    "survival_horror": SurvivalHorror(),
}


def get(genre: str):
    return ANALYZERS.get(genre) or ANALYZERS["generic"]
