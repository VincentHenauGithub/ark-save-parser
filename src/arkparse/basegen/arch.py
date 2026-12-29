"""The architect: varied bases from a massing (which cells are built, how high each stands)
and a style (which features dress it), with `creativity` from 0 (plain) to 1 (wild).

A massing is a footprint of cells (rectangle, L, T, U, cross, courtyard ring, grown blob,
twin blocks with a corridor, cut corners, a diagonal stair...) and a height per cell (flat,
ziggurat, setbacks, spires, a keep, a wave), optionally mirrored. It's built as a plinth
under the footprint, walls on every exposed face at every level (window walls mixed in),
floors and roofs, pillars where ceilings span far, and a door. A style then adds features
on top through the snapper, so every piece sits at a real socket: battlements, railings,
balconies, turret crowns, spires, corner pylons with turret arms, triangle-roof hats.
"""
from __future__ import annotations

import math
import random
from collections import deque
from dataclasses import dataclass, field, replace
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple

from .build import CELL, HALF, LEVEL, PIECE_HALF_HEIGHT as PIECE_HALF, FOUNDATION_UNDER, Layout, Snapper, kit

Cell = Tuple[int, int]
DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))
SHAPES = ("rect", "L", "T", "U", "plus", "ring", "blob", "twin", "octo", "stair")
ROUND_SHAPES = ("circle", "diamond", "octo")
FORT_SHAPES = ("bastion", "star")
HEIGHTS = ("flat", "ziggurat", "setback", "spires", "keep", "wave")
FEATURES = ("battlements", "railings", "balconies", "ledges", "crown", "spires", "pylons", "hats")


@dataclass(frozen=True)
class Style:
    """How a base is dressed. Shares are probabilities; `creativity` scales how far the
    massing strays from a plain block."""
    name: str
    shapes: Dict[str, float]
    heights: Dict[str, float]
    features: Dict[str, float]       # feature -> chance (or share of edges/corners)
    windows: float = 0.3             # share of upper exterior walls that are window walls
    symmetry: float = 0.5            # chance of a mirror-symmetric massing
    material_shift: float = 0.3      # chance that upper levels use the next material up
    solid: bool = True               # walls and floors; False: a skeleton of pillars and beams


STYLES: Dict[str, Style] = {
    "keep": Style("keep", {"rect": 2, "plus": 1, "octo": 2, "ring": 1, "U": 1},
                  {"keep": 3, "setback": 1, "flat": 1},
                  {"battlements": 0.9, "pylons": 0.7, "crown": 0.4, "balconies": 0.2, "hats": 0.4}, windows=0.15),
    "industrial": Style("industrial", {"rect": 2, "L": 2, "T": 1, "twin": 2},
                        {"setback": 2, "flat": 1, "spires": 1},
                        {"crown": 0.9, "railings": 0.6, "balconies": 0.5, "spires": 0.4, "pylons": 0.3},
                        windows=0.4, material_shift=0.5),
    "temple": Style("temple", {"rect": 2, "plus": 2, "octo": 1},
                    {"ziggurat": 4, "keep": 1}, {"hats": 0.8, "railings": 0.5, "crown": 0.5, "battlements": 0.3},
                    windows=0.2, symmetry=0.95),
    "chaotic": Style("chaotic", {s: 1 for s in SHAPES}, {h: 1 for h in HEIGHTS},
                     {f: 0.6 for f in FEATURES}, windows=0.5, symmetry=0.15, material_shift=0.6),
    "bunker": Style("bunker", {"rect": 3, "octo": 1, "ring": 1}, {"flat": 3, "setback": 1},
                    {"battlements": 0.5, "crown": 0.8, "pylons": 0.4}, windows=0.0, symmetry=0.7),
    "skeleton": Style("skeleton", {"rect": 1, "plus": 1, "stair": 1, "L": 1},
                      {"spires": 2, "ziggurat": 1, "flat": 1}, {"crown": 1.0, "spires": 0.8, "pylons": 0.5},
                      solid=False),
}
MATERIALS = ("Stone", "Metal", "Tek")


def _pick(weights: Dict[str, float], rng: random.Random) -> str:
    keys = sorted(weights)
    return rng.choices(keys, [weights[k] for k in keys])[0]


# -- massing ------------------------------------------------------------------------------------


