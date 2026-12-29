"""Genomes: every parameter that shapes a generated base, as numbers from 0 to 1, so bases
can be tuned, blended and searched (a score model can learn which genomes play well), plus
the massings and extra features they drive: noise-carved footprints, spiky heightfields,
overhangs, stilts, triangle fringes and stacked crowns.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, replace
from typing import Dict, List, Optional, Set, Tuple

from .arch import (DIRS, FORT_SHAPES, ROUND_SHAPES, SHAPES, Built, Cell, Massing, Style, _center, _connected, _edge_corners, _rect,
                   _roof_z, footprint, mirror)
from .build import LEVEL, Layout, Snapper, kit


@dataclass(frozen=True)
class Genome:
    """size: how much of the spot (and the tier's size) is used
    noise: 0 = grammar shapes (rect, L, T, U, ring...), 1 = footprints carved from noise
    fill: how much of the area noise keeps
    grain: noise scale: 0 = big smooth lobes, 1 = ragged and broken
    height: how far heights rise above the tier's base
    spikiness: 0 = a smooth heightfield, 1 = single cells shooting up
    symmetry: chance of a mirrored massing
    solidity: 0 = a skeleton of pillars and beams, 1 = walls and floors
    windows, battlements, railings, balconies, spires, pylons, hats, crowns: feature weights
    overhang: upper floors stepping out over the lower ones
    stilts: how high the deck stands (open underneath beyond the first wall)
    fringe: triangle foundations and ceilings on the outline (star shapes)
    materials: how readily upper levels switch material
    interior: share of the turrets that go inside, in rooms big enough to hold them
    layers: how deep the honeycomb around the vault goes, within the tier's range
    route: chance of a breach route: doors instead of walls through every layer on one
           side, watched by inside turrets (a raid path that's cheaper but deadlier)
    yard: chance of a compound: a curtain wall with corner towers round an open yard and a
          keep in the middle (where the spot is big enough)
    bastions: chance of a star-fort footprint (diamond points at the corners or sides)
    roundness: chance of a round footprint (circle, diamond, octagon)
    ledges: turret ledges on the walls at mid height
    wallguns: share of the turrets mounted on wall faces (side mounts)
    outposts: turret towers standing apart from the base: never below 0.25, always from 0.55, more of them higher up
    standoff: how far from the base those towers stand
    """
    size: float = 0.7
    noise: float = 0.2
    fill: float = 0.6
    grain: float = 0.3
    height: float = 0.4
    spikiness: float = 0.3
    symmetry: float = 0.5
    solidity: float = 0.9
    windows: float = 0.3
    battlements: float = 0.4
    railings: float = 0.3
    balconies: float = 0.3
    spires: float = 0.3
    pylons: float = 0.3
    hats: float = 0.3
    crowns: float = 0.6
    overhang: float = 0.1
    stilts: float = 0.0
    fringe: float = 0.1
    materials: float = 0.3
    interior: float = 0.3
    layers: float = 0.5
    route: float = 0.5
    yard: float = 0.15
    bastions: float = 0.15
    roundness: float = 0.15
    ledges: float = 0.5
    wallguns: float = 0.3
    outposts: float = 0.4
    standoff: float = 0.4

    @staticmethod
    def fields() -> List[str]:
        return list(Genome.__dataclass_fields__)

    def as_dict(self) -> Dict[str, float]:
        return {f: round(getattr(self, f), 4) for f in self.fields()}

    @staticmethod
    def from_dict(d: Dict[str, float]) -> "Genome":
        return Genome(**{k: float(min(1.0, max(0.0, v))) for k, v in d.items() if k in Genome.__dataclass_fields__})

    @staticmethod
    def random(rng: random.Random) -> "Genome":
        return Genome(**{f: rng.random() for f in Genome.fields()})

    def blend(self, other: "Genome", t: float) -> "Genome":
        """`t` of the way from this genome to `other`."""
        return Genome(**{f: (1 - t) * getattr(self, f) + t * getattr(other, f) for f in self.fields()})

    def with_(self, **changes: float) -> "Genome":
        return replace(self, **changes)


PRESETS: Dict[str, Genome] = {
    "keep": Genome(size=0.8, noise=0.1, height=0.6, spikiness=0.7, symmetry=0.8, battlements=0.9, pylons=0.7,
                   hats=0.4, crowns=0.4, windows=0.15, interior=0.5),
    "industrial": Genome(size=0.8, noise=0.3, height=0.5, spikiness=0.4, symmetry=0.3, railings=0.7, balconies=0.6,
                         spires=0.3, crowns=0.8, windows=0.4, materials=0.6),
    "temple": Genome(size=0.8, noise=0.0, height=0.8, spikiness=0.0, symmetry=1.0, hats=0.8, railings=0.5,
                     battlements=0.3, crowns=0.5, windows=0.2),
    "bunker": Genome(size=0.9, noise=0.1, height=0.1, spikiness=0.1, symmetry=0.8, windows=0.0, battlements=0.5,
                     crowns=0.8, pylons=0.4, interior=0.6),
    "skeleton": Genome(size=0.6, noise=0.3, height=0.8, spikiness=0.6, solidity=0.0, spires=0.8, crowns=1.0,
                       pylons=0.5, battlements=0.0, railings=0.0, hats=0.0),
    "mushroom": Genome(size=0.5, noise=0.2, height=0.7, spikiness=0.2, symmetry=0.9, overhang=0.9, railings=0.7,
                       balconies=0.9, crowns=0.6),
    "stilts": Genome(size=0.6, noise=0.2, height=0.3, stilts=0.8, railings=0.8, crowns=0.8, pylons=0.5),
    "star": Genome(size=0.7, noise=0.1, symmetry=1.0, fringe=0.9, height=0.4, spikiness=0.5, crowns=0.7, hats=0.5),
    "citadel": Genome(size=1.0, noise=0.0, height=0.6, spikiness=0.2, symmetry=1.0, yard=1.0, battlements=0.8,
                      crowns=0.5, spires=0.1, pylons=0.2, ledges=0.7, layers=0.7, route=0.8, wallguns=0.4, interior=0.5),
    "starfort": Genome(size=0.9, noise=0.0, height=0.3, spikiness=0.2, symmetry=1.0, bastions=1.0, battlements=0.7,
                       crowns=0.4, spires=0.1, pylons=0.1, ledges=0.8, layers=0.6, wallguns=0.5),
    "rotunda": Genome(size=0.8, noise=0.0, height=0.6, spikiness=0.0, symmetry=1.0, roundness=1.0, railings=0.6,
                      battlements=0.4, crowns=0.6, spires=0.2, pylons=0.1, hats=0.2, ledges=0.8, layers=0.6, wallguns=0.4),
    "vaultkeep": Genome(size=0.9, noise=0.05, height=0.3, spikiness=0.1, symmetry=0.9, windows=0.0, battlements=0.6,
                        crowns=0.6, spires=0.0, pylons=0.2, hats=0.1, ledges=0.6, layers=1.0, route=1.0, interior=0.7,
                        wallguns=0.5),
    "sentinels": Genome(size=0.7, noise=0.1, height=0.6, spikiness=0.2, symmetry=0.9, battlements=0.6, crowns=0.7,
                        spires=0.1, pylons=0.2, hats=0.2, ledges=0.6, layers=0.7, interior=0.4, wallguns=0.4,
                        outposts=1.0, standoff=0.6),
    "chaos": Genome(size=0.9, noise=0.9, fill=0.5, grain=0.8, height=0.9, spikiness=0.8, symmetry=0.1,
                    solidity=0.6, windows=0.5, battlements=0.5, railings=0.5, balconies=0.6, spires=0.7, pylons=0.6,
                    hats=0.5, crowns=0.7, overhang=0.5, stilts=0.4, fringe=0.6, materials=0.8, interior=0.5),
}


def genome_for(rng: random.Random, style: Optional[str] = None, creativity: float = 0.5) -> Tuple[str, Genome]:
    """A preset (named, or picked at random), pulled `creativity` of the way towards a
    random genome: 0 keeps the preset, 1 is anything goes."""
    name = style or rng.choice(sorted(PRESETS))
    return name, PRESETS[name].blend(Genome.random(rng), max(0.0, min(1.0, creativity)))


def genome_from_picks(picks: List[Dict[str, float]], rng: random.Random, creativity: float = 0.5,
                      disliked: Optional[List[Dict[str, float]]] = None) -> Genome:
    """A genome near the picked ones: one of them (or a blend of two) nudged towards a
    random genome by `creativity` / 2, then pushed a little away from the nearest
    `disliked` genome. Picks are genome dicts as galleries and records keep them."""
    if not picks:
        return Genome.random(rng)
    a = Genome.from_dict(rng.choice(picks))
    if len(picks) > 1 and rng.random() < 0.5:
        a = a.blend(Genome.from_dict(rng.choice(picks)), rng.random())
    g = a.blend(Genome.random(rng), max(0.0, min(1.0, creativity)) / 2)
    if disliked:
        far = min((Genome.from_dict(d) for d in disliked),
                  key=lambda d: sum((getattr(d, f) - getattr(g, f)) ** 2 for f in Genome.fields()))
        g = Genome.from_dict({f: getattr(g, f) + 0.2 * (getattr(g, f) - getattr(far, f)) for f in Genome.fields()})
    return g


def value_noise(seed: int, scale: float):
    """Smooth 2D value noise over cells, 0..1."""
    def lattice(i: int, j: int) -> float:
        return random.Random((seed * 73856093) ^ (i * 19349663) ^ (j * 83492791)).random()

    def at(x: float, y: float) -> float:
        x, y = x * scale, y * scale
        i, j = math.floor(x), math.floor(y)
        fx, fy = x - i, y - j
        sx, sy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
        a = lattice(i, j) + sx * (lattice(i + 1, j) - lattice(i, j))
        b = lattice(i, j + 1) + sx * (lattice(i + 1, j + 1) - lattice(i, j + 1))
        return a + sy * (b - a)
    return at


def plan(nx: int, ny: int, base: int, extra: int, g: Genome, rng: random.Random) -> Massing:
    """A massing from a genome: footprint from grammar shapes or noise, heights from a
    smooth or spiky heightfield, mirrored when symmetric."""
    nx = max(1, round(nx * (0.5 + 0.5 * g.size)))
    ny = max(1, round(ny * (0.5 + 0.5 * g.size)))
    seed = rng.randrange(1 << 30)
    if min(nx, ny) >= 7 and rng.random() < g.yard:
        return compound(nx, ny, base, extra, g, rng)
    fort = rng.random() < g.bastions and min(nx, ny) >= 5
    round_ = not fort and rng.random() < g.roundness and min(nx, ny) >= 3
    if fort or round_:
        shape = rng.choice(FORT_SHAPES if fort else ROUND_SHAPES)
        cells = footprint(shape, nx, ny, rng)
    elif rng.random() < g.noise:
        carve = value_noise(seed, 0.15 + 0.7 * g.grain)
        area = _rect(nx, ny)
        threshold = 1.0 - g.fill
        # Lower the bar until the part around the keystone takes at least a third of the area.
        while True:
            cells = _connected({c for c in area if carve(*c) >= threshold or c == (0, 0)})
            if len(cells) >= len(area) / 3 or threshold <= 0:
                break
            threshold -= 0.05
        shape = "noise"
    else:
        shape = rng.choice(SHAPES)
        cells = footprint(shape, nx, ny, rng)
    cells = _connected(cells)
    symmetric = rng.random() < g.symmetry and shape not in FORT_SHAPES + ROUND_SHAPES
    if symmetric:
        mirrored = _connected({c for c in mirror(cells) if abs(c[1]) <= max(ny // 2, 1)})
        if len(mirrored) >= len(cells) * 0.6:
            cells = mirrored
    lift = value_noise(seed + 1, 0.25 + 0.5 * g.grain)
    top = round(extra * (0.2 + g.height))
    h: Dict[Cell, int] = {}
    for c in sorted(cells):
        spike = 1.0 if rng.random() < 0.15 * g.spikiness else 0.0
        v = (1 - g.spikiness) * lift(*c) + g.spikiness * spike
        h[c] = max(1, base + round(top * v))
    if shape in FORT_SHAPES:
        # The points stand a storey or two above the core: bastion towers.
        core = max(1, nx // 2 - 1)
        for c in h:
            if max(abs(c[0]), abs(c[1])) >= core:
                h[c] = h[c] + 1 + (rng.random() < g.height)
    if symmetric or shape in FORT_SHAPES + ROUND_SHAPES:
        for (i, j) in list(h):
            for twin in ((i, -j), (-i, j), (-i, -j)) if shape in FORT_SHAPES + ROUND_SHAPES else ((i, -j),):
                if twin in h:
                    h[(i, j)] = h[twin] = max(h[(i, j)], h[twin])
    return Massing(cells, h, shape, "spiky" if g.spikiness > 0.5 else "smooth")


def compound(nx: int, ny: int, base: int, extra: int, g: Genome, rng: random.Random) -> Massing:
    """A walled compound: a curtain wall one cell thick round the outline with towers at
    its corners (and the middles of long sides), an open yard inside it, and a keep in the
    middle rising above the curtain. The yard is deck only (height 0)."""
    hx, hy = nx // 2, ny // 2
    yard = 1 + (min(nx, ny) >= 11 and rng.random() < 0.5)
    curtain = max(1, base - 1 + (rng.random() < 0.5))
    keep_h = base + round(extra * (0.3 + 0.7 * g.height))
    tower_h = curtain + 1 + (rng.random() < 0.6)
    keep_shape = rng.choice(("rect", "rect", "octo", "plus", "circle"))
    kx, ky = max(1, 2 * (hx - yard) - 1), max(1, 2 * (hy - yard) - 1)
    keep = footprint(keep_shape, kx, ky, rng)
    cells: Set[Cell] = set()
    h: Dict[Cell, int] = {}
    for i in range(-hx, hx + 1):
        for j in range(-hy, hy + 1):
            c = (i, j)
            ring = abs(i) == hx or abs(j) == hy
            if ring:
                corner = abs(i) == hx and abs(j) == hy
                side_mid = (abs(i) == hx and j == 0 and ny >= 9) or (abs(j) == hy and i == 0 and nx >= 9)
                h[c] = tower_h if corner or side_mid else curtain
            elif c in keep:
                lift = 1 if (abs(i) + abs(j) == 0 and rng.random() < g.spikiness) else 0
                h[c] = keep_h + lift
            else:
                h[c] = 0
            cells.add(c)
    return Massing(cells, h, f"compound/{keep_shape}", "towers")


def style_of(g: Genome) -> Style:
    """The feature chances and wall choices a genome stands for."""
    return Style("genome", {}, {}, {
        "battlements": g.battlements, "railings": g.railings, "balconies": max(g.balconies, g.overhang),
        "crown": g.crowns, "spires": g.spires, "pylons": g.pylons, "hats": g.hats, "ledges": g.ledges,
    }, windows=g.windows, symmetry=g.symmetry, material_shift=g.materials, solid=g.solidity >= 0.35)


def fringe(layout: Layout, snap: Snapper, m: Massing, built: Built, material: str, rng: random.Random,
           share: float) -> int:
    """Triangle foundations on the deck's outline and triangle ceilings on exposed roof edges. Where the deck is raised, under
    the outer tip of each foundation goes a stack of pillars into the ground (its other two corners stand on the deck's own)
    and walls under its two outer sides, open where the deck's own skirt is (stilts): the game lets nobody place a
    foundation in the air."""
    n = 0
    for c in sorted(m.cells):
        x, y = _center(c)
        for d in DIRS:
            if (c[0] + d[0], c[1] + d[1]) in m.cells or rng.random() > share:
                continue
            at = (x + d[0] * 280, y + d[1] * 280, built.deck_z)
            tip = (x + d[0] * (280 + 130), y + d[1] * (280 + 130))
            if snap.place(built.deck[c], f"BP_TriFoundation_{material}_C", at, role="fringe") is not None:
                n += 1
                for k in range(built.skirt(*tip)):
                    leg = (*tip, built.deck_z + kit.PILLAR_UNDER_FOUNDATION_Z - LEVEL * k)
                    if not layout.occupied(f"Pillar_{material}_C", leg):
                        layout.add(f"Pillar_{material}_C", leg, role="leg")
                for corner in _edge_corners(c, d):
                    side = ((corner[0] + tip[0]) / 2, (corner[1] + tip[1]) / 2)
                    yaw = math.degrees(math.atan2(tip[1] - corner[1], tip[0] - corner[0])) - 90.0     # a wall runs along y
                    for k in range(built.open_below, max(built.skirt(*corner), built.skirt(*tip))):
                        layout.add(f"Wall_{material}_C", (*side, built.deck_z + kit.PILLAR_UNDER_FOUNDATION_Z - LEVEL * k),
                                   yaw=yaw, role="leg")
            if c in built.roofs:
                z = _roof_z(built, m, c)
                n += snap.place(built.roofs[c], f"BP_TriCeiling_{material}_C", (at[0], at[1], z), role="fringe") is not None
    return n


def stacked_crowns(layout: Layout, built: Built, material: str, extra_rings: int) -> int:
    """More rings of flat thin pillars above the crown, on taller thin pillars."""
    pillars = [p for p in layout.pieces if p.role == "crown"]
    if not pillars or extra_rings <= 0:
        return 0
    top = max(p.position[2] for p in pillars)
    tops = [p for p in pillars if abs(p.position[2] - top) < 1]
    rings = [p for p in layout.pieces if p.role == "ring" and abs(p.position[2] - (top + kit.BEAM_ON_THIN_PILLAR[2])) < 1]
    n = 0
    for r in range(1, extra_rings + 1):
        for p in tops:
            layout.add(p.cls, (p.position[0], p.position[1], top + LEVEL * r), role="crown")
        for ring in rings:
            pos = (ring.position[0], ring.position[1], ring.position[2] + LEVEL * r)
            built.mounts.append(layout.add(ring.cls, pos, rotation=ring.rotation, role="ring"))
            n += 1
    return n
