"""Building blocks for generated bases, on the grid of `build` (a layout's frame: the spot's
marker at the origin, x along its heading).

- `plinth`: the deck of foundations, raised by the dead space and closed underneath by
  pillars and a skirt of walls reaching into the ground, so nobody gets under it;
- `room`: walls around the deck, with a doorway;
- `roof`: ceilings on the walls, held up inside by pillars where it spans far;
- `crown`: thin pillars rising from the roof's edge, ringed by flat thin pillars that
  turrets go on;
- `tower`: a column of thin pillars with rings of flat thin pillars;
- `mount`: a turret, generator or box on a piece, placed as real bases have them.
"""
from __future__ import annotations

import math
import random
import statistics
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from .attachments import AttachmentModel, Mount, mount_of
from .build import CELL, HALF, LEVEL, Layout, kit
from .geometry import Quat, Vec3
from .sockets import Relation, shape_key


@dataclass
class Grid:
    """A rectangle of cells around the origin: cell (i, j) is centred at (i*300, j*300)."""
    nx: int
    ny: int

    @property
    def cells(self) -> List[Tuple[int, int]]:
        return [(i, j) for i in self.xs for j in self.ys]

    @property
    def xs(self) -> range:
        return range(-(self.nx // 2), self.nx - self.nx // 2)

    @property
    def ys(self) -> range:
        return range(-(self.ny // 2), self.ny - self.ny // 2)

    def corners(self) -> List[Tuple[float, float]]:
        """Every cell corner."""
        x0, x1 = self.xs[0] * CELL - HALF, self.xs[-1] * CELL + HALF
        y0, y1 = self.ys[0] * CELL - HALF, self.ys[-1] * CELL + HALF
        return [(x0 + a * CELL, y0 + b * CELL) for a in range(self.nx + 1) for b in range(self.ny + 1)]

    def perimeter_corners(self) -> List[Tuple[float, float]]:
        """Corners on the outline, in order around it."""
        x0, x1 = self.xs[0] * CELL - HALF, self.xs[-1] * CELL + HALF
        y0, y1 = self.ys[0] * CELL - HALF, self.ys[-1] * CELL + HALF
        out = [(x0 + a * CELL, y0) for a in range(self.nx)]
        out += [(x1, y0 + b * CELL) for b in range(self.ny)]
        out += [(x1 - a * CELL, y1) for a in range(self.nx)]
        out += [(x0, y1 - b * CELL) for b in range(self.ny)]
        return out

    def perimeter_edges(self) -> List[Tuple[Tuple[float, float], float]]:
        """The outline's edges: (middle, wall yaw); yaw 0 runs along y, 90 along x."""
        corners = self.perimeter_corners()
        out = []
        for a, b in zip(corners, corners[1:] + corners[:1]):
            mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            out.append((mid, 0.0 if abs(a[0] - b[0]) < 1 else 90.0))
        return out


@dataclass
class Plinth:
    deck_z: float
    deck: Dict[Tuple[int, int], int]   # cell -> foundation key
    keystone: int


def plinth(layout: Layout, grid: Grid, material: str, dead_levels: int = 1, skirt_into_ground: int = 1,
           keystone_cls: str = "Floor_Tek_C", inner_pillar_every: int = 2) -> Plinth:
    """A deck of foundations `dead_levels` walls above the marker, with pillars under its
    outline and every `inner_pillar_every` corners inside, and walls between the outline's
    pillars from the deck down to `skirt_into_ground` walls below the marker."""
    deck_z = LEVEL * dead_levels
    deck = {}
    for (i, j) in grid.cells:
        cls = keystone_cls if (i, j) == (0, 0) else f"Floor_{material}_C"
        deck[(i, j)] = layout.add(cls, (i * CELL, j * CELL, deck_z), role="deck")
    keystone = deck[(0, 0)]
    layout.keystone = keystone

    levels = dead_levels + skirt_into_ground
    outline = set(grid.perimeter_corners())
    pillar_xy = list(outline)
    for (x, y) in grid.corners():
        if (x, y) in outline:
            continue
        a, b = round((x + HALF) / CELL), round((y + HALF) / CELL)
        if inner_pillar_every and a % inner_pillar_every == 0 and b % inner_pillar_every == 0:
            pillar_xy.append((x, y))
    for (x, y) in pillar_xy:
        for k in range(levels):
            layout.add(f"Pillar_{material}_C", (x, y, deck_z + kit.PILLAR_UNDER_FOUNDATION_Z - LEVEL * k), role="skirt")
    for (mid, yaw) in grid.perimeter_edges():
        for k in range(levels):
            layout.add(f"Wall_{material}_C", (mid[0], mid[1], deck_z + kit.PILLAR_UNDER_FOUNDATION_Z - LEVEL * k),
                       yaw=yaw, role="skirt")
    return Plinth(deck_z, deck, keystone)


def room(layout: Layout, grid: Grid, deck_z: float, material: str, levels: int = 1, door: bool = True) -> float:
    """Walls on the deck's outline, `levels` high, with a doorframe and door in the middle
    of the front (+x) side. Returns the height of the walls' top."""
    edges = grid.perimeter_edges()
    front = max((e for e in edges if e[1] == 0.0), key=lambda e: (e[0][0], -abs(e[0][1])))
    for k in range(levels):
        z = deck_z + kit.WALL_ON_FOUNDATION_Z + LEVEL * k
        for (mid, yaw) in edges:
            if door and k == 0 and (mid, yaw) == front:
                layout.add(f"Doorframe_Short_{material}_C", (mid[0], mid[1], z), yaw=yaw, role="wall")
                layout.add(f"Door_Short_{material}_C", (mid[0], mid[1], z), yaw=yaw, role="door")
            else:
                layout.add(f"Wall_{material}_C", (mid[0], mid[1], z), yaw=yaw, role="wall")
    return deck_z + kit.WALL_ON_FOUNDATION_Z + LEVEL * (levels - 1) + kit.CEILING_ON_WALL_Z


def roof(layout: Layout, grid: Grid, deck_z: float, top_z: float, material: str, levels: int,
         pillar_every: int = 3) -> Dict[Tuple[int, int], int]:
    """Ceilings over every cell at `top_z`, and pillars from the deck to the roof at
    interior corners every `pillar_every` cells (ceilings only span so far)."""
    ceilings = {(i, j): layout.add(f"Ceiling_{material}_C", (i * CELL, j * CELL, top_z), role="roof")
                for (i, j) in grid.cells}
    outline = set(grid.perimeter_corners())
    for (x, y) in grid.corners():
        if (x, y) in outline:
            continue
        a, b = round((x + HALF) / CELL), round((y + HALF) / CELL)
        if pillar_every and a % pillar_every == 0 and b % pillar_every == 0:
            for k in range(levels):
                layout.add(f"Pillar_{material}_C", (x, y, deck_z + kit.PILLAR_ON_FOUNDATION_Z + LEVEL * k), role="column")
    return ceilings


def crown(layout: Layout, grid: Grid, roof_z: float, material: str, levels: int = 1, every: int = 1) -> List[int]:
    """Thin pillars on the roof's outline (`levels` high) and a ring of flat thin pillars
    on their tops. Returns the ring's flat pillars (where turrets go)."""
    corners = grid.perimeter_corners()
    base_z = roof_z + kit.WALL_ON_CEILING_Z
    for (x, y) in corners:
        for k in range(levels):
            layout.add(f"Pillar_Thin_{material}_C", (x, y, base_z + LEVEL * k), role="crown")
    ring_z = base_z + LEVEL * (levels - 1) + kit.BEAM_ON_THIN_PILLAR[2]
    return [layout.add(f"Pillar_Flat_Thin_{material}_C", (mid[0], mid[1], ring_z), yaw=yaw, role="ring")
            for (mid, yaw) in grid.perimeter_edges()]


def tower(layout: Layout, material: str, levels: int, rings: Sequence[int], span: int = 1,
          deck_z: float = 0.0, arms: bool = True) -> Tuple[int, List[int]]:
    """A tower on a single foundation (the keystone) at `deck_z`: thin pillars on its four
    corners `levels` high, a ring of flat thin pillars around their tops at each level in
    `rings` (1 = the first level), with arms sticking out one cell from each corner when
    `arms`. Returns the keystone and the flat pillars (where turrets go)."""
    g = Grid(span, span)
    keystone = layout.add("Floor_Tek_C", (0.0, 0.0, deck_z), role="deck")
    layout.keystone = keystone
    corners = g.perimeter_corners()
    for (x, y) in corners:
        for k in range(levels):
            layout.add(f"Pillar_Thin_{material}_C", (x, y, deck_z + kit.PILLAR_ON_FOUNDATION_Z + LEVEL * k), role="tower")
    beams = []
    for level in rings:
        z = deck_z + kit.PILLAR_ON_FOUNDATION_Z + LEVEL * (level - 1) + kit.BEAM_ON_THIN_PILLAR[2]
        for (mid, yaw) in g.perimeter_edges():
            beams.append(layout.add(f"Pillar_Flat_Thin_{material}_C", (mid[0], mid[1], z), yaw=yaw, role="ring"))
        if arms:
            # From each corner, one flat pillar outwards along x and one along y.
            for (x, y) in corners:
                sx, sy = math.copysign(1, x), math.copysign(1, y)
                beams.append(layout.add(f"Pillar_Flat_Thin_{material}_C", (x + sx * HALF, y, z), yaw=90.0, role="arm"))
                beams.append(layout.add(f"Pillar_Flat_Thin_{material}_C", (x, y + sy * HALF, z), yaw=0.0, role="arm"))
    return keystone, beams


# -- attachments ------------------------------------------------------------------------------


@dataclass(frozen=True)
class MountStyle:
    """How an attachment sits on a support shape: its height above the support's pivot and
    its rotation relative to it (the most common in real bases), and where along the
    support it can go."""
    z: float
    rotation: Quat
    spread: Tuple[float, float, float, float]  # x0, x1, y0, y1 in the support's frame


def mount_style(model: AttachmentModel, attachment: str, support: str, mount: Mount) -> Optional[MountStyle]:
    samples = [s.relation for (a, sh, m), v in model.samples.items()
               if a == shape_key(attachment) and sh == shape_key(support) and m == mount for s in v]
    if not samples:
        return None
    z = statistics.median(r.offset[2] for r in samples)
    tilt_like = sorted(samples, key=lambda r: abs(r.offset[2] - z))[0].rotation
    xs = sorted(r.offset[0] for r in samples)
    ys = sorted(r.offset[1] for r in samples)
    cut = max(0, len(samples) // 20)
    return MountStyle(z, tilt_like, (xs[cut], xs[-1 - cut], ys[cut], ys[-1 - cut]))


def mount(layout: Layout, cls: str, support: int, style: MountStyle, at: Tuple[float, float] = (0.0, 0.0),
          yaw: float = 0.0, role: str = "turret") -> int:
    """Put `cls` on piece `support` (layout key), `at` (x, y in the support's frame), with the
    style's height and tilt, turned by `yaw` about the support's up axis."""
    s = layout.pieces[support]
    local = (min(max(at[0], style.spread[0]), style.spread[1]), min(max(at[1], style.spread[2]), style.spread[3]), style.z)
    offset = s.rotation.rotate(local)
    position = tuple(a + b for a, b in zip(s.position, offset))
    rotation = s.rotation * Quat.from_yaw(yaw) * style.rotation
    return layout.add(cls, position, rotation=rotation, role=role, support=support)