def _rect(nx: int, ny: int) -> Set[Cell]:
    return {(i, j) for i in range(-(nx // 2), nx - nx // 2) for j in range(-(ny // 2), ny - ny // 2)}


def footprint(shape: str, nx: int, ny: int, rng: random.Random) -> Set[Cell]:
    """Cells of a footprint about nx by ny, always holding (0, 0)."""
    nx, ny = max(1, nx), max(1, ny)
    full = _rect(nx, ny)
    xs = sorted({i for i, _ in full})
    ys = sorted({j for _, j in full})
    if shape == "L" and nx >= 3 and ny >= 3:
        cut_x, cut_y = xs[len(xs) // 2 + (len(xs) % 2):], ys[len(ys) // 2 + (len(ys) % 2):]
        cells = {c for c in full if not (c[0] in cut_x and c[1] in cut_y)}
    elif shape == "T" and nx >= 3 and ny >= 3:
        stem = {i for i in xs if abs(i) <= max(0, nx // 6)}
        cells = {c for c in full if c[1] == ys[-1] or c[0] in stem}
    elif shape == "U" and nx >= 3 and ny >= 3:
        cells = {c for c in full if c[0] in (xs[0], xs[-1]) or c[1] == ys[0]}
    elif shape == "plus" and nx >= 3 and ny >= 3:
        wx, wy = max(1, nx // 3), max(1, ny // 3)
        cells = {c for c in full if abs(c[0]) <= wx // 2 or abs(c[1]) <= wy // 2}
    elif shape == "ring" and nx >= 5 and ny >= 5:
        w = max(1, min(nx, ny) // 4)
        cells = {c for c in full if c[0] - xs[0] < w or xs[-1] - c[0] < w or c[1] - ys[0] < w or ys[-1] - c[1] < w}
    elif shape == "blob":
        target = max(3, int(nx * ny * rng.uniform(0.45, 0.75)))
        cells = {(0, 0)}
        while len(cells) < target:
            i, j = rng.choice(sorted(cells))
            d = rng.choice(DIRS)
            nxt = (i + d[0], j + d[1])
            if nxt in full:
                cells.add(nxt)
    elif shape == "twin" and nx >= 5:
        w = max(2, nx // 3)
        left = {c for c in full if c[0] - xs[0] < w}
        right = {c for c in full if xs[-1] - c[0] < w}
        corridor = {(i, 0) for i in xs}
        cells = left | right | corridor
    elif shape == "octo" and nx >= 4 and ny >= 4:
        k = max(1, min(nx, ny) // 4)
        cells = {c for c in full if (min(c[0] - xs[0], xs[-1] - c[0]) + min(c[1] - ys[0], ys[-1] - c[1])) >= k}
    elif shape == "stair" and nx >= 3 and ny >= 3:
        cells = {c for c in full if abs((c[0] - xs[0]) - (c[1] - ys[0])) <= 1}
    elif shape == "circle" and nx >= 3 and ny >= 3:
        rx, ry = nx / 2, ny / 2
        cells = {c for c in full if (c[0] / rx) ** 2 + (c[1] / ry) ** 2 <= 1.0}
    elif shape == "diamond" and nx >= 3 and ny >= 3:
        rx, ry = max(1, nx // 2), max(1, ny // 2)
        cells = {c for c in full if abs(c[0]) / rx + abs(c[1]) / ry <= 1.0}
    elif shape in ("bastion", "star") and nx >= 5 and ny >= 5:
        # A star fort: a square core, and at its corners (bastion) or the middles of its
        # sides (star) diamond-shaped points, whose angled faces leave turrets no blind spots.
        core_x, core_y = max(1, nx // 2 - 1), max(1, ny // 2 - 1)
        r = max(1, min(nx, ny) // 4)
        cells = {c for c in _rect(2 * core_x - 1, 2 * core_y - 1)}
        points = ([(sx * (core_x - 1), sy * (core_y - 1)) for sx in (-1, 1) for sy in (-1, 1)] if shape == "bastion"
                  else [(core_x - 1, 0), (-(core_x - 1), 0), (0, core_y - 1), (0, -(core_y - 1))])
        for (px, py) in points:
            cells |= {(px + a, py + b) for a in range(-r, r + 1) for b in range(-r, r + 1) if abs(a) + abs(b) <= r}
        cells = {c for c in cells if abs(c[0]) <= nx // 2 + 1 and abs(c[1]) <= ny // 2 + 1}
    else:
        cells = set(full)
    if (0, 0) not in cells:
        # Shapes like U or ring leave the middle open: move the cell nearest to it onto the keystone.
        ci, cj = min(cells, key=lambda c: (abs(c[0]) + abs(c[1]), c))
        cells = {(i - ci, j - cj) for i, j in cells}
    return _connected(cells)


def _connected(cells: Set[Cell]) -> Set[Cell]:
    """The part of `cells` joined to (0, 0)."""
    seen, queue = {(0, 0)}, deque([(0, 0)])
    while queue:
        i, j = queue.popleft()
        for d in DIRS:
            n = (i + d[0], j + d[1])
            if n in cells and n not in seen:
                seen.add(n)
                queue.append(n)
    return seen


def mirror(cells: Set[Cell]) -> Set[Cell]:
    """Symmetric about the x axis (the spot's heading)."""
    return _connected(cells | {(i, -j) for i, j in cells})


def heights(cells: Set[Cell], scheme: str, base: int, extra: int, rng: random.Random,
            symmetric: bool = False) -> Dict[Cell, int]:
    """Levels per cell: at least `base`, up to `base + extra`."""
    def edge_distance(c: Cell) -> int:
        return min(abs(c[0] - o[0]) + abs(c[1] - o[1]) for o in outside) if outside else 0
    neighbours = {(i + d[0], j + d[1]) for i, j in cells for d in DIRS}
    outside = neighbours - cells
    h: Dict[Cell, int] = {}
    keep_at = rng.choice(sorted(cells))
    spires = set(rng.sample(sorted(cells), k=min(len(cells), max(1, len(cells) // 6))))
    side = rng.choice(DIRS)
    for c in cells:
        if scheme == "ziggurat":
            v = base + min(extra, edge_distance(c) - 1)
        elif scheme == "setback":
            v = base + (extra if c[0] * side[0] + c[1] * side[1] > 0 else 0)
        elif scheme == "spires":
            v = base + (extra if c in spires else 0)
        elif scheme == "keep":
            v = base + (extra if max(abs(c[0] - keep_at[0]), abs(c[1] - keep_at[1])) <= 0 else 0)
        elif scheme == "wave":
            v = base + round(extra * (0.5 + 0.5 * math.sin(c[0] * 0.9 + c[1] * 0.4)))
        else:
            v = base
        h[c] = max(1, v)
    if symmetric:
        for (i, j) in list(h):
            if (i, -j) in h:
                h[(i, j)] = h[(i, -j)] = max(h[(i, j)], h[(i, -j)])
    return h


@dataclass
class Massing:
    cells: Set[Cell]
    heights: Dict[Cell, int]
    shape: str
    scheme: str

    @property
    def top(self) -> int:
        return max(self.heights.values())


def plan_massing(nx: int, ny: int, base: int, extra: int, style: Style, creativity: float,
                 rng: random.Random) -> Massing:
    """A footprint and heights: with low creativity mostly a rectangle at one height."""
    plain = rng.random() > creativity
    shape = "rect" if plain and rng.random() < 0.7 else _pick(style.shapes, rng)
    scheme = "flat" if plain and rng.random() < 0.6 else _pick(style.heights, rng)
    cells = footprint(shape, nx, ny, rng)
    symmetric = rng.random() < style.symmetry
    if symmetric:
        cells = {c for c in mirror(cells) if abs(c[1]) <= ny // 2}
        cells = _connected(cells | {(0, 0)})
    extra = max(0, round(extra * (0.4 + creativity)))
    return Massing(cells, heights(cells, scheme, base, extra, rng, symmetric), shape, scheme)


# -- building -------------------------------------------------------------------------------------


def _center(c: Cell) -> Tuple[float, float]:
    return (c[0] * CELL, c[1] * CELL)


def _edge(c: Cell, d: Tuple[int, int]) -> Tuple[Tuple[float, float], float]:
    """The middle of a cell's side, and the yaw of a wall on it (0 runs along y)."""
    x, y = _center(c)
    return (x + d[0] * HALF, y + d[1] * HALF), (0.0 if d[0] else 90.0)


def _corners(c: Cell) -> List[Tuple[float, float]]:
    x, y = _center(c)
    return [(x + sx * HALF, y + sy * HALF) for sx in (-1, 1) for sy in (-1, 1)]


@dataclass
class Built:
    """What the architect put where, for the features and the turrets."""
    deck_z: float
    deck: Dict[Cell, int]
    roofs: Dict[Cell, int]                     # cell -> its top ceiling
    walls: Dict[Tuple[Cell, Tuple[int, int], int], int] = field(default_factory=dict)  # (cell, dir, level) -> wall
    mounts: List[int] = field(default_factory=list)       # supports turrets may go on
    floors: List[int] = field(default_factory=list)       # ground-floor foundations inside
    interior: List[int] = field(default_factory=list)     # ground-floor foundations with floor all around
    overhead: List[int] = field(default_factory=list)     # first ceilings over interior cells (to hang turrets under)
    door: Optional[Tuple[Cell, Tuple[int, int]]] = None
    gate: Optional[Tuple[Cell, Cell, Tuple[int, int]]] = None   # the two cells a gateway spans, and its side
    yard: List[int] = field(default_factory=list)          # open deck foundations (height 0 cells)
    gateway: Optional[int] = None                          # the gate frame
    skirt: Callable[[float, float], int] = lambda x, y: 2  # pillars it takes at (x, y) to get from the deck into the ground
    open_below: int = 0                                    # storeys right under the deck left open (stilts)
    surveyed: bool = False                                 # the ground under it is known, so `skirt` goes by it


def material_for(level: int, base: str, style: Style, shifts: Set[int]) -> str:
    i = MATERIALS.index(base)
    if any(level >= s for s in shifts):
        i = min(len(MATERIALS) - 1, i + 1)
    return MATERIALS[i]


def deck_height(ground: Callable[[float, float], Optional[float]], cells: Set[Cell], dead_levels: int) -> Optional[float]:
    """The deck's height over known ground (None where it isn't): lying on the highest ground under the footprint, or
    with `dead_levels` that many whole storeys up and clear of it. A boulder or a mis-scanned spot shouldn't lift the
    base into the sky or bury it: at most three storeys more than asked, four on the ground."""
    under = [g for c in cells for pt in (*_corners(c), _center(c)) if (g := ground(*pt)) is not None]
    if not under:
        return None
    if dead_levels:
        return LEVEL * max(dead_levels, min(dead_levels + 3, math.ceil((max(under) + 60.0) / LEVEL)))
    return max(-4 * LEVEL, min(4 * LEVEL, max(under)))


def skirt_depth(deck_z: float, ground: Optional[Callable[[float, float], Optional[float]]], x: float, y: float,
                default: int, most: int = 10) -> int:
    """Pillars (or walls) needed under the deck's edge at (x, y) to reach into the ground:
    `default` without a ground height there, none where the foundation itself reaches the ground,
    else enough to go 50 uu below it."""
    g = ground(x, y) if ground is not None else None
    if g is None:
        return default
    if g >= deck_z - FOUNDATION_UNDER + 10.0:
        return 0
    bottom = deck_z + kit.PILLAR_UNDER_FOUNDATION_Z - PIECE_HALF  # of the first pillar
    need = math.ceil((bottom - (g - 50.0)) / LEVEL) + 1
    return max(1, min(most, max(need, 1)))


def build_massing(layout: Layout, m: Massing, base_material: str, style: Style, rng: random.Random,
                  dead_levels: int = 0, skirt_into_ground: int = 1, pillar_every: int = 2,
                  open_below: int = 0, gate: bool = False,
                  ground: Optional[Callable[[float, float], Optional[float]]] = None) -> Built:
    """The plinth, walls, floors, roofs and pillars of a massing. The deck lies on the ground, or
    stands `dead_levels` storeys over the marker. With `open_below`, that
    many levels right under the deck get pillars but no skirt walls (stilts). Cells of
    height 0 are open yard: deck only, walled in by their neighbours. With `gate`, the
    front entrance is a gateway two cells wide (frame and gate) instead of a door. With
    `ground` (layout x, y -> ground z in the layout's frame, or None where unknown), the
    deck goes by the highest ground under it (`deck_height`) and the skirt reaches down to the
    ground all round, where there is room under the deck at all, instead of a fixed depth."""
    cells, h = m.cells, m.heights
    known = deck_height(ground, cells, dead_levels) if ground is not None else None
    deck_z = LEVEL * dead_levels if known is None else known
    shifts = {k for k in range(1, m.top) if rng.random() < style.material_shift}
    mat = lambda level: material_for(level, base_material, style, shifts)

    deck = {c: layout.add("Floor_Tek_C" if c == (0, 0) else f"Floor_{base_material}_C",
                          (*_center(c), deck_z), role="deck") for c in sorted(cells)}
    layout.keystone = deck[(0, 0)]
    built = Built(deck_z, deck, {}, open_below=open_below, surveyed=known is not None)

    outline_edges = [(c, d) for c in cells for d in DIRS if (c[0] + d[0], c[1] + d[1]) not in cells]
    outline_corners = {pt for c, d in outline_edges for pt in _edge_corners(c, d)}
    all_corners = {pt for c in cells for pt in _corners(c)}
    # Under the deck: pillars on the outline (and every few corners inside), a skirt of walls between.
    levels_down = (dead_levels if known is None else max(0, math.ceil(deck_z / LEVEL))) + skirt_into_ground
    depth = built.skirt = lambda x, y: skirt_depth(deck_z, ground, x, y, levels_down)
    for (x, y) in sorted(all_corners):
        inside = (x, y) not in outline_corners
        if inside and not (round((x + HALF) / CELL) % pillar_every == 0 and round((y + HALF) / CELL) % pillar_every == 0):
            continue
        for k in range(min(levels_down, depth(x, y)) if inside and open_below else depth(x, y)):
            layout.add(f"Pillar_{base_material}_C", (x, y, deck_z + kit.PILLAR_UNDER_FOUNDATION_Z - LEVEL * k), role="skirt")
    for c, d in sorted(outline_edges):
        (mx, my), yaw = _edge(c, d)
        down = max(depth(*pt) for pt in _edge_corners(c, d))
        for k in range(open_below, down):
            layout.add(f"Wall_{base_material}_C", (mx, my, deck_z + kit.PILLAR_UNDER_FOUNDATION_Z - LEVEL * k), yaw=yaw, role="skirt")

    # The door: the outline edge facing +x nearest the middle (of a built cell, not yard).
    front = [(c, d) for c, d in outline_edges if d == (1, 0) and h[c] > 0]
    if front:
        built.door = min(front, key=lambda e: (abs(e[0][1]), -e[0][0]))
    # A gateway takes the door's edge and the one beside it (it spans two cells).
    gate_edges: Set[Tuple[Cell, Tuple[int, int]]] = set()
    if gate and built.door:
        c, d = built.door
        edges = set(outline_edges)
        side = next((((c[0], c[1] + s), s) for s in (1, -1) if (c[0], c[1] + s) in cells
                     and ((c[0], c[1] + s), d) in edges and h[(c[0], c[1] + s)] > 0), None)
        if side is not None:
            gate_edges = {(c, d), (side[0], d)}
            built.gate = (c, side[0], d)

    for k in range(m.top):
        z = deck_z + kit.WALL_ON_FOUNDATION_Z + LEVEL * k
        for c in sorted(cells):
            if h[c] <= k:
                continue
            for d in DIRS:
                n = (c[0] + d[0], c[1] + d[1])
                if n in cells and h[n] > k:
                    continue
                (mx, my), yaw = _edge(c, d)
                if not style.solid and k > 0:
                    continue
                if k == 0 and (c, d) in gate_edges:
                    continue  # the gateway goes here, after the deck
                if k == 0 and built.door == (c, d):
                    built.walls[(c, d, k)] = layout.add(f"Doorframe_Short_{mat(k)}_C", (mx, my, z), yaw=yaw, role="wall")
                    layout.add(f"Door_Short_{mat(k)}_C", (mx, my, z), yaw=yaw, role="door")
                    continue
                exterior = n not in cells
                cls = (f"WindowWall_{mat(k)}_C" if k > 0 and exterior and rng.random() < style.windows
                       else f"Wall_{mat(k)}_C")
                built.walls[(c, d, k)] = layout.add(cls, (mx, my, z), yaw=yaw, role="wall")
        # Floors between levels and the roof on top.
        ceiling_z = deck_z + kit.WALL_ON_FOUNDATION_Z + LEVEL * k + kit.CEILING_ON_WALL_Z
        for c in sorted(cells):
            if h[c] > k and (style.solid or h[c] == k + 1):
                key = layout.add(f"Ceiling_{mat(k)}_C", (*_center(c), ceiling_z), role="roof" if h[c] == k + 1 else "floor")
                if h[c] == k + 1:
                    built.roofs[c] = key
    # Pillars inside, from the deck up to the lowest neighbouring roof, every few corners.
    for (x, y) in sorted(all_corners - outline_corners):
        if not (round((x + HALF) / CELL) % pillar_every == 0 and round((y + HALF) / CELL) % pillar_every == 0):
            continue
        around = [c for c in cells if (x, y) in _corners(c)]
        up = min(h[c] for c in around) if style.solid else max(h[c] for c in around)
        for k in range(up):
            layout.add(f"Pillar_{mat(k)}_C", (x, y, deck_z + kit.PILLAR_ON_FOUNDATION_Z + LEVEL * k), role="column")
    # Skeleton: outline corners get pillars all the way up instead of walls.
    if not style.solid:
        for (x, y) in sorted(outline_corners):
            around = [c for c in cells if (x, y) in _corners(c)]
            for k in range(1, max(h[c] for c in around)):
                layout.add(f"Pillar_{mat(k)}_C", (x, y, deck_z + kit.PILLAR_ON_FOUNDATION_Z + LEVEL * k), role="column")
    if built.gate is not None:
        _gateway(layout, built, base_material)
    built.floors = [deck[c] for c in sorted(cells) if c != (0, 0) and (not built.door or c != built.door[0])
                    and h[c] > 0]
    built.yard = [deck[c] for c in sorted(cells) if h[c] == 0]
    inner = [c for c in sorted(cells) if h[c] > 0 and all((c[0] + d[0], c[1] + d[1]) in cells for d in DIRS)]
    built.interior = [deck[c] for c in inner if c != (0, 0) and (not built.door or c != built.door[0])]
    first_ceiling_z = deck_z + kit.WALL_ON_FOUNDATION_Z + kit.CEILING_ON_WALL_Z
    by_place = {(round(p.position[0]), round(p.position[1]), round(p.position[2])): p.key for p in layout.pieces
                if p.role in ("roof", "floor")}
    built.overhead = [by_place[k] for c in inner
                      if (k := (round(_center(c)[0]), round(_center(c)[1]), round(first_ceiling_z))) in by_place]
    return built


def _edge_corners(c: Cell, d: Tuple[int, int]) -> List[Tuple[float, float]]:
    (mx, my), _ = _edge(c, d)
    if d[0]:
        return [(mx, my - HALF), (mx, my + HALF)]
    return [(mx - HALF, my), (mx + HALF, my)]


def _gateway(layout: Layout, built: Built, material: str) -> None:
    """A gateway (frame and gate) on the shared outer edge of the two gate cells, snapped
    to the first one's deck foundation."""
    a, b, d = built.gate
    snap = Snapper(layout)
    (ax, ay), _ = _edge(a, d)
    (bx, by), _ = _edge(b, d)
    corner = ((ax + bx) / 2, (ay + by) / 2, built.deck_z + kit.WALL_ON_FOUNDATION_Z)
    frame = snap.place(built.deck[a], f"GateFrame_{material}_C", corner, role="gateframe", max_distance=60)
    if frame is None:
        # No socket: wall the two edges up like the rest.
        for c in (a, b):
            (mx, my), yaw = _edge(c, d)
            built.walls[(c, d, 0)] = layout.add(f"Wall_{material}_C", (mx, my, corner[2]), yaw=yaw, role="wall")
        built.gate = None
        return
    built.gateway = frame
    built.walls[(a, d, 0)] = built.walls[(b, d, 0)] = frame
    snap.place(frame, f"Gate_{material}_C", layout.pieces[frame].position, role="gate", max_distance=60)


# -- features -------------------------------------------------------------------------------------


def _exposed_roof_edges(m: Massing, c: Cell) -> List[Tuple[int, int]]:
    out = []
    for d in DIRS:
        n = (c[0] + d[0], c[1] + d[1])
        if n not in m.cells or m.heights[n] < m.heights[c]:
            out.append(d)
    return out


def _roof_z(built: Built, m: Massing, c: Cell) -> float:
    return built.deck_z + kit.WALL_ON_FOUNDATION_Z + LEVEL * (m.heights[c] - 1) + kit.CEILING_ON_WALL_Z


def battlements(layout: Layout, snap: Snapper, m: Massing, built: Built, material: str, rng: random.Random) -> int:
    """Half walls on the roof's exposed edges, every other one (merlons and gaps)."""
    n = 0
    for c, roof in sorted(built.roofs.items()):
        z = _roof_z(built, m, c)
        for d in _exposed_roof_edges(m, c):
            (mx, my), _ = _edge(c, d)
            along = (0.0, 1.0) if d[0] else (1.0, 0.0)
            for s in (-1, 1):
                if (round(mx / HALF) + round(my / HALF) + s) % 2:
                    continue
                at = (mx + along[0] * s * 75, my + along[1] * s * 75, z + 75)
                if snap.place(roof, f"StructureBP_Wall_Half_{material}_C", at, role="battlement") is not None:
                    n += 1
    return n


def railings(layout: Layout, snap: Snapper, m: Massing, built: Built, material: str) -> int:
    n = 0
    for c, roof in sorted(built.roofs.items()):
        z = _roof_z(built, m, c)
        for d in _exposed_roof_edges(m, c):
            (mx, my), _ = _edge(c, d)
            if snap.place(roof, f"Railing_{material}_C", (mx, my, z + 50), role="railing") is not None:
                n += 1
    return n


def balconies(layout: Layout, snap: Snapper, m: Massing, built: Built, material: str, rng: random.Random,
              share: float) -> int:
    """Ceilings stepping out from upper exterior walls, with railings, as turret perches."""
    n = 0
    for (c, d, k), wall in sorted(built.walls.items()):
        if k == 0 or (c[0] + d[0], c[1] + d[1]) in m.cells or rng.random() > share:
            continue
        if k != m.heights[c] - 1:
            continue  # only from a cell's top level, so nothing is above it
        (mx, my), _ = _edge(c, d)
        z = built.deck_z + kit.WALL_ON_FOUNDATION_Z + LEVEL * k + kit.CEILING_ON_WALL_Z
        out = (mx + d[0] * HALF, my + d[1] * HALF, z)
        ceiling = snap.place(wall, f"Ceiling_{material}_C", out, role="balcony")
        if ceiling is None:
            continue
        n += 1
        built.mounts.append(ceiling)
        for side in ((d[0], d[1]), (d[1], d[0]), (-d[1], -d[0])):
            at = (out[0] + side[0] * HALF, out[1] + side[1] * HALF, z + 50)
            snap.place(ceiling, f"Railing_{material}_C", at, role="railing")
    return n


def ledges(layout: Layout, snap: Snapper, m: Massing, built: Built, material: str, rng: random.Random,
           share: float, every: int = 2) -> int:
    """Turret ledges: ceilings stepping out from exterior walls below a cell's top level,
    every `every` storeys and on about `share` of such walls, so turrets stand at mid
    height on every side instead of only on the roof (low ones cover the walls' feet).
    Each holds one turret, so the ledges are the turret walls' perches."""
    n = 0
    for (c, d, k), wall in sorted(built.walls.items()):
        n_cell = (c[0] + d[0], c[1] + d[1])
        if n_cell in m.cells or k >= m.heights[c] - 1 or k % every or rng.random() > share:
            continue
        if "Gate" in layout.pieces[wall].cls or "Door" in layout.pieces[wall].cls:
            continue
        (mx, my), _ = _edge(c, d)
        z = built.deck_z + kit.WALL_ON_FOUNDATION_Z + LEVEL * k + kit.CEILING_ON_WALL_Z
        ceiling = snap.place(wall, f"Ceiling_{material}_C", (mx + d[0] * HALF, my + d[1] * HALF, z), role="ledge")
        if ceiling is not None:
            built.mounts.append(ceiling)
            n += 1
    return n


def crown(layout: Layout, snap: Snapper, m: Massing, built: Built, material: str, levels: int = 1) -> int:
    """Thin pillars on the outline corners of the highest roof, a ring of flat thin pillars on top."""
    top = m.top
    region = {c for c in m.cells if m.heights[c] == top}
    region = _largest_component(region)
    edges = [(c, d) for c in region for d in DIRS if (c[0] + d[0], c[1] + d[1]) not in region]
    corners = sorted({pt for c, d in edges for pt in _edge_corners(c, d)})
    z0 = _roof_z(built, m, next(iter(region))) + kit.WALL_ON_CEILING_Z
    for (x, y) in corners:
        for k in range(levels):
            layout.add(f"Pillar_Thin_{material}_C", (x, y, z0 + LEVEL * k), role="crown")
    ring_z = z0 + LEVEL * (levels - 1) + kit.BEAM_ON_THIN_PILLAR[2]
    for c, d in sorted(edges):
        (mx, my), yaw = _edge(c, d)
        built.mounts.append(layout.add(f"Pillar_Flat_Thin_{material}_C", (mx, my, ring_z), yaw=yaw, role="ring"))
    return len(edges)


def _largest_component(cells: Set[Cell]) -> Set[Cell]:
    best: Set[Cell] = set()
    left = set(cells)
    while left:
        start = left.pop()
        part, queue = {start}, deque([start])
        while queue:
            i, j = queue.popleft()
            for d in DIRS:
                n = (i + d[0], j + d[1])
                if n in left:
                    left.discard(n)
                    part.add(n)
                    queue.append(n)
        if len(part) > len(best):
            best = part
    return best


def _pylon(layout: Layout, x: float, y: float, z0: float, up: int, material: str, built: Built) -> None:
    """A column of thin pillars from z0 with four flat thin arms at its top."""
    for k in range(up):
        layout.add(f"Pillar_Thin_{material}_C", (x, y, z0 + LEVEL * k), role="pylon")
    top = z0 + LEVEL * (up - 1) + kit.BEAM_ON_THIN_PILLAR[2]
    for (dx, dy, yaw) in ((HALF, 0, 90.0), (-HALF, 0, 90.0), (0, HALF, 0.0), (0, -HALF, 0.0)):
        if not layout.occupied(f"Pillar_Flat_Thin_{material}_C", (x + dx, y + dy, top)):
            built.mounts.append(layout.add(f"Pillar_Flat_Thin_{material}_C", (x + dx, y + dy, top), yaw=yaw, role="arm"))


def spires(layout: Layout, m: Massing, built: Built, material: str, rng: random.Random, share: float) -> int:
    """Pylons rising from roof cells' middles... on their corners: thin pillars stand on a
    ceiling's corner, so a spire takes one corner of a roof cell."""
    n = 0
    for c, roof in sorted(built.roofs.items()):
        if rng.random() > share:
            continue
        x, y = rng.choice(_corners(c))
        z0 = _roof_z(built, m, c) + kit.WALL_ON_CEILING_Z
        if layout.occupied(f"Pillar_Thin_{material}_C", (x, y, z0)):
            continue
        _pylon(layout, x, y, z0, rng.randint(2, 4), material, built)
        n += 1
    return n


def pylons(layout: Layout, m: Massing, built: Built, material: str, rng: random.Random, share: float) -> int:
    """At the footprint's outer corners, columns from the deck rising past the roof."""
    n = 0
    convex = []
    for c in m.cells:
        for sx in (-1, 1):
            for sy in (-1, 1):
                if (c[0] + sx, c[1]) not in m.cells and (c[0], c[1] + sy) not in m.cells:
                    convex.append((c, (c[0] * CELL + sx * HALF, c[1] * CELL + sy * HALF)))
    for c, (x, y) in sorted(convex):
        if rng.random() > share:
            continue
        up = m.heights[c] + rng.randint(1, 3)
        _pylon(layout, x, y, built.deck_z + kit.PILLAR_ON_FOUNDATION_Z, up, material, built)
        n += 1
    return n


def hats(layout: Layout, snap: Snapper, m: Massing, built: Built, material: str, rng: random.Random, share: float) -> int:
    """Triangle roofs leaning on a roof cell's top walls (a pyramid hat) where all four of its
    top-level sides are walls."""
    n = 0
    for c in sorted(built.roofs):
        k = m.heights[c] - 1
        walls = [built.walls.get((c, d, k)) for d in DIRS]
        if None in walls or rng.random() > share:
            continue
        cx, cy = _center(c)
        placed = 0
        for d, wall in zip(DIRS, walls):
            options = [(pos, rot) for pos, rot in snap.options(wall, f"BP_TriRoof_{material}_C")
                       if pos[2] > layout.pieces[wall].position[2]]
            if not options:
                continue
            pos, rot = min(options, key=lambda o: math.dist(o[0][:2], (cx, cy)))
            if math.dist(pos[:2], (cx, cy)) > CELL or layout.occupied(f"BP_TriRoof_{material}_C", pos):
                continue
            layout.add(f"BP_TriRoof_{material}_C", pos, rotation=rot, role="hat")
            placed += 1
        n += placed > 0
    return n


def dress(layout: Layout, m: Massing, built: Built, style: Style, material: str, creativity: float,
          rng: random.Random, crown_levels: int = 1) -> Dict[str, int]:
    """Add the style's features; at least one turret perch (a crown) is always there."""
    snap = Snapper(layout)
    chance = {f: min(1.0, p * (0.5 + creativity)) for f, p in style.features.items()}
    done: Dict[str, int] = {}
    roll = lambda f: rng.random() < chance.get(f, 0.0)
    if roll("battlements"):
        done["battlements"] = battlements(layout, snap, m, built, material, rng)
    elif roll("railings"):
        done["railings"] = railings(layout, snap, m, built, material)
    if roll("balconies"):
        done["balconies"] = balconies(layout, snap, m, built, material, rng, share=0.25 + 0.35 * creativity)
    if roll("ledges"):
        done["ledges"] = ledges(layout, snap, m, built, material, rng, share=0.25 + 0.5 * chance.get("ledges", 0.0))
    if roll("hats"):
        done["hats"] = hats(layout, snap, m, built, material, rng, share=0.5)
    if roll("spires"):
        done["spires"] = spires(layout, m, built, material, rng, share=0.15 + 0.25 * creativity)
    if roll("pylons"):
        done["pylons"] = pylons(layout, m, built, material, rng, share=0.5 + 0.5 * creativity)
    if roll("crown") or not built.mounts:
        done["crown"] = crown(layout, snap, m, built, material, levels=crown_levels)
    return done
