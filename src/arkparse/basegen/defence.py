"""Defensive layout for raid bases: what makes a base hard to raid rather than just big.

- `depth_map`: how many cells in from the open (outside or the yard) each cell lies;
- `raise_core`: the cells round the vault stand at least as many storeys as there are
  wall layers, so the roof is no shortcut;
- `honeycomb`: wall rings inside the footprint, a cell apart (air gaps between them),
  on every storey and under the deck, so raiders must breach layer after layer to reach
  the vault, which sits in the deepest cell;
- a breach route: on one side the layers are doors instead of walls (cheaper to break,
  so it's where a raid goes), and inside turrets watch it: a killbox;
- `pockets`: the floor cells inside the layers, where generators hide;
- `place_power`: several generators in those pockets, each turret in reach of
  `redundancy` of them, so one breach doesn't switch the base off;
- `wall_turret_slots` / `side_mount`: turrets on wall faces (the outside of exterior
  walls and in the honeycomb's air gaps), as players mount them;
- `forcefield`, `plant_turrets`: the Tek forcefield over the core and Plant Species X on
  the open deck (spike walls for the yard are placed by `generate`).

Everything here works on the architect's grid (see `arch`): cell (i, j) centred at
(i*300, j*300) in the layout's frame.
"""
from __future__ import annotations

import math
import random
from collections import deque
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Set, Tuple

from .arch import DIRS, Built, Cell, Massing, _center, _edge, _edge_corners
from .attachments import AttachmentModel, Mount
from .build import CELL, HALF, LEVEL, Layout, is_attachment, kit
from .categories import Category, category_of
from .geometry import Quat
from .linker import GENERATOR_RULES
from .modules import mount, mount_style

# Where freely placed defence pieces stand above their support's pivot (measured in player bases).
PLANT_ON = {Category.FOUNDATION: 80.0, Category.CEILING: 42.0}
SPIKES_ON_FOUNDATION = 67.5
SHIELD_ON = {Category.FOUNDATION: 60.0, Category.CEILING: 10.0}
SHIELD = "StorageBox_TekShield_C"
PLANT = "StructureTurretPlant_C"
SPIKES = "SpikeWall_C"


def depth_map(m: Massing) -> Dict[Cell, int]:
    """Cells of the massing (height > 0) -> 1 for those touching the open (outside the
    footprint or an open yard cell), 2 for the next ring in, and so on."""
    built = {c for c in m.cells if m.heights[c] > 0}
    depth: Dict[Cell, int] = {}
    queue = deque()
    for c in built:
        if any((c[0] + d[0], c[1] + d[1]) not in built for d in DIRS):
            depth[c] = 1
            queue.append(c)
    while queue:
        c = queue.popleft()
        for d in DIRS:
            n = (c[0] + d[0], c[1] + d[1])
            if n in built and n not in depth:
                depth[n] = depth[c] + 1
                queue.append(n)
    return depth


def vault_cell(m: Massing, depth: Dict[Cell, int], avoid: Sequence[Cell] = ()) -> Optional[Cell]:
    """The deepest cell, nearest the middle (not one of `avoid`, the door cells)."""
    options = [c for c in depth if c not in avoid]
    if not options:
        return None
    return max(options, key=lambda c: (depth[c], -math.hypot(*c), c))


def raise_core(m: Massing, layers: int, top: int) -> int:
    """Raise the cells `layers` or more deep to at least `layers` storeys (at most `top`), so
    breaching down through the roof costs about as much as breaching in through the walls.
    Returns how many cells were raised."""
    depth = depth_map(m)
    n = 0
    for c, d in depth.items():
        want = min(top, max(1, min(layers, d)))
        if m.heights[c] < want:
            m.heights[c] = want
            n += 1
    return n


@dataclass
class Honeycomb:
    layers: int                         # wall layers between the open and the vault (the outer wall counts)
    vault: Optional[Cell]
    core: List[Cell] = field(default_factory=list)      # cells inside the innermost layer
    pockets: List[Cell] = field(default_factory=list)   # cells between layers (air gaps)
    route: List[Cell] = field(default_factory=list)     # the breach route, outside in
    walls: int = 0
    doors: int = 0


