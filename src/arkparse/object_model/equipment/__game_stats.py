"""The game's own numbers behind equipment stats, read from the item classes (DevKit, 2026-12-22).

``assets/equipment_stats.json`` holds per item class and ``ItemStatValues`` index ``[base, scale]``:
``ItemStatInfos[i].InitialValueConstant`` and ``RandomizerRangeMultiplier * StateModifierScale``. What a player sees is

    shown = base * (1 + scale * raw)          (weapon damage: 100 % instead of a base)

so an item with raw 0 (a plain, just crafted one) shows its base.
"""
import json
from functools import lru_cache
from pathlib import Path
from typing import Dict, Optional, Tuple

_FILE = Path(__file__).resolve().parents[2] / "assets" / "equipment_stats.json"


@lru_cache(maxsize=1)
def _table() -> Dict[str, Dict[str, Tuple[float, float]]]:
    with open(_FILE, encoding="utf-8") as fh:
        return json.load(fh)


def game_base(bp: Optional[str], index: int) -> Optional[float]:
    """The value of a plain item, or None when the class isn't in the table or doesn't use the stat."""
    row = _table().get(bp or "", {}).get(str(index))
    return None if row is None else row[0]


def game_scale(bp: Optional[str], index: int) -> Optional[float]:
    """Gain per raw point, as a fraction of the base."""
    row = _table().get(bp or "", {}).get(str(index))
    return None if row is None else row[1]


def raw_value(shown: float, base: float, scale: float) -> int:
    """The raw stat behind a shown value (0 when the item can't have more or less than its base)."""
    if not base or not scale:
        return 0
    return max(0, int(round((shown / base - 1) / scale)))
