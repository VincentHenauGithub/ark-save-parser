"""Turret placement for coverage: turrets go where they see the places raiders would be.

Raiders hide where top-only turret rings can't look: hugging the walls, in courtyards, under
overhangs, on lower terraces. So instead of spreading turrets over roof slots, the base's
free surfaces are all candidates (the plinth deck around it, ledges and balconies at every
storey, terraces and courtyards open to the sky, roofs, under overhangs and beams), and turrets
are picked greedily for line of sight to a set of targets: an approach ring all round at
several distances and heights, points hugging every wall at each storey, and the tops of open
floors. Each target is worth less every time another turret already sees it, so cover spreads
over angles instead of stacking on one side.

Line of sight is sampled through a voxel grid of the blocking pieces (foundations, walls,
ceilings, roofs, doors), in the layout's frame (the spot's marker at the origin, terrain at
about z = 0).
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Set, Tuple

import numpy as np

from .build import Layout
from .categories import Category, category_of

VOXEL = 60.0
RANGE = 7000.0           # how far a turret is counted as covering: auto, heavy and tek on high range, measured on a live server (2026-12-28)
STEP = 50.0              # line-of-sight samples at most this far apart (walls are 30 thick, voxels 60)
HEAD = 110.0             # a turret's gun above (or below, hanging) its support's surface
STAND = 110.0            # a raider's chest above what they stand on
SPACING = 220.0          # nearest two turrets may be

# Half extents (along the piece's x, y, z) of what blocks sight, by category; walls run along y.
_HALF = {
    Category.FOUNDATION: (150.0, 150.0, 50.0),
    Category.WALL: (15.0, 150.0, 150.0),
    Category.DOOR: (15.0, 150.0, 150.0),
    Category.CEILING: (150.0, 150.0, 12.0),
    Category.ROOF: (150.0, 150.0, 40.0),
}
# Where a support's walkable / mountable surface is, relative to its position.
_TOP = {Category.FOUNDATION: 50.0, Category.CEILING: 12.0, Category.ROOF: 40.0}


@dataclass
class Grid:
    """Occupancy of blocking pieces, VOXEL-sized cells from `origin`."""
    origin: np.ndarray
    solid: np.ndarray

    def index(self, points: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """Voxel indices of `points` (…×3) and whether each lies inside the grid."""
        idx = np.floor((points - self.origin) / VOXEL).astype(np.int64)
        inside = np.all((idx >= 0) & (idx < np.array(self.solid.shape)), axis=-1)
        return idx, inside

    def occupied(self, points: np.ndarray) -> np.ndarray:
        idx, inside = self.index(points)
        out = np.zeros(points.shape[:-1], dtype=bool)
        if inside.any():
            i = idx[inside]
            out[inside] = self.solid[i[..., 0], i[..., 1], i[..., 2]]
        return out


def _blocking(layout: Layout):
    for p in layout.pieces:
        cat = category_of(p.cls)
        if cat in _HALF:
            yield p, _HALF[cat]


def build_grid(layout: Layout, margin: float = 600.0) -> Grid:
    """The voxel grid of everything that blocks sight in `layout`."""
    pieces = list(_blocking(layout))
    if not pieces:
        return Grid(np.zeros(3), np.zeros((1, 1, 1), dtype=bool))
    pos = np.array([p.position for p, _ in pieces])
    lo = pos.min(axis=0) - margin
    if layout.keystone is not None:
        # The same voxels round the deck and every storey above it (300 is five voxels), whatever lies lowest.
        lo[2] -= round(float(lo[2] - (layout.pieces[layout.keystone].position[2] - 100.0)), 3) % VOXEL
    hi = pos.max(axis=0) + margin
    shape = tuple(int(v) for v in np.ceil((hi - lo) / VOXEL) + 1)
    grid = Grid(lo, np.zeros(shape, dtype=bool))
    step = VOXEL / 2
    axis = lambda h: np.linspace(-h, h, max(2, int(math.ceil(2 * h / step)) + 1))
    boxes: Dict[Tuple[float, float, float], np.ndarray] = {}
    for p, half in pieces:
        if half not in boxes:
            boxes[half] = np.stack(np.meshgrid(*(axis(h) for h in half), indexing="ij"), axis=-1).reshape(-1, 3)
        rot = np.array([p.rotation.rotate(e) for e in ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))]).T
        world = boxes[half] @ rot.T + np.array(p.position)
        idx, inside = grid.index(world)
        i = idx[inside]
        grid.solid[i[:, 0], i[:, 1], i[:, 2]] = True
    return grid


def visibility(grid: Grid, eyes: np.ndarray, targets: np.ndarray, reach: float = RANGE,
               samples: Optional[int] = None) -> np.ndarray:
    """eyes × targets: in range and with nothing blocking the straight line between them.
    The line is sampled every STEP uu (or at `samples` points) so no wall slips between."""
    if not len(eyes) or not len(targets):
        return np.zeros((len(eyes), len(targets)), dtype=bool)
    delta = targets[None, :, :] - eyes[:, None, :]
    dist = np.linalg.norm(delta, axis=-1)
    seen = dist <= reach
    for s in range(len(eyes)):
        cols = np.nonzero(seen[s])[0]
        if not len(cols):
            continue
        # Skip the ends: the turret's own support and what the raider stands on.
        n = samples or int(min(160, max(8, math.ceil(float(dist[s, cols].max()) / STEP))))
        t = np.linspace(0.0, 1.0, n + 2)[1:-1].astype(np.float32)
        d = dist[s, cols][:, None]
        lo = np.minimum(90.0 / np.maximum(d, 1.0), 0.45)
        hi = 1.0 - np.minimum(70.0 / np.maximum(d, 1.0), 0.45)
        frac = lo + (hi - lo) * t[None, :]
        points = eyes[s][None, None, :] + delta[s, cols][:, None, :] * frac[..., None]
        blocked = grid.occupied(points).any(axis=1)
        seen[s, cols[blocked]] = False
    return seen


@dataclass
class Slot:
    support: int
    mount: str           # "TOP", "UNDER" or "SIDE"
    eye: Tuple[float, float, float]
    sign: int = 0        # SIDE: which face of the wall (+1 / -1 along its x)


def _clear(grid: Grid, x: float, y: float, z0: float, z1: float, half: float = 60.0) -> bool:
    zs = np.arange(min(z0, z1), max(z0, z1) + 1e-6, VOXEL / 2)
    pts = np.array([(x + dx, y + dy, z) for dx in (-half, 0.0, half) for dy in (-half, 0.0, half) for z in zs])
    return not grid.occupied(pts).any()


def _headroom(grid: Grid, x: float, y: float, surface: float, way: int = 1) -> bool:
    """Nothing within a storey over `surface` (or under it, `way` -1), the voxel the surface itself fills left out:
    without that a roof could stand in its own way, depending on its height."""
    cell = (surface - float(grid.origin[2])) / VOXEL
    edge = float(grid.origin[2]) + VOXEL * (math.floor(cell) + (1 if way > 0 else 0))
    near = max(40.0, (edge - surface) * way + 1.0)
    return _clear(grid, x, y, surface + way * near, surface + way * 260.0) \
        and _clear(grid, x, y, surface + way * 290.0, surface + way * 290.0)


def _clear_ahead(grid: Grid, origin: Tuple[float, float, float], normal: Tuple[float, float, float],
                 near: float = 1.5 * VOXEL, far: float = 210.0) -> bool:
    """Nothing solid in front of a wall face, from `near` to `far` out along `normal`. `near` starts past the
    wall's own voxel, and `far` stays inside a 300 uu air gap: until 2026-12-23 (45 to 330) every face, outside or
    in a gap, counted as blocked, so no wall-face turret was ever placed."""
    ds = np.arange(near, far + 1e-6, VOXEL / 2)
    pts = np.array([(origin[0] + normal[0] * d, origin[1] + normal[1] * d, origin[2] + dz)
                    for d in ds for dz in (-60.0, 0.0, 60.0)])
    return not grid.occupied(pts).any()


def candidate_slots(layout: Layout, grid: Grid, taken: Set[int], min_z: float, under_ok: bool,
                    side_ok: bool = False) -> List[Slot]:
    """Free surfaces turrets could go on (headroom above) or hang under (clearance below),
    and with `side_ok` faces of walls with open space in front (outside, or an air gap)."""
    out: List[Slot] = []
    for p in layout.pieces:
        if p.key in taken:
            continue
        cat = category_of(p.cls)
        if side_ok and cat is Category.WALL and p.cls.startswith(("Wall_", "WindowWall_")) \
                and p.rotation.tilt < 5 and p.position[2] - 150 >= min_z - 10:
            n = p.rotation.rotate((1.0, 0.0, 0.0))
            for sign in (1, -1):
                normal = (n[0] * sign, n[1] * sign, 0.0)
                if _clear_ahead(grid, p.position, normal):
                    eye = (p.position[0] + normal[0] * HEAD, p.position[1] + normal[1] * HEAD, p.position[2] + 20)
                    out.append(Slot(p.key, "SIDE", eye, sign))
            continue
        beam = "Flat_Thin" in p.cls
        if cat not in _TOP and not beam:
            continue
        if 5 < p.rotation.tilt < 175:   # sloped roofs and the like
            continue
        top = p.position[2] + (_TOP.get(cat, 15.0))
        x, y = p.position[0], p.position[1]
        if top >= min_z and _headroom(grid, x, y, top):
            out.append(Slot(p.key, "TOP", (x, y, top + HEAD)))
        bottom = p.position[2] - (_TOP.get(cat, 15.0))
        if under_ok and (cat is Category.CEILING or beam) and bottom - 300 >= min_z \
                and _headroom(grid, x, y, bottom, -1):
            out.append(Slot(p.key, "UNDER", (x, y, bottom - HEAD)))
    return out


def reachable(grid: Grid, point: Tuple[float, float, float], reach: float = 4000.0, ground=None) -> bool:
    """Whether a raider could get to `point` from outside: a straight horizontal way out in one
    of eight directions (dead space sealed inside the plinth's skirt has none). With `ground` (x, y -> z) the way
    out may not lead through the hill beside the base either."""
    steps = np.arange(VOXEL / 2, reach, VOXEL / 2)
    for a in range(0, 360, 45):
        u = (math.cos(math.radians(a)), math.sin(math.radians(a)))
        line = np.stack([point[0] + u[0] * steps, point[1] + u[1] * steps, np.full_like(steps, point[2])], axis=1)
        if not grid.occupied(line).any() and not (ground is not None and any(
                (g := ground(float(x), float(y))) is not None and g > z for x, y, z in line[:40:2])):
            return True
    return False


@dataclass
class Targets:
    points: np.ndarray
    weights: np.ndarray
    kinds: List[str] = field(default_factory=list)


def _farthest(points: np.ndarray, n: int, rng: random.Random) -> List[int]:
    if len(points) <= n:
        return list(range(len(points)))
    chosen = [rng.randrange(len(points))]
    nearest = np.linalg.norm(points - points[chosen[0]], axis=1)
    while len(chosen) < n:
        i = int(np.argmax(nearest))
        chosen.append(i)
        nearest = np.minimum(nearest, np.linalg.norm(points - points[i], axis=1))
    return chosen


def raid_targets(layout: Layout, grid: Grid, deck_z: float, rng: random.Random, most: int = 360) -> Targets:
    """Where raiders would be: approaching from every side (on the ground and flying), hugging
    walls at each storey, and on top of open floors (courtyards, terraces, roofs)."""
    solid = [(p, h) for p, h in _blocking(layout)]
    if not solid:
        return Targets(np.zeros((0, 3)), np.zeros(0))
    pos = np.array([p.position for p, _ in solid])
    cx, cy = pos[:, 0].mean(), pos[:, 1].mean()
    top = float(pos[:, 2].max()) + 150
    points: List[Tuple[float, float, float]] = []
    weights: List[float] = []
    kinds: List[str] = []

    level = layout.level

    def buried(pt) -> bool:
        g = layout.ground(pt[0], pt[1]) if layout.ground is not None else None
        return pt[2] < (level if g is None else g)

    def add(pt, w, kind):
        if kind != "approach" and buried(pt):
            return                      # beside a wall that goes into the ground
        if not grid.occupied(np.array([pt]))[0] and (kind == "approach" or reachable(grid, pt, ground=layout.ground if pt[2] < deck_z else None)):
            points.append(pt)
            weights.append(w)
            kinds.append(kind)

    # Approach: every 15°, just past the base's edge and further out, on the ground and flying.
    rel = pos[:, :2] - np.array([cx, cy])
    for a in range(0, 360, 15):
        u = np.array([math.cos(math.radians(a)), math.sin(math.radians(a))])
        edge = float(max(0.0, (rel @ u).max()))
        # Out to the turrets' reach: past it, rockets fly from where nobody shoots back.
        for d, z, w in ((350, level + STAND, 1.2), (1200, level + STAND, 1.0), (2600, level + STAND, 0.8), (4000, level + STAND, 0.6),
                        (5200, level + STAND, 0.4), (6200, level + STAND, 0.3), (1500, top + 400, 0.5), (3500, top + 900, 0.35)):
            add((cx + u[0] * (edge + d), cy + u[1] * (edge + d), z), w, "approach")
    # Hugging walls: a point either side of each wall at standing height, kept where one can stand.
    for p, _ in solid:
        if category_of(p.cls) not in (Category.WALL, Category.DOOR):
            continue
        n = p.rotation.rotate((1.0, 0.0, 0.0))
        base = p.position[2] - 150
        for side in (1, -1):
            pt = (p.position[0] + n[0] * 120 * side, p.position[1] + n[1] * 120 * side, base + STAND)
            below = np.array([(pt[0], pt[1], base - 10)])
            standable = base < deck_z - 200 or grid.occupied(below)[0] or base < level + 120
            if not standable:
                continue
            open_above = _clear(grid, pt[0], pt[1], pt[2] + 120, top + 200, half=30.0)
            add(pt, 1.6 if open_above else 0.8, "wall" if open_above else "covered")
    # Open floors: the top of every foundation or ceiling with room to stand on.
    for p in layout.pieces:
        cat = category_of(p.cls)
        if cat not in (Category.FOUNDATION, Category.CEILING) or 5 < p.rotation.tilt < 175:
            continue
        surface = p.position[2] + _TOP[cat]
        if surface < deck_z - 10 or not _headroom(grid, p.position[0], p.position[1], surface):
            continue
        sheltered = surface + 300 < top - 300   # lower than the base's top: a courtyard or terrace
        add((p.position[0], p.position[1], surface + STAND), 1.5 if sheltered else 0.9, "courtyard" if sheltered else "roof")
    arr = np.array(points)
    keep = _farthest(arr, most, rng)
    return Targets(arr[keep], np.array(weights)[keep], [kinds[i] for i in keep])


def choose(slots: Sequence[Slot], seen: np.ndarray, weights: np.ndarray, n: int, rng: random.Random,
           fixed_eyes: Sequence[Tuple[float, float, float]] = (), fixed_seen: Optional[np.ndarray] = None,
           decay: float = 0.5) -> List[int]:
    """Greedy cover: each pick adds the most weight of targets seen, a target counting `decay`
    times as much again each time it's already covered (including by turrets placed before).
    Low decay spreads turrets over angles; high decay stacks crossfire, so fewer turrets have
    a spot of their own where a raider can soak them one by one."""
    covered = fixed_seen.sum(axis=0).astype(float) if fixed_seen is not None and len(fixed_seen) else np.zeros(len(weights))
    chosen: List[int] = []
    eyes = np.array([s.eye for s in slots]) if slots else np.zeros((0, 3))
    placed = list(fixed_eyes)
    alive = np.ones(len(slots), dtype=bool)
    noise = np.array([rng.uniform(0.0, 0.05) for _ in slots])
    for _ in range(min(n, len(slots))):
        value = (seen * (weights * decay ** covered)[None, :]).sum(axis=1) + noise
        value[~alive] = -1
        best = int(np.argmax(value))
        if value[best] <= 0:
            break
        chosen.append(best)
        covered += seen[best]
        placed.append(slots[best].eye)
        near = np.linalg.norm(eyes - np.array(slots[best].eye), axis=1) < SPACING
        alive &= ~near
        alive[[i for i, s in enumerate(slots) if s.support == slots[best].support]] = False
    return chosen


def coverage(seen: np.ndarray, kinds: Sequence[str]) -> Dict[str, float]:
    """Share of targets of each kind seen by at least one and by at least two turrets."""
    out: Dict[str, float] = {}
    if not len(kinds):
        return out
    counts = seen.sum(axis=0) if len(seen) else np.zeros(len(kinds))
    for kind in sorted(set(kinds)) + ["all"]:
        mask = np.array([k == kind or kind == "all" for k in kinds])
        if mask.any():
            out[f"{kind} seen"] = round(float((counts[mask] >= 1).mean()), 3)
            out[f"{kind} seen twice"] = round(float((counts[mask] >= 2).mean()), 3)
    return out
