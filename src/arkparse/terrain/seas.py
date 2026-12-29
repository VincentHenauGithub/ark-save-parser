"""
The open seas of the maps: how high each one stands and where it is.

Most maps have one sea at one height, everywhere (``SEA_LEVEL``). Two don't (``seas.json``, cm):
- The Center: the upper sea ends at the world edge and falls into lakes and a second sea 1.5 km lower. Each sea has its
  areas as [outer ring, hole, ...] of [x, y]. Traced in the scan by ``scripts/tools/terrain_seas.py``.
- Genesis: the ocean world lies above the other biomes, so its sea counts only from a height on (``above``).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

#: Sea surface (cm) of maps with one sea; from the top of the water plane actor in the DevKit.
SEA_LEVEL: Dict[str, float] = {"astraeos": -14460, "theisland": -14460, "ragnarok": -14465,
                               "valguero": -14460, "thecenter": -14341}


@dataclass(frozen=True)
class Sea:
    """A sea at height z (cm). Without areas it is everywhere; `above`: only for points from this height on."""
    z: float
    areas: Tuple = ()
    above: Optional[float] = None

    @cached_property
    def _edges(self) -> np.ndarray:
        """Every edge that can be crossed, as rows (xa, ya, xb, yb)."""
        rings = [np.asarray(ring, float) for area in self.areas for ring in area]
        e = np.concatenate([np.hstack([r, np.roll(r, -1, axis=0)]) for r in rings])
        return e[e[:, 1] != e[:, 3]]

    def covers(self, x, y) -> np.ndarray:
        """Whether the sea reaches over (x, y), dry land in it included; x and y may be arrays."""
        x, y = np.broadcast_arrays(np.asarray(x, float), np.asarray(y, float))
        if not self.areas:
            return np.ones(x.shape, bool)
        xa, ya, xb, yb = self._edges.T                       # crossings of a line to the right: odd is inside, holes too
        if x.ndim == 0:
            return np.count_nonzero(((ya > y) != (yb > y)) & (x < (xb - xa) * (y - ya) / (yb - ya) + xa)) % 2 == 1
        inside = np.zeros(x.shape, bool)
        for xa, ya, xb, yb in self._edges:
            inside ^= ((ya > y) != (yb > y)) & (x < (xb - xa) * (y - ya) / (yb - ya) + xa)
        return inside

    def at(self, x: float, y: float, z: Optional[float]) -> bool:
        """Whether this is the sea at (x, y) for something at height z."""
        if self.above is not None and (z is None or z < self.above):
            return False
        return not self.areas or bool(self.covers(x, y))

    def as_dict(self) -> dict:
        d = {"z": self.z}
        if self.areas:
            d["areas"] = [[[list(p) for p in ring] for ring in area] for area in self.areas]
        if self.above is not None:
            d["above"] = self.above
        return d


def read_seas(rows: List[dict]) -> Tuple[Sea, ...]:
    """Seas from dicts as ``Sea.as_dict`` makes them."""
    return tuple(Sea(r["z"], tuple(r.get("areas") or ()), r.get("above")) for r in rows)


@lru_cache(maxsize=1)
def _own() -> dict:
    return json.loads(Path(__file__).with_name("seas.json").read_text())


@lru_cache(maxsize=None)
def seas_of(name: str) -> Tuple[Sea, ...]:
    """The seas of a map by its scan name (``thecenter``); empty for a map without an open sea."""
    rows = _own().get(name)
    if rows is not None:
        return read_seas(rows)
    return (Sea(SEA_LEVEL[name]),) if name in SEA_LEVEL else ()


def sea_z(seas: Tuple[Sea, ...], x: float, y: float, z: Optional[float] = None) -> Optional[float]:
    """Height of the sea over or under (x, y), for something at height z; None where there is none."""
    return max((s.z for s in seas if s.at(x, y, z)), default=None)
