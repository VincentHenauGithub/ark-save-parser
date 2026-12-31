"""Which engrams a boss unlocks for who beats it, per difficulty.

``assets/boss_engrams.json`` comes from the game's files (tools/devkit_extract/boss_engrams.py). Engrams are named by the class of their
item, as a player's unlocked list has them. What an arena with several bosses gives on top isn't in it.
"""
import json
from functools import lru_cache
from importlib.resources import files
from typing import Dict, List, Tuple

DIFFICULTIES = ("Gamma", "Beta", "Alpha")


@lru_cache(maxsize=1)
def boss_engrams() -> Dict[str, Dict[str, List[str]]]:
    """``{boss: {difficulty: [item class]}}``; a difficulty that gives nothing is left out."""
    return json.loads((files("arkparse.assets") / "boss_engrams.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _bosses() -> Dict[str, Tuple[Tuple[str, str], ...]]:
    out: Dict[str, list] = {}
    for boss, sets in boss_engrams().items():
        for cls in dict.fromkeys(c for got in sets.values() for c in got):
            out.setdefault(cls, []).append((boss, next(d for d in DIFFICULTIES if cls in sets.get(d, ()))))
    return {cls: tuple(got) for cls, got in out.items()}


def bosses_of(engram: str) -> Tuple[Tuple[str, str], ...]:
    """The bosses that unlock this engram (an item class such as ``PrimalItemArmor_TekBoots_C``), each with the easiest difficulty that does."""
    return _bosses().get(engram, ())