def _route(m: Massing, start: Cell, goal: Cell) -> List[Cell]:
    """Shortest path over the footprint's cells (yard included) from `start` to `goal`."""
    prev: Dict[Cell, Optional[Cell]] = {start: None}
    queue = deque([start])
    while queue:
        c = queue.popleft()
        if c == goal:
            break
        for d in sorted(DIRS, key=lambda d: abs(c[0] + d[0] - goal[0]) + abs(c[1] + d[1] - goal[1])):
            n = (c[0] + d[0], c[1] + d[1])
            if n in m.cells and n not in prev:
                prev[n] = c
                queue.append(n)
    if goal not in prev:
        return []
    path, c = [], goal
    while c is not None:
        path.append(c)
        c = prev[c]
    return path[::-1]


def _swap(layout: Layout, key: int, cls: str, role: str) -> None:
    """Turn piece `key` into `cls` in place (same spot and rotation)."""
    from .build import _spot_key
    p = layout.pieces[key]
    layout._index.pop(_spot_key(p.cls, p.position), None)
    p.cls, p.role = cls, role
    layout._index.setdefault(_spot_key(cls, p.position), key)


def honeycomb(layout: Layout, m: Massing, built: Built, layers: int, material: str, rng: random.Random,
              route: bool = True, inner_material: Optional[str] = None, dead_levels: int = 0,
              solid: bool = True) -> Honeycomb:
    """Wall rings inside the footprint, one per depth boundary up to `layers` (the outer
    wall is the first), on every storey both cells share and, where there is room under the deck,
    down to the ground there. With `route`, the layers on the way from the door to the vault are door
    frames with doors instead. `inner_material` for the innermost ring (the vault room).
    Not `solid` (a skeleton, walled only at the ground): the ground storey gets a ceiling,
    or raiders step over its walls from above."""
    depth = depth_map(m)
    door_cells = [built.door[0]] if built.door else []
    if built.gate:
        door_cells = [built.gate[0], built.gate[1]]
    vault = vault_cell(m, depth, avoid=door_cells)
    info = Honeycomb(1, vault)
    if vault is None:
        return info
    layers = max(1, min(layers, depth[vault]))
    info.layers = layers
    info.core = [c for c, d in depth.items() if d >= layers]
    # Air gaps between the layers, then the core round the vault: hidden floor for generators.
    info.pockets = sorted((c for c, d in depth.items() if 1 < d and c != vault), key=lambda c: (-depth[c], c))
    route_edges: Set[Tuple[Cell, Cell]] = set()
    if route and door_cells:
        path = _route(m, door_cells[0], vault)
        info.route = path
        route_edges = {(a, b) for a, b in zip(path, path[1:])} | {(b, a) for a, b in zip(path, path[1:])}
    # Walls on the route that the architect already put up (a keep's face towards the yard) become doors.
    for (a, b) in sorted(route_edges):
        d = (b[0] - a[0], b[1] - a[1])
        key = built.walls.get((a, d, 0))
        if key is not None and layout.pieces[key].cls.startswith("Wall_"):
            mat = layout.pieces[key].cls[len("Wall_"):-2]
            _swap(layout, key, f"Doorframe_Short_{mat}_C", "wall")
            p = layout.pieces[key]
            layout.add(f"Door_Short_{mat}_C", p.position, rotation=p.rotation, role="door")
            info.doors += 1
    if not solid:
        z = built.deck_z + kit.WALL_ON_FOUNDATION_Z + kit.CEILING_ON_WALL_Z
        for c in sorted(depth):
            if not layout.occupied(f"Ceiling_{material}_C", (*_center(c), z)):
                layout.add(f"Ceiling_{material}_C", (*_center(c), z), role="floor")
    for c, dc in sorted(depth.items()):
        for d in DIRS:
            n = (c[0] + d[0], c[1] + d[1])
            if n not in depth or depth[n] != dc + 1 or dc >= layers:
                continue
            ring_mat = inner_material if (inner_material and dc + 1 == layers) else material
            (mx, my), yaw = _edge(c, d)
            shared = min(m.heights[c], m.heights[n])
            for k in range(shared):
                z = built.deck_z + kit.WALL_ON_FOUNDATION_Z + LEVEL * k
                if k == 0 and (c, n) in route_edges:
                    frame = layout.add(f"Doorframe_Short_{ring_mat}_C", (mx, my, z), yaw=yaw, role="honeycomb")
                    layout.add(f"Door_Short_{ring_mat}_C", (mx, my, z), yaw=yaw, role="door")
                    built.walls[(c, d, k)] = frame
                    info.doors += 1
                else:
                    built.walls[(c, d, k)] = layout.add(f"Wall_{ring_mat}_C", (mx, my, z), yaw=yaw, role="honeycomb")
                    info.walls += 1
            # The same ring under the deck, so the dead space is no way in.
            down = max(built.skirt(*pt) for pt in _edge_corners(c, d)) if built.surveyed and not built.open_below else dead_levels
            # A wall under a deck near the ground stands between pillars: nothing else holds it.
            for x, y in _edge_corners(c, d) if not built.open_below else ():
                for k in range(min(down, built.skirt(x, y))):
                    layout.add(f"Pillar_{material}_C", (x, y, built.deck_z + kit.PILLAR_UNDER_FOUNDATION_Z - LEVEL * k),
                               role="skirt")
            for k in range(down):
                layout.add(f"Wall_{material}_C", (mx, my, built.deck_z + kit.PILLAR_UNDER_FOUNDATION_Z - LEVEL * k),
                           yaw=yaw, role="honeycomb")
                info.walls += 1
    return info


