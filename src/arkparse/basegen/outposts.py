"""Outposts: turret towers standing on their own round a main base, joined to it by nothing but
the power they share.

They push the turrets' reach out (a raider has to get past or soak them before parking next to the
base), give fire from behind on anyone at the main base's walls, and stay up when the main base's
generators go (from the tiers with spare generators on, each tower has its own inside).

`plan_outposts` picks how many, how wide and in which arrangement from the genome (`outposts`,
`standoff`) and the tier; `add_outposts` finds each a place (clear of the main base, inside the spot,
on ground that isn't too steep), builds it on its own plinth at its own ground height and merges it
into the main base's layout. Everything stays on the main base's 300 uu grid, so the raid simulation
reads the towers like the rest.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple

from .arch import Cell, Massing, Style, _connected, _corners, build_massing, dress, footprint
from .build import CELL, LEVEL, Layout, _spot_key, keep_only, prune
from .genome import Genome, stacked_crowns
from .geometry import Frame

Ground = Callable[[float, float], Optional[float]]

LEAST_GAP = 2            # empty cells between a tower and the main base, at least
SMALLEST_CORE = 5        # cells across the main base keeps when it makes room for towers
MOST_SLOPE = 450.0       # ground under one tower may differ this much
MOST_DROP = 1500.0       # a tower's ground may be this much above or below the base's

# How a tower looks: one form for all towers of a base, mostly.
FORMS: Dict[str, Style] = {
    "column": Style("column", {}, {}, {"crown": 1.0, "battlements": 0.7}, windows=0.15),
    "skeleton": Style("skeleton", {}, {}, {"crown": 1.0, "spires": 0.6}, windows=0.0, solid=False),
    "gunrack": Style("gunrack", {}, {}, {"crown": 1.0, "ledges": 1.0, "balconies": 1.0}, windows=0.1),
    "pylon": Style("pylon", {}, {}, {"crown": 0.6, "pylons": 1.0, "railings": 0.5}, windows=0.2),
}
ARRANGEMENTS = ("corners", "sides", "ring", "gate", "scatter")


@dataclass
class OutpostPlan:
    count: int
    width: int               # cells across
    form: str
    arrangement: str
    standoff: int            # cells wanted between a tower and the main base
    mixed: bool = False      # every tower its own form and height


@dataclass
class Outpost:
    """One tower in the main layout: its keys there."""
    keystone: int
    cell: Cell
    keys: Set[int] = field(default_factory=set)
    floors: List[int] = field(default_factory=list)   # the ground room's floors (for a generator)


def plan_outposts(g: Genome, count: Tuple[int, int], most_width: int, rng: random.Random) -> Optional[OutpostPlan]:
    """The towers a genome asks for, or None. Below an `outposts` of 0.25 never, from 0.55 always."""
    if count[1] <= 0 or rng.random() >= (g.outposts - 0.25) / 0.3:
        return None
    lo, hi = count
    n = min(hi, lo + round((hi - lo) * min(1.0, max(0.0, g.outposts + rng.uniform(-0.35, 0.35)))))
    arrangement = rng.choice(ARRANGEMENTS[:4] if g.symmetry > 0.5 else ARRANGEMENTS)
    if arrangement in ("corners", "sides"):
        n = 4 if hi >= 4 and n > 2 else 2
    elif arrangement == "gate":
        n = 2
    form = "skeleton" if g.solidity < 0.35 else rng.choice(sorted(FORMS))
    return OutpostPlan(n, rng.randint(1, max(1, most_width)), form, arrangement,
                       LEAST_GAP + 1 + round(g.standoff * 6), mixed=g.symmetry < 0.5 and rng.random() < 0.5)


def room_for(spot_cells: float, cells: int, width: int) -> Optional[int]:
    """How many cells across the main base may be so towers of `width` fit round it in a spot
    `spot_cells` across: at most `cells`, None when it would shrink to less than 70%."""
    left = int(spot_cells - 2 * (width + LEAST_GAP))
    least = max(min(SMALLEST_CORE, cells), math.ceil(0.7 * cells))
    return min(cells, left) if left >= least else None


def _angles(p: OutpostPlan, rng: random.Random) -> List[float]:
    """Directions (degrees, 0 = the base's front) of the towers."""
    if p.arrangement == "corners":
        return [45.0, 225.0] if p.count == 2 else [45.0, 135.0, 225.0, 315.0]
    if p.arrangement == "sides":
        return [90.0, 270.0] if p.count == 2 else [0.0, 90.0, 180.0, 270.0]
    if p.arrangement == "gate":          # either side of the front entrance
        return [32.0, -32.0]
    start = rng.uniform(0, 360)
    if p.arrangement == "ring":
        return [start + 360.0 * i / p.count for i in range(p.count)]
    return [start + 360.0 * (i + rng.uniform(-0.3, 0.3)) / p.count for i in range(p.count)]


def _gap(a: Set[Cell], b: Set[Cell]) -> int:
    """Empty cells between two sets of cells."""
    return min(max(abs(i - k), abs(j - l)) for i, j in a for k, l in b) - 1


def _place(shape: Set[Cell], angle: float, core: Set[Cell], others: Sequence[Set[Cell]], half: float, standoff: int,
           ground: Optional[Ground]) -> Optional[Cell]:
    """The cell to put a tower's middle on, in direction `angle` from the base: `standoff` cells
    from it, nearer when the spot is too small, with room to every other tower."""
    u = (math.cos(math.radians(angle)), math.sin(math.radians(angle)))
    most = int(half // CELL) + 1
    found: Optional[Tuple[int, Cell]] = None
    for step in range(1, 3 * most):
        at = (round(u[0] * step / 2), round(u[1] * step / 2))
        cells = {(i + at[0], j + at[1]) for i, j in shape}
        if any(max(abs(i), abs(j)) * CELL + CELL / 2 > half + 1 for i, j in cells):
            break
        gap = _gap(cells, core)
        if gap < LEAST_GAP or any(_gap(cells, o) < LEAST_GAP for o in others) or not _buildable(cells, ground):
            continue
        if found is None or abs(gap - standoff) < abs(found[0] - standoff):
            found = (gap, at)
    return found[1] if found else None


def _heights_under(cells: Set[Cell], ground: Ground) -> List[float]:
    return [g for c in cells for pt in _corners(c) if (g := ground(*pt)) is not None]


def _buildable(cells: Set[Cell], ground: Optional[Ground]) -> bool:
    if ground is None:
        return True
    under = _heights_under(cells, ground)
    return not under or (max(under) - min(under) <= MOST_SLOPE and max(abs(v) for v in under) <= MOST_DROP)


def _massing(width: int, levels: int, rng: random.Random) -> Massing:
    """A narrow footprint, and a height per cell: straight up, or stepping up to the middle."""
    shape = "rect" if width < 3 else rng.choice(("rect", "plus"))
    cells = _connected(footprint(shape, width, width, rng))
    stepped = width >= 3 and rng.random() < 0.6
    h = {c: max(1, levels - (2 if stepped and c != (0, 0) else 0)) for c in cells}
    return Massing(cells, h, shape, "stepped" if stepped else "flat")


def _absorb(layout: Layout, other: Layout, offset: Tuple[float, float, float]) -> Dict[int, int]:
    """Add every piece of `other`, moved by `offset`, to `layout`. Returns other's keys -> new keys."""
    start = len(layout.pieces)
    mapping = {p.key: start + i for i, p in enumerate(other.pieces)}
    for p in other.pieces:
        p.key = mapping[p.key]
        p.support = mapping[p.support] if p.support is not None else None
        p.position = tuple(a + b for a, b in zip(p.position, offset))
        layout.pieces.append(p)
        layout._index.setdefault(_spot_key(p.cls, p.position), p.key)
    return mapping


def add_outposts(layout: Layout, core: Set[Cell], p: OutpostPlan, levels: Tuple[int, int], material: str, half: float,
                 g: Genome, rng: random.Random, has: Callable[[str], bool],
                 ground: Optional[Ground] = None) -> List[Outpost]:
    """Build the towers of plan `p` round the main base's `core` cells, inside a spot reaching `half`
    uu from its middle, and merge them into `layout`. Towers without a good place are left out."""
    from . import defence as df
    out: List[Outpost] = []
    standing: List[Set[Cell]] = []
    shared = rng.randrange(1 << 30)
    reach = levels[1] - levels[0]
    for angle in _angles(p, rng):
        # The same seed for every tower of a base makes them alike.
        r = random.Random(rng.randrange(1 << 30) if p.mixed else shared)
        form = r.choice(sorted(FORMS)) if p.mixed else p.form
        style = FORMS[form]
        tall = levels[0] + round(reach * min(1.0, max(0.0, g.height + r.uniform(-0.3, 0.3))))
        m = _massing(p.width, tall, r)
        # Where it wants to stand, else a little to either side.
        at = next((c for turn in (0, 12, -12, 24, -24)
                   if (c := _place(m.cells, angle + turn, core, standing, half, p.standoff, ground)) is not None), None)
        if at is None:
            continue
        cells = {(i + at[0], j + at[1]) for i, j in m.cells}
        # Its own plinth, whole storeys above or below the base's.
        x, y, z = at[0] * CELL, at[1] * CELL, 0.0
        under = _heights_under(cells, ground) if ground is not None else []
        if under:
            z = LEVEL * round(sum(under) / len(under) / LEVEL)
        local = (lambda px, py: None if (v := ground(px + x, py + y)) is None else v - z) if ground is not None else None
        sub = Layout(Frame((0.0, 0.0, 0.0), 0.0))
        built = build_massing(sub, m, material, style, r, ground=local)
        df.honeycomb(sub, m, built, 1, material, r, route=False, solid=style.solid)   # a skeleton's ground room gets a lid
        close = min([_gap(cells, core)] + [_gap(cells, o) for o in standing]) <= LEAST_GAP
        if close:   # nothing that steps out towards a neighbour
            style = Style(style.name, {}, {}, {k: v for k, v in style.features.items() if k not in ("ledges", "balconies")},
                          windows=style.windows, solid=style.solid)
        done = dress(sub, m, built, style, material, 0.5, r, crown_levels=1 + (r.random() < g.height))
        if done.get("crown"):
            stacked_crowns(sub, built, material, round(g.crowns * 2 * r.random()))
        floors = [built.deck[c] for c in sorted(m.cells, key=lambda c: (abs(c[0]) + abs(c[1]), c))]
        for step in (lambda: keep_only(sub, {q.key for q in sub.pieces if has(q.cls) or q.key == sub.keystone}),
                     lambda: prune(sub)):
            mapping = step()
            floors = [mapping[k] for k in floors if k in mapping]
        mapping = _absorb(layout, sub, (x, y, z))
        out.append(Outpost(mapping[sub.keystone], at, set(mapping.values()), [mapping[k] for k in floors]))
        standing.append(cells)
    return out