# -- turrets on wall faces --------------------------------------------------------------------


@dataclass(frozen=True)
class SideStyle:
    z: float                 # usual height on the wall (from its pivot)
    face: float              # distance from the wall's pivot to its face
    rotation: Quat           # relative to the wall, for a turret on its +x face


def side_style(model: AttachmentModel, attachment: str, support: str) -> Optional[SideStyle]:
    """How `attachment` sits on a face of `support` (a wall or pillar), from real bases."""
    from .sockets import shape_key
    samples = [s.relation for (a, sh, mt), v in model.samples.items()
               if a == shape_key(attachment) and sh == shape_key(support) and mt is Mount.SIDE for s in v]
    plus = [r for r in samples if r.offset[0] > 1 and r.rotation.rotate((0.0, 0.0, 1.0))[0] > 0.7]
    if not plus:
        flipped = [r for r in samples if r.offset[0] < -1 and r.rotation.rotate((0.0, 0.0, 1.0))[0] < -0.7]
        plus = [type(r)((-r.offset[0], -r.offset[1], r.offset[2]), Quat.from_yaw(180.0) * r.rotation) for r in flipped]
    if not plus:
        return None
    zs = sorted(r.offset[2] for r in plus)
    z = zs[len(zs) // 2]
    best = min(plus, key=lambda r: abs(r.offset[2] - z))
    return SideStyle(z, abs(best.offset[0]), best.rotation)


def side_mount(layout: Layout, cls: str, support: int, style: SideStyle, sign: int, along: float = 0.0,
               role: str = "wall turret") -> int:
    """Put `cls` on the `sign` (+1 / -1 along the support's x) face of piece `support`."""
    s = layout.pieces[support]
    local = (style.face * sign, along, style.z)
    rel = style.rotation if sign > 0 else Quat.from_yaw(180.0) * style.rotation
    position = tuple(a + b for a, b in zip(s.position, s.rotation.rotate(local)))
    return layout.add(cls, position, rotation=s.rotation * rel, role=role, support=support)


# -- power ------------------------------------------------------------------------------------


def place_power(layout: Layout, turrets: Sequence[int], pockets: Sequence[int], fallback: Sequence[int],
                model: AttachmentModel, prefer_tek: bool, redundancy: int = 1, per_generator: int = 40,
                rng: Optional[random.Random] = None) -> List[int]:
    """Generators until every turret is in reach of `redundancy` of them (as far as there
    are places), and at least one per `per_generator` turrets: first on `pockets` (floors
    hidden inside the layers), spread apart, then on `fallback` floors and on free decks
    near turrets still out of reach (up a tall tower)."""
    from .generate import RANGE_MARGIN, TURRETS
    rng = rng or random.Random(0)
    if not turrets:
        return []
    need_tek = prefer_tek or any(layout.pieces[t].cls == TURRETS["tek"] for t in turrets)
    cls = "StorageBox_TekGenerator_C" if need_tek else "ElectricGenerator_C"
    reach = GENERATOR_RULES[cls].range - RANGE_MARGIN
    want = max(1, math.ceil(len(turrets) / max(1, per_generator)))
    pos = {t: layout.pieces[t].position for t in turrets}
    count = {t: 0 for t in turrets}
    placed: List[int] = []
    # Floors with something standing on them (a wall on the edge doesn't take the floor).
    used: Set[int] = {p.support for p in layout.pieces if p.support is not None and is_attachment(p.cls)}

    def gain(f: int) -> float:
        fp = layout.pieces[f].position
        served = sum(1 for t in turrets if count[t] < redundancy and math.dist(fp, pos[t]) <= reach)
        apart = min((math.dist(fp, layout.pieces[g].position) for g in placed), default=CELL * 10)
        return served + 0.002 * apart

    def add_from(candidates: List[int], until_count: bool) -> None:
        candidates = [c for c in dict.fromkeys(candidates) if c not in used]
        while candidates:
            if all(count[t] >= redundancy for t in turrets) and (not until_count or len(placed) >= want):
                return
            best = max(candidates, key=gain)
            candidates.remove(best)
            fp = layout.pieces[best].position
            if (not until_count or len(placed) >= want) and not any(count[t] < redundancy and math.dist(fp, pos[t]) <= reach for t in turrets):
                continue
            style = mount_style(model, cls, layout.pieces[best].cls, Mount.TOP)
            if style is None:
                continue
            placed.append(mount(layout, cls, best, style, role="generator"))
            used.add(best)
            for t in turrets:
                if math.dist(fp, pos[t]) <= reach:
                    count[t] += 1

    add_from(list(pockets), until_count=True)
    add_from(sorted(fallback, key=lambda f: math.hypot(*layout.pieces[f].position[:2])), until_count=not placed)
    if any(c == 0 for c in count.values()):
        decks = [p.key for p in layout.pieces if p.key not in used
                 and category_of(p.cls) in (Category.FOUNDATION, Category.CEILING) and 5 >= p.rotation.tilt]
        dark = [t for t in turrets if count[t] == 0]
        decks.sort(key=lambda k: min(math.dist(layout.pieces[k].position, pos[t]) for t in dark))
        add_from(decks[:200], until_count=False)
    return placed


# -- forcefield, Plant X, spikes --------------------------------------------------------------


def forcefield(layout: Layout, floors: Sequence[int]) -> Optional[int]:
    """A Tek forcefield on the first free floor of `floors` (the core)."""
    taken = {p.support for p in layout.pieces if p.support is not None}
    for f in floors:
        if f in taken:
            continue
        p = layout.pieces[f]
        z = SHIELD_ON.get(category_of(p.cls))
        if z is None:
            continue
        return layout.add(SHIELD, (p.position[0], p.position[1], p.position[2] + z), rotation=p.rotation,
                          role="forcefield", support=f)
    return None


def plant_turrets(layout: Layout, supports: Sequence[int], n: int, rng: random.Random) -> List[int]:
    """Up to `n` Plant Species X on free foundations or ceilings among `supports` (open
    deck and ledges), spread apart. They need no power."""
    from .generate import _spread
    taken = {p.support for p in layout.pieces if p.support is not None}
    free = [s for s in supports if s not in taken and category_of(layout.pieces[s].cls) in PLANT_ON]
    order = _spread([layout.pieces[s].position for s in free], n, rng)
    out = []
    for i in order:
        p = layout.pieces[free[i]]
        z = PLANT_ON[category_of(p.cls)]
        out.append(layout.add(PLANT, (p.position[0], p.position[1], p.position[2] + z),
                              rotation=p.rotation * Quat.from_yaw(rng.uniform(-180, 180)), role="plant turret",
                              support=free[i]))
    return out
