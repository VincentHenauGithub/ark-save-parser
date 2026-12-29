"""Floating tek reward hubs: platforms in the sky lined with pin-locked vaults, reached
through a public tek teleporter. Players who earned a pin teleport in and open their vault.

A design is a function `(Hub) -> None` that lays out decks, ramps, walls, spires and roots
on the grid of `build` and puts vaults on deck edges (one per edge cell: a vault is ~205 uu
wide, its back on local +x). `Hub.finish` turns the layout into world pieces with every
snap link derived from the geometry, and power links from the teleporter to the tek
generator. `Hub.pins` holds the pin of every vault.

Grid (layout frame, cell (i, j) centred at (300 i, 300 j)):
- a foundation deck ("F") at pivot z has its top at z + 50; a ceiling deck ("C") at z;
- things standing on a deck sit 10 uu above its top; railings 50 above it; walls 150;
- a metal ramp climbs 150 over one cell (pivot at its middle, uphill along local +x), so
  two ramps lift one level (300) onto a ceiling three cells on.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional, Set, Tuple
from uuid import UUID

from .build import CELL, Layout
from .corpus import Edge, EdgeKind, Piece
from .geometry import Frame

Cell = Tuple[int, int]
DIRS: Dict[Cell, float] = {(1, 0): 0.0, (0, 1): 90.0, (-1, 0): 180.0, (0, -1): 270.0}

FLOOR, CEILING = "Floor_Tek_C", "Ceiling_Tek_C"
WALL, GLASS, HALF_WALL = "Wall_Tek_C", "Greenhouse_Wall_C", "StructureBP_Wall_Half_Tek_C"
RAIL, RAMP = "Railing_Tek_C", "Ramp_Metal_C"
PILLAR, THIN, BEAM = "Pillar_Tek_C", "Pillar_Thin_Tek_C", "Pillar_Flat_Thin_Tek_C"
VAULT, TELEPORTER, GENERATOR, SIGN = ("StorageBox_Huge_C", "TekTeleporterSmall_C", "StorageBox_TekGenerator_C",
                                      "Sign_Large_Metal_C")
VAULT_BACK = 125.0   # vault pivot to the edge behind it


def add(a: Cell, b: Cell, k: int = 1) -> Cell:
    return (a[0] + k * b[0], a[1] + k * b[1])


def disc(r: float, r_in: float = -1.0, centre: Tuple[float, float] = (0.0, 0.0)) -> Set[Cell]:
    """Cells whose centre is within `r` cells of `centre` and not within `r_in`."""
    n = int(math.ceil(r)) + 1
    cx, cy = centre
    return {(i, j) for i in range(int(cx) - n, int(cx) + n + 1) for j in range(int(cy) - n, int(cy) + n + 1)
            if r_in < math.hypot(i - cx, j - cy) <= r}


def rect(x0: int, x1: int, y0: int, y1: int) -> Set[Cell]:
    return {(i, j) for i in range(x0, x1 + 1) for j in range(y0, y1 + 1)}


@dataclass
class Deck:
    cells: Set[Cell]
    z: float              # pivot of its pieces
    kind: str = "F"       # F: foundations, C: ceilings

    @property
    def top(self) -> float:
        return self.z + (50.0 if self.kind == "F" else 0.0)

    @property
    def item_z(self) -> float:
        return self.top + 10.0

    def exposed(self) -> List[Tuple[Cell, Cell]]:
        """Edges with no deck cell on the other side: (cell, outward direction)."""
        return [(c, d) for c in sorted(self.cells) for d in DIRS if add(c, d) not in self.cells]


@dataclass
class Hub:
    name: str
    seed: int = 0
    layout: Layout = field(default_factory=lambda: Layout(Frame((0.0, 0.0, 0.0))))
    decks: List[Deck] = field(default_factory=list)
    vaults: List[int] = field(default_factory=list)
    teleporter: Optional[int] = None
    generators: List[int] = field(default_factory=list)
    sign: Optional[int] = None
    texts: Dict[int, str] = field(default_factory=dict)            # sign -> its text
    arrival: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    busy: Set[Tuple[Cell, int]] = field(default_factory=set)      # (cell, round top): items, ramps
    edges_used: Set[Tuple[int, int, int]] = field(default_factory=set)
    rng: random.Random = field(init=False)

    def __post_init__(self):
        self.rng = random.Random(self.seed)

    # -- structure -------------------------------------------------------------------------

    def deck(self, cells: Iterable[Cell], z: float = 0.0, kind: str = "F") -> Deck:
        d = Deck(set(cells), z, kind)
        for (i, j) in sorted(d.cells):
            k = self.layout.add(FLOOR if kind == "F" else CEILING, (i * CELL, j * CELL, z), role="deck")
            if self.layout.keystone is None:
                self.layout.keystone = k
        self.decks.append(d)
        return d

    def _edge(self, deck_top: float, c: Cell, d: Cell, level: int = 0) -> Optional[Tuple[float, float, float]]:
        x, y = c[0] * CELL + d[0] * CELL / 2, c[1] * CELL + d[1] * CELL / 2
        key = (round(x), round(y), round(deck_top + level * 300))
        if key in self.edges_used:
            return None
        self.edges_used.add(key)
        return (x, y, 0.0 if d[0] else 90.0)

    def joined(self, deck: Deck, c: Cell, d: Cell) -> bool:
        """Whether edge (c, d) leads onto another deck at the same height (a bridge, say)."""
        n = add(c, d)
        return any(o is not deck and round(o.top) == round(deck.top) and n in o.cells for o in self.decks)

    def reserve(self, deck: Deck, c: Cell, d: Cell) -> None:
        """Keep an edge open (a stair or bridge passes there)."""
        self._edge(deck.top, c, d)

    def rails(self, deck: Deck, edges: Optional[Iterable[Tuple[Cell, Cell]]] = None) -> None:
        for c, d in (deck.exposed() if edges is None else edges):
            if self.joined(deck, c, d):
                continue
            e = self._edge(deck.top, c, d)
            if e:
                self.layout.add(RAIL, (e[0], e[1], deck.top + 50), yaw=e[2], role="rail")

    def wall(self, deck: Deck, c: Cell, d: Cell, cls: str = WALL, level: int = 0) -> None:
        e = self._edge(deck.top, c, d, level)
        if e:
            self.layout.add(cls, (e[0], e[1], deck.top + 150 + 300 * level), yaw=e[2], role="wall")

    def walls(self, deck: Deck, edges: Iterable[Tuple[Cell, Cell]], levels: int = 1,
              pick: Callable[[Cell, Cell, int], str] = lambda c, d, k: WALL) -> None:
        for c, d in edges:
            for k in range(levels):
                self.wall(deck, c, d, pick(c, d, k), k)

    def crenellate(self, deck: Deck, edges: Optional[Iterable[Tuple[Cell, Cell]]] = None) -> None:
        """Half walls on every other half of each edge: battlements."""
        for c, d in (deck.exposed() if edges is None else edges):
            e = self._edge(deck.top, c, d)
            if not e:
                continue
            t = (-d[1], d[0])
            side = 1 if (c[0] + c[1]) % 2 else -1
            self.layout.add(HALF_WALL, (e[0] + t[0] * 75 * side, e[1] + t[1] * 75 * side, deck.top + 75),
                            yaw=e[2], role="battlement")

    def ramps(self, deck: Deck, c: Cell, d: Cell, up: bool = True, landing: Optional[str] = "C") -> Deck:
        """Two ramps from deck cell `c` along `d`, a level up (or down), and the landing cell
        three cells on (a ceiling, or a foundation with landing="F"; None: no landing piece)."""
        sign = 1 if up else -1
        yaw = DIRS[d] if up else DIRS[(-d[0], -d[1])]
        for k, rise in ((1, 75), (2, 225)):
            cell = add(c, d, k)
            self.layout.add(RAMP, (cell[0] * CELL, cell[1] * CELL, deck.top + sign * rise), yaw=yaw, role="ramp")
            self.busy.add((cell, round(deck.top)))
        top = deck.top + sign * 300
        end = add(c, d, 3)
        if landing is None:
            return Deck({end}, top, "C")
        return self.deck({end}, top if landing == "C" else top - 50, landing)

    def roots(self, deck: Deck, corners: Iterable[Tuple[float, float]], depth: Callable[[], int]) -> None:
        """Pillars hanging under the deck's corners, `depth()` levels each."""
        under = deck.z - 100 if deck.kind == "F" else deck.z - 150
        for (x, y) in corners:
            for k in range(depth()):
                self.layout.add(PILLAR, (x, y, under - 300 * k), role="root")

    def corners(self, cells: Iterable[Cell]) -> List[Tuple[float, float]]:
        out = set()
        for (i, j) in cells:
            for sx in (-1, 1):
                for sy in (-1, 1):
                    out.add((i * CELL + sx * CELL / 2, j * CELL + sy * CELL / 2))
        return sorted(out)

    def spire(self, deck: Deck, corner: Tuple[float, float], levels: int, arms_every: int = 3,
              cls: str = THIN) -> None:
        """Thin pillars stacked from a deck corner, with beam crosses every few levels."""
        x, y = corner
        for k in range(levels):
            z = deck.top + 150 + 300 * k
            self.layout.add(cls, (x, y, z), role="spire")
            if arms_every and (k + 1) % arms_every == 0 or k == levels - 1:
                for (ax, ay, yaw) in ((150, 0, 90.0), (-150, 0, 90.0), (0, 150, 0.0), (0, -150, 0.0)):
                    self.layout.add(BEAM, (x + ax, y + ay, z + 150), yaw=yaw, role="spire")

    def columns(self, deck: Deck, corners: Iterable[Tuple[float, float]], levels: int) -> None:
        for (x, y) in corners:
            for k in range(levels):
                self.layout.add(PILLAR, (x, y, deck.top + 150 + 300 * k), role="column")

    # -- things on the decks ---------------------------------------------------------------

    def free(self, deck: Deck, c: Cell) -> bool:
        return c in deck.cells and (c, round(deck.top)) not in self.busy

    def vault(self, deck: Deck, c: Cell, d: Cell) -> Optional[int]:
        """A vault on cell `c` with its back to edge `d` (its door facing into the cell)."""
        if not self.free(deck, c):
            return None
        self.busy.add((c, round(deck.top)))
        x = c[0] * CELL + d[0] * (CELL / 2 - VAULT_BACK)
        y = c[1] * CELL + d[1] * (CELL / 2 - VAULT_BACK)
        k = self.layout.add(VAULT, (x, y, deck.item_z), yaw=DIRS[d], role="vault")
        self.vaults.append(k)
        return k

    def vault_edges(self, deck: Deck, edges: Iterable[Tuple[Cell, Cell]], every: int = 1,
                    rail_rest: bool = True) -> int:
        """Vaults along these edges (one per cell; every `every`-th), railings on the rest."""
        placed, rest = 0, []
        edges = [(c, d) for c, d in edges if not self.joined(deck, c, d)]
        for n, (c, d) in enumerate(edges):
            if n % every == 0 and self.vault(deck, c, d) is not None:
                self._edge(deck.top, c, d)  # nothing else on that edge
                placed += 1
            else:
                rest.append((c, d))
        if rail_rest:
            self.rails(deck, rest)
        return placed

    def item(self, cls: str, deck: Deck, c: Cell, yaw: float = 0.0, role: str = "item") -> int:
        self.busy.add((c, round(deck.top)))
        return self.layout.add(cls, (c[0] * CELL, c[1] * CELL, deck.item_z), yaw=yaw, role=role)

    def arrive(self, deck: Deck, c: Cell, facing: Cell = (1, 0)) -> None:
        """The public teleporter on cell `c`, and where a player lands next to it."""
        self.teleporter = self.item(TELEPORTER, deck, c, DIRS[facing], role="teleporter")
        a = add(c, facing)
        self.arrival = (a[0] * CELL, a[1] * CELL, deck.top + 120)

    def generator(self, deck: Deck, c: Cell) -> None:
        self.generators.append(self.item(GENERATOR, deck, c, role="generator"))

    def name_sign(self, deck: Deck, c: Cell, facing: Cell) -> None:
        self.sign = self.item(SIGN, deck, c, DIRS[facing] + 180, role="sign")

    # -- result ----------------------------------------------------------------------------

    def finish(self, origin: Tuple[float, float, float], yaw: float = 0.0
               ) -> Tuple[Dict[UUID, Piece], List[Edge], Dict[int, UUID]]:
        """World pieces at `origin`, with derived snap/support links and teleporter power."""
        from .linker import derive_links
        self.layout.frame = Frame(origin, yaw)
        pieces, ids, supports = self.layout.to_world()
        edges = derive_links(pieces) + supports
        gens = [ids[g] for g in self.generators]
        if self.teleporter is not None and gens:
            tp = pieces[ids[self.teleporter]]
            best = min(gens, key=lambda g: math.dist(pieces[g].position, tp.position))
            edges.append(Edge(EdgeKind.POWER, ids[self.teleporter], best, "TekPower"))
        return pieces, edges, ids

    def world_arrival(self) -> Tuple[float, float, float]:
        return self.layout.frame.to_world(self.arrival)


# == designs ==================================================================================
# Each lays out every deck first, then vaults and railings (which skip edges joining decks).


def _climb(h: Hub, deck: Deck, c: Cell, d: Cell) -> None:
    """Two ramps from deck cell `c` along `d` up a level onto whatever deck is there; the
    edges at both ends stay open."""
    for k, rise in ((1, 75), (2, 225)):
        cell = add(c, d, k)
        h.layout.add(RAMP, (cell[0] * CELL, cell[1] * CELL, deck.top + rise), yaw=DIRS[d], role="ramp")
        h.busy.add((cell, round(deck.top)))
    h.busy.add((c, round(deck.top)))
    h.reserve(deck, c, d)
    upper = next((o for o in h.decks if round(o.top) == round(deck.top + 300) and add(c, d, 3) in o.cells), None)
    if upper is not None:
        h.reserve(upper, add(c, d, 3), (-d[0], -d[1]))


def halo(h: Hub) -> None:
    """A ring of vaults around a central teleporter island, four bridges, spires and roots."""
    R, W = 7.6, 2.1
    ring = disc(R, R - W)
    island = disc(2.3)
    bridges = {(i * s, 0) for i in range(2, 7) for s in (-1, 1)} | {(0, j * s) for j in range(2, 7) for s in (-1, 1)}
    deck = h.deck(ring | island | bridges)
    h.arrive(deck, (0, 0), (1, 0))
    h.generator(deck, (-1, -1))
    h.name_sign(deck, (1, 1), (1, 0))
    outer = [(c, d) for c, d in deck.exposed() if math.hypot(*add(c, d)) > R - 0.5]
    outer.sort(key=lambda e: math.atan2(e[0][1] + e[1][1] * .5, e[0][0] + e[1][0] * .5))
    h.vault_edges(deck, outer)
    h.rails(deck)
    for a in range(8):
        ang = a * math.pi / 4 + math.pi / 8
        x, y = (R - W / 2) * math.cos(ang), (R - W / 2) * math.sin(ang)
        h.spire(deck, (round(x) * CELL + CELL / 2, round(y) * CELL + CELL / 2), 5 + (a % 2) * 3)
    h.roots(deck, h.corners(island), lambda: h.rng.randint(4, 9))
    h.roots(deck, h.rng.sample(h.corners(ring), 30), lambda: h.rng.randint(1, 4))


def ziggurat(h: Hub) -> None:
    """Three stepped tiers climbed by one continuous staircase; arrive on top, walk down."""
    t1 = h.deck(rect(-6, 6, -6, 6))
    inner2, inner3 = rect(-3, 3, -3, 3), rect(-1, 1, -1, 1)
    h.walls(t1, [(c, d) for c in inner2 for d in DIRS if add(c, d) not in inner2],
            pick=lambda c, d, k: GLASS if (c[0] + c[1]) % 3 == 0 else WALL)
    t2 = h.deck(inner2, t1.top + 300, "C")
    h.walls(t2, [(c, d) for c in inner3 for d in DIRS if add(c, d) not in inner3],
            pick=lambda c, d, k: GLASS if (c[0] * c[1]) % 2 else WALL)
    t3 = h.deck(inner3, t2.top + 300, "C")
    _climb(h, t1, (-6, 0), (1, 0))   # ramps on (-5, 0), (-4, 0) onto t2's (-3, 0)
    for k, rise in ((1, 75), (2, 225)):  # and straight on from (-3, 0) onto t3's (-1, 0)
        cell = (-4 + k, 0)
        h.layout.add(RAMP, (cell[0] * CELL, 0.0, t2.top + rise), yaw=0.0, role="ramp")
        h.busy.add((cell, round(t2.top)))
    h.reserve(t2, (-3, 0), (-1, 0))
    h.reserve(t3, (-1, 0), (-1, 0))
    h.arrive(t3, (0, 0), (-1, 0))
    h.generator(t3, (1, 1))
    h.name_sign(t3, (1, -1), (-1, 0))
    h.vault_edges(t1, t1.exposed())
    h.vault_edges(t2, t2.exposed(), every=2)
    h.rails(t3)
    for sx in (-1, 1):
        for sy in (-1, 1):
            h.spire(t1, (sx * 6.5 * CELL, sy * 6.5 * CELL), 9)
    h.spire(t3, (CELL * 1.5, CELL * 1.5), 6)
    h.spire(t3, (-CELL * 1.5, -CELL * 1.5), 6)
    for r, depth in ((6, 1), (4, 3), (2, 6), (0, 10)):
        h.roots(t1, [c for c in h.corners(rect(-r, r, -r, r)) if max(abs(c[0]), abs(c[1])) == (r + .5) * CELL],
                lambda depth=depth: depth)


def bank_hall(h: Hub) -> None:
    """A long enclosed glass-and-tek bank hall: vault walls, a centre row of back-to-back
    vaults, a colonnade, battlements on the roof and an entry pad with the teleporter."""
    hall, pad = rect(-6, 6, -2, 2), rect(-10, -7, -1, 1)
    deck = h.deck(hall | pad)
    long_sides = [(c, d) for c, d in deck.exposed() if c in hall and d[1] != 0]
    back = [(c, d) for c, d in deck.exposed() if c in hall and d == (1, 0)]
    front = [(c, d) for c, d in deck.exposed() if c in hall and d == (-1, 0)]
    for c, d in long_sides + back:
        h.vault(deck, c, d)
    h.walls(deck, long_sides, levels=3, pick=lambda c, d, k: GLASS if k == 1 and c[0] % 2 == 0 else WALL)
    h.walls(deck, back + front, levels=3, pick=lambda c, d, k: GLASS if k == 1 else WALL)
    roof = h.deck(hall, deck.top + 900, "C")
    h.crenellate(roof)
    for i in range(-4, 5, 2):
        for b in ((0, 1), (0, -1)):  # backs meet in the middle of the cell
            h.vaults.append(h.layout.add(VAULT, (i * CELL, -b[1] * 65.0, deck.item_z), yaw=DIRS[b], role="vault"))
        h.busy.add(((i, 0), round(deck.top)))
    h.columns(deck, [(x * CELL + CELL / 2, y) for x in range(-6, 6, 3) for y in (-CELL * 1.5, CELL * 1.5)], 3)
    h.arrive(deck, (-9, 0), (1, 0))
    h.generator(deck, (-10, 1))
    h.name_sign(deck, (-7, 1), (-1, 0))
    h.rails(deck, [(c, d) for c, d in deck.exposed() if c in pad])
    for sx in (-1, 1):
        for sy in (-1, 1):
            h.spire(roof, (sx * 6.5 * CELL, sy * 2.5 * CELL), 4, arms_every=2)
    h.roots(deck, h.corners(hall), lambda: h.rng.choice((1, 1, 2, 3, 5)))
    h.roots(deck, h.corners(pad), lambda: h.rng.randint(2, 6))


def archipelago(h: Hub) -> None:
    """Floating islands at two heights round a hub island, joined by railed bridges (with a
    ramp pair on the raised ones) and four vault islets on the diagonals."""
    hub_cells = disc(3.2)
    hub = h.deck(hub_cells)
    islands: List[Deck] = []
    for n, d in enumerate(((1, 0), (0, 1), (-1, 0), (0, -1))):
        path = [add((0, 0), d, k) for k in range(4, 11 + (n % 3))]
        if n % 2:  # raised: two cells at hub height, a ramp pair, the rest a level up
            low = h.deck(path[:2], hub.z)
            high = h.deck(path[4:], hub.z + 300)
            _climb(h, low, path[1], d)
            bridge = high
        else:
            bridge = h.deck(path, hub.z)
        tip = add(path[-1], d, 2)
        blob = {tip, add(path[-1], d)}
        for _ in range(26 + n * 5):
            blob.add(add(h.rng.choice(sorted(blob)), h.rng.choice(list(DIRS))))
        islands.append(h.deck(blob - set(path), bridge.z))
        h.spire(islands[-1], h.corners([tip])[0], h.rng.randint(4, 8))
        h.roots(islands[-1], h.corners(blob), lambda: h.rng.randint(2, 8))
        h.roots(bridge, h.rng.sample(h.corners(bridge.cells), min(6, len(bridge.cells))), lambda: h.rng.randint(1, 3))
    pods = []
    for d in ((1, 1), (-1, 1), (-1, -1), (1, -1)):
        cells = {(d[0] * a, d[1] * b) for a, b in ((3, 3), (4, 3), (3, 4), (4, 4), (5, 4), (4, 5), (5, 5), (6, 5), (5, 6), (6, 6))}
        pods.append(h.deck(cells - hub_cells, hub.z))
        h.roots(pods[-1], h.corners(pods[-1].cells), lambda: h.rng.randint(1, 5))
    h.arrive(hub, (0, 0), (1, 0))
    h.generator(hub, (-1, 1))
    h.name_sign(hub, (1, 1), (1, 0))
    for isl in islands:
        h.vault_edges(isl, isl.exposed())
    for pod in pods:
        h.vault_edges(pod, [e for e in pod.exposed() if max(map(abs, add(*e))) >= 6])
    for deck in h.decks:
        h.rails(deck)
    h.roots(hub, h.corners(hub_cells), lambda: h.rng.randint(3, 10))


def compass(h: Hub) -> None:
    """A round plaza, four long arms ending in vault pods, four zig-zag diagonal arms to
    corner pods, a tall beacon in the middle and an inverted pyramid hanging beneath."""
    plaza = disc(3.3)
    arms, pods, corner_pods, diag = set(), [], [], set()
    for d in DIRS:
        arms |= {add((0, 0), d, k) for k in range(4, 10)}
        tip = add((0, 0), d, 11)
        pods.append((d, {add(tip, (a, b)) for a in (-1, 0, 1) for b in (-1, 0, 1)}))
    for sx in (-1, 1):
        for sy in (-1, 1):
            for k in range(2, 7):
                diag |= {(sx * k, sy * k), (sx * (k + 1), sy * k)}
            corner_pods.append(rect(*sorted((sx * 7, sx * 8)), *sorted((sy * 7, sy * 8))))
    deck = h.deck(plaza | arms | diag | set().union(*(p for _, p in pods)) | set().union(*corner_pods))
    h.arrive(deck, (2, 0), (-1, 0))
    h.generator(deck, (-2, 0))
    h.name_sign(deck, (2, 1), (1, 0))
    for _, pod in pods:
        h.vault_edges(deck, [e for e in deck.exposed() if e[0] in pod])
    for pod in corner_pods:
        h.vault_edges(deck, [e for e in deck.exposed() if e[0] in pod])
    h.vault_edges(deck, [e for e in deck.exposed() if e[0] in plaza], every=2)
    h.rails(deck)
    for corner in h.corners([(0, 0)]):
        h.spire(deck, corner, 14, arms_every=4)
    for d, pod in pods:
        far = add((0, 0), d, 12)
        h.spire(deck, (far[0] * CELL + d[0] * CELL / 2 + d[1] * CELL / 2, far[1] * CELL + d[1] * CELL / 2 + d[0] * CELL / 2), 5)
    for r in range(4):
        h.roots(deck, [c for c in h.corners(disc(3.3 - r)) if math.hypot(*c) >= (2.8 - r) * CELL],
                lambda r=r: 1 + r * 3)


def corkscrew(h: Hub) -> None:
    """A glass-and-tek core tower wrapped by a spiral walkway of ramps and vault landings,
    up to a battlemented crown with two antenna spires."""
    base = h.deck(rect(-3, 3, -3, 3))
    core = rect(-1, 1, -1, 1)
    sides = 12  # three turns, a level per side
    h.walls(base, [(c, d) for c in core for d in DIRS if add(c, d) not in core], levels=sides,
            pick=lambda c, d, k: GLASS if (k + c[0] + c[1]) % 4 == 0 else WALL)
    ring: List[Tuple[Cell, Cell]] = []
    for d, start in (((1, 0), (-2, -2)), ((0, 1), (2, -2)), ((-1, 0), (2, 2)), ((0, -1), (-2, 2))):
        ring += [(add(start, d, k), d) for k in range(4)]
    top = base.top
    landings: List[Deck] = []
    last_side = set()
    for s in range(sides):
        for k in range(4):
            cell, d = ring[(s * 4 + k) % 16]
            if s == sides - 1 and k < 3:
                last_side.add(cell)
            if k in (1, 2):
                h.layout.add(RAMP, (cell[0] * CELL, cell[1] * CELL, top + (75 if k == 1 else 225)), yaw=DIRS[d], role="ramp")
                top += 300 if k == 2 else 0
            elif not (s == 0 and k == 0):
                landings.append(h.deck({cell}, top, "C"))
    crown = h.deck(rect(-2, 2, -2, 2) - last_side, base.top + 300 * sides, "C")
    h.crenellate(crown, [e for e in crown.exposed() if add(*e) not in last_side])
    for x in (-1, 1):
        h.spire(crown, (x * CELL / 2, x * CELL / 2), 8, arms_every=2)
    h.arrive(base, (2, -3), (0, 1))
    h.generator(base, (-3, 3))
    h.name_sign(base, (3, -2), (-1, 0))
    for landing in landings:
        (cell,) = landing.cells
        out = [(cell, d) for d in DIRS if max(map(abs, add(cell, d))) == 3]
        h.vault_edges(landing, out[:1])
        h.rails(landing, out[1:])
    h.reserve(base, (-2, -2), (1, 0))
    h.vault_edges(base, [e for e in base.exposed() if e[0][0] == -3 or e[0][1] == 3])
    h.rails(base)
    h.roots(base, h.corners(rect(-3, 3, -3, 3)), lambda: h.rng.randint(1, 7))


def orbital(h: Hub) -> None:
    """An arrival disc and a treasury disc joined by a long bridge; the treasury has an outer
    ring of vaults and an inner ring round a central well, under a satellite ring held up
    on thin masts."""
    arrival = disc(2.6, centre=(-12, 0))
    bridge = {(i, 0) for i in range(-9, -4)}
    treasury = disc(5.6)
    deck = h.deck(arrival | bridge | treasury)
    sat = disc(4.6, 3.4)
    for corner in h.corners([c for c in sat if (c[0] + c[1]) % 4 == 0]):
        for k in range(3):
            h.layout.add(THIN, (corner[0], corner[1], deck.top + 150 + 300 * k), role="mast")
    sky = h.deck(sat, deck.top + 900, "C")
    h.arrive(deck, (-12, 0), (1, 0))
    h.generator(deck, (-13, -1))
    h.name_sign(deck, (-11, 1), (1, 0))
    outer = sorted([e for e in deck.exposed() if e[0] in treasury], key=lambda e: math.atan2(e[0][1], e[0][0]))
    h.vault_edges(deck, outer)
    for c in sorted(disc(2.6, 1.2), key=lambda c: math.atan2(c[1], c[0])):
        h.vault(deck, c, max(DIRS, key=lambda d: -(d[0] * c[0] + d[1] * c[1])))
    h.rails(deck)
    h.rails(sky)
    h.spire(sky, (CELL * 4.5, CELL / 2), 4)
    h.spire(sky, (-CELL * 4.5, -CELL / 2), 4)
    h.roots(deck, h.corners(disc(5.6, 3.5)), lambda: h.rng.choice((1, 2, 2, 3)))
    h.roots(deck, h.corners(disc(1.2)), lambda: 12)
    h.roots(deck, h.corners(arrival), lambda: h.rng.randint(1, 5))


def amphitheatre(h: Hub) -> None:
    """A crescent of terraces stepping up and away from an arrival stage, a vault row along
    each terrace's back edge, a ramp pair up the middle of every step, pylons by the stage."""
    stage = h.deck(disc(2.6))
    decks = [stage]
    radii = [(3.6, 6.6), (6.6, 9.6), (9.6, 12.6)]
    climbs = []
    for n, (r0, r1) in enumerate(radii):
        prev = decks[-1]
        start = max(i for (i, j) in prev.cells if j == 0)
        cells = {c for c in disc(r1, r0) if c[0] > 0 and abs(math.atan2(c[1], c[0])) < math.radians(70)}
        cells -= {(start + 1, 0), (start + 2, 0)}
        top = stage.top + 300 * (n + 1)
        decks.append(h.deck(cells, top - 50 if n == 0 else top, "F" if n == 0 else "C"))
        climbs.append((prev, (start, 0)))
    for prev, c in climbs:
        _climb(h, prev, c, (1, 0))
    h.arrive(stage, (0, 0), (1, 0))
    h.generator(stage, (-1, -1))
    h.name_sign(stage, (-2, 0), (1, 0))
    for terrace, (r0, r1) in zip(decks[1:], radii):
        back = [e for e in terrace.exposed() if math.hypot(*add(*e)) > r1 - 0.3]
        h.vault_edges(terrace, sorted(back, key=lambda e: math.atan2(e[0][1], e[0][0])))
        h.rails(terrace, [e for e in terrace.exposed() if math.hypot(*add(*e)) >= r0 - 0.3])
        h.roots(terrace, h.rng.sample(h.corners(terrace.cells), min(25, len(terrace.cells))),
                lambda: h.rng.randint(1, 4))
    h.rails(stage, [e for e in stage.exposed() if e[1][0] <= 0])
    for y in (-1, 1):
        h.spire(stage, (-CELL * 1.5, y * CELL * 2.5), 10, arms_every=3)
    h.roots(stage, h.corners(stage.cells), lambda: h.rng.randint(4, 12))


DESIGNS: Dict[str, Callable[[Hub], None]] = {
    "halo": halo,
    "ziggurat": ziggurat,
    "bank_hall": bank_hall,
    "archipelago": archipelago,
    "compass": compass,
    "corkscrew": corkscrew,
    "orbital": orbital,
    "amphitheatre": amphitheatre,
}


def make(design: str, seed: int = 0) -> Hub:
    h = Hub(design, seed)
    DESIGNS[design](h)
    return h


# == iteration 2: round, symmetric architecture ===============================================
# Pieces are placed freely on circles (turned to face the centre) instead of on the grid:
# a ring of N walls 300 long closes into a smooth polygon whose wall centres lie on the
# apothem 150 / tan(pi / N). Rings of foundations or ceilings make round decks; neighbours
# overlap a little towards the inside, so each is lifted a hair to keep surfaces from
# flickering.

WALL_SIGN, SIGNPOST = "Sign_Wall_Metal_C", "Sign_Small_Metal_C"
PLAQUE = (-106.0, 0.0, 200.0)   # a wall sign on a vault's door side, in the vault's frame (as players hang them)
GLASS_CEILING, GLASS_DOOR, TEK_DOOR = "Greenhouse_Ceiling_C", "BP_DoubleDoorframe_Greenhouse_C", "BP_DoubleDoorframe_Tek_C"
TEK_WINDOW, TEK_RAMP = "WindowWall_Tek_C", "BP_Ramp_Tek_C"


def apothem(n: int, length: float = CELL) -> float:
    return length / 2 / math.tan(math.pi / n)


def sides_for(radius: float, length: float = CELL) -> int:
    """How many pieces `length` long close a ring whose apothem is about `radius`."""
    return max(3, round(math.pi / math.atan(length / 2 / radius)))


def polar(r: float, a: float) -> Tuple[float, float]:
    return (r * math.cos(a), r * math.sin(a))


class Round(Hub):
    """A hub laid out on circles around its origin (the layout frame's centre)."""

    def put(self, cls: str, r: float, a: float, z: float, turn: float = 0.0, role: str = "") -> int:
        """`cls` at radius `r`, angle `a` (radians), facing out from the centre (+ `turn` degrees)."""
        x, y = polar(r, a)
        return self.layout.add(cls, (x, y, z), yaw=math.degrees(a) + turn, role=role)

    def round_deck(self, r_in: float, r_out: float, z: float, cls: str = FLOOR, step: float = 290.0) -> None:
        """Rings of `cls` (foundations or ceilings) covering radii r_in..r_out at pivot z."""
        if r_in <= 0:
            self.layout.add(cls, (0.0, 0.0, z), role="deck")
            r_in = 150.0
        r, ring = r_in + CELL / 2, 0
        while r - CELL / 2 < r_out - 20:
            r = min(r, r_out - CELL / 2)
            n = max(4, math.ceil(2 * math.pi * (r + CELL / 2) / CELL))
            offset = (ring % 2) * math.pi / n
            for k in range(n):
                lift = ((k % 2) + 2 * (ring % 2)) * 0.6
                self.put(cls, r, offset + 2 * math.pi * k / n, z + lift, role="deck")
            if self.layout.keystone is None:
                self.layout.keystone = len(self.layout.pieces) - 1
            r += step
            ring += 1

    def wall_ring(self, n: int, z: float, pick: Callable[[int], Optional[str]], offset: float = 0.0) -> float:
        """A closed polygon of `n` walls (one storey) with pivots at height z; `pick(k)` names
        each segment's piece (None leaves a gap). Returns the apothem."""
        r = apothem(n)
        for k in range(n):
            cls = pick(k)
            if cls:
                self.put(cls, r, offset + 2 * math.pi * k / n, z, role="wall")
        return r

    def pillar_ring(self, n: int, z: float, every: int = 1, offset: float = 0.0, cls: str = PILLAR) -> None:
        """Pillars on the corners of an n-sided wall ring (every `every`-th)."""
        rc = CELL / 2 / math.sin(math.pi / n)
        for k in range(0, n, every):
            self.put(cls, rc, offset + 2 * math.pi * (k + .5) / n, z, role="column")

    def rail_ring(self, r: float, z: float, skip: Callable[[float], bool] = lambda a: False) -> None:
        n = sides_for(r)
        rr = apothem(n)
        for k in range(n):
            a = 2 * math.pi * k / n
            if not skip(a):
                self.put(RAIL, rr, a, z, role="rail")

    def vault_at(self, r_wall: float, a: float, z: float, inward: bool = True) -> int:
        """A vault with its back to the wall at radius r_wall, its door facing the centre
        (inward) or away from it."""
        r = r_wall - VAULT_BACK if inward else r_wall + VAULT_BACK
        k = self.put(VAULT, r, a, z, turn=0.0 if inward else 180.0, role="vault")
        self.vaults.append(k)
        return k

    def item_at(self, cls: str, r: float, a: float, z: float, turn: float = 0.0, role: str = "item") -> int:
        return self.put(cls, r, a, z, turn, role)

    def label_vaults(self, fmt: str = "VAULT {:02d}") -> None:
        """A metal plaque with its number on the front of every vault (numbered in the
        order of `self.vaults`, as the pins are)."""
        from .geometry import Quat
        for n, k in enumerate(self.vaults, 1):
            v = self.layout.pieces[k]
            off = v.rotation.rotate(PLAQUE)
            pos = tuple(a + b for a, b in zip(v.position, off))
            sign = self.layout.add(WALL_SIGN, pos, rotation=v.rotation * Quat.from_yaw(180.0), role="plaque")
            self.texts[sign] = fmt.format(n)

    def signpost(self, r: float, a: float, z: float, text: str) -> int:
        """A metal signpost at (r, a), its text facing the centre."""
        k = self.put(SIGNPOST, r, a, z, turn=180.0, role="signpost")
        self.texts[k] = text
        return k


def _near_axis(a: float, axes: Iterable[float], half_width: float) -> bool:
    return any(abs((a - ax + math.pi) % (2 * math.pi) - math.pi) < half_width for ax in axes)


COMPASS = [0.0, math.pi / 2, math.pi, 3 * math.pi / 2]
DIAGONALS = [a + math.pi / 4 for a in COMPASS]


def rotunda(h: Round) -> None:
    """A round glass hall on a floating disc: vaults stand against its glass walls, four
    glass double doors at the compass points, an inner colonnade round the teleporter
    under a glass ring roof with an open oculus, a covered tek portico all round, and an
    open terrace to the railed rim."""
    R_DECK, N_HALL, N_PORTICO = 4500.0, 40, 24
    z = 0.0
    h.round_deck(0, R_DECK, z)
    top = z + 50
    wall_z = [top + 150, top + 450]
    roof_z = top + 600

    doors = {0, 10, 20, 30}
    r_hall = h.wall_ring(N_HALL, wall_z[0], lambda k: GLASS_DOOR if k in doors else GLASS)
    h.wall_ring(N_HALL, wall_z[1], lambda k: GLASS if k % 2 else TEK_WINDOW)
    for s in wall_z:
        h.pillar_ring(N_HALL, s, every=2)
    for k in range(N_HALL):
        if k not in doors:
            h.vault_at(r_hall, 2 * math.pi * k / N_HALL, top + 10)

    # Inner colonnade (12 columns, two storeys) under a glass ring roof; open oculus above
    # the teleporter.
    r_col = 1050.0
    for k in range(12):
        for s in wall_z:
            h.put(PILLAR, r_col, 2 * math.pi * (k + .5) / 12, s, role="column")
    h.round_deck(r_col - 150, r_hall + 150, roof_z, GLASS_CEILING)
    h.rail_ring(r_hall, roof_z + 50)

    # Portico: tek columns on a 24-gon outside the hall, a tek roof between hall and columns.
    r_por = 3300.0
    for k in range(N_PORTICO):
        for s in wall_z:
            h.put(PILLAR, r_por, 2 * math.pi * (k + .5) / N_PORTICO, s, role="column")
    h.round_deck(r_hall + 150, r_por + 150, roof_z, CEILING)

    # Rim: railing, and a skirt of tek walls hanging under the edge.
    h.rail_ring(R_DECK - 150, top + 50)
    n = sides_for(R_DECK - 160)
    h.wall_ring(n, z - 100, lambda k: WALL)
    h.wall_ring(sides_for(R_DECK - 900), z - 400, lambda k: WALL)
    h.round_deck(R_DECK - 900, R_DECK - 160, z - 250, CEILING)

    h.teleporter = h.item_at(TELEPORTER, 0, 0, top + 10, role="teleporter")
    h.arrival = (300.0, 0.0, top + 120)
    h.generators.append(h.item_at(GENERATOR, (r_col + r_hall) / 2, math.pi / 4, roof_z + 10, role="generator"))
    h.sign = h.item_at(SIGN, r_hall + 450, math.pi, top + 10, turn=0.0, role="sign")
    # Vaults are numbered anticlockwise from the +x door, nine between each pair of doors;
    # a signpost round the teleporter points into each quarter.
    per = (N_HALL - len(doors)) // 4
    for q in range(4):
        h.signpost(550, math.pi / 4 + q * math.pi / 2, top + 10, f"VAULTS {q * per + 1} - {q * per + per}\nthis way")
    h.label_vaults()


def citadel(h: Round) -> None:
    """Two concentric walled rings on a floating disc. The outer wall (tek, a glass band,
    tek windows, a crenellated parapet) has four gates of tek double doors at the compass
    points; the inner wall is glass with tek windows above and glass gates on the
    diagonals. Vaults line the wide gallery between them on both walls; in the court a
    glass-roofed pavilion of eight columns stands over the teleporter."""
    R_DECK, N_OUT, N_IN = 6000.0, 112, 64
    z = 0.0
    h.round_deck(0, R_DECK, z)
    top = z + 50
    storeys = [top + 150, top + 450, top + 750]

    gate_out = {k for k in range(N_OUT) if _near_axis(2 * math.pi * k / N_OUT, COMPASS, 2.1 * math.pi / N_OUT)}
    r_out = h.wall_ring(N_OUT, storeys[0], lambda k: TEK_DOOR if k in gate_out else WALL)
    h.wall_ring(N_OUT, storeys[1], lambda k: GLASS)
    h.wall_ring(N_OUT, storeys[2], lambda k: TEK_WINDOW if k % 2 else WALL)
    for s in storeys:
        h.pillar_ring(N_OUT, s, every=4)
    # Parapet: a ceiling walk on top of the wall with half walls (merlons) on its outer edge.
    wall_top = top + 900
    h.round_deck(r_out - 450, r_out + 150, wall_top, CEILING)
    n_merlon = sides_for(r_out + 150, CELL)
    for k in range(n_merlon):
        h.put(HALF_WALL, apothem(n_merlon) , 2 * math.pi * k / n_merlon, wall_top + 75, role="battlement")

    gate_in = {k for k in range(N_IN) if _near_axis(2 * math.pi * (k + .5) / N_IN, DIAGONALS, 1.1 * math.pi / N_IN)}
    r_in = h.wall_ring(N_IN, storeys[0], lambda k: GLASS_DOOR if k in gate_in else GLASS)
    h.wall_ring(N_IN, storeys[1], lambda k: TEK_WINDOW if k % 2 else GLASS)
    for s in storeys[:2]:
        h.pillar_ring(N_IN, s, every=2)
    h.round_deck(r_in - 300, r_in + 150, top + 600, CEILING)  # a cornice ring on the inner wall

    # Vaults: against the outer wall (every other segment) and the inner wall's outside,
    # numbered per quarter of the gallery (the quarter an inner gate opens onto): first
    # the outer wall's, then the inner wall's, each anticlockwise.
    spots = []
    for k in range(0, N_OUT, 2):
        if k not in gate_out and k + 1 not in gate_out and k - 1 not in gate_out:
            spots.append((2 * math.pi * k / N_OUT, 0, r_out, True))
    for k in range(0, N_IN, 2):
        if k not in gate_in:
            spots.append((2 * math.pi * k / N_IN, 1, r_in, False))
    quarter = lambda a: int((a % (2 * math.pi)) // (math.pi / 2))
    spots.sort(key=lambda s: (quarter(s[0]), s[1], s[0]))
    ranges: Dict[Tuple[int, int], List[int]] = {}
    for a, ring, r_wall, inward in spots:
        h.vault_at(r_wall, a, top + 10, inward=inward)
        ranges.setdefault((quarter(a), ring), []).append(len(h.vaults))

    # Pavilion in the court.
    r_pav = 900.0
    for k in range(8):
        for s in storeys[:2]:
            h.put(PILLAR, r_pav, 2 * math.pi * (k + .5) / 8, s, role="column")
    h.round_deck(0, r_pav + 150, top + 600, GLASS_CEILING)

    h.rail_ring(R_DECK - 150, top + 50)
    h.wall_ring(sides_for(R_DECK - 160), z - 100, lambda k: WALL)
    h.wall_ring(sides_for(R_DECK - 1200), z - 400, lambda k: WALL)
    h.round_deck(R_DECK - 1200, R_DECK - 160, z - 250, CEILING)

    h.teleporter = h.item_at(TELEPORTER, 0, 0, top + 10, role="teleporter")
    h.arrival = (300.0, 0.0, top + 120)
    h.generators.append(h.item_at(GENERATOR, 450, math.pi / 4, top + 610, role="generator"))
    h.sign = h.item_at(SIGN, r_in - 600, math.pi, top + 10, role="sign")
    # Signposts: round the teleporter, one towards each inner gate; outside each gate, what
    # that quarter of the gallery holds.
    for q in range(4):
        a = math.pi / 4 + q * math.pi / 2
        outer, inner = ranges[(q, 0)], ranges[(q, 1)]
        h.signpost(550, a, top + 10, f"VAULTS {outer[0]} - {inner[-1]}\nthrough this gate")
        h.signpost(r_in + 700, a, top + 10,
                   f"OUTER WALL {outer[0]} - {outer[-1]}\nINNER WALL {inner[0]} - {inner[-1]}")
    h.label_vaults()


ROUND_DESIGNS: Dict[str, Callable[[Round], None]] = {"rotunda": rotunda, "citadel": citadel}


def make_round(design: str, seed: int = 0) -> Round:
    h = Round(design, seed)
    ROUND_DESIGNS[design](h)
    return h


# == iteration 3: dressed variants =============================================================
# The round designs grown into finished places: lights (tek lights powered by the generators,
# fuelled torches), passive tamed dino guards, tek generators housed in glass kiosks round the
# teleporter, and richer architecture (stepped glass domes, galleries, buttresses, gatehouses).
#
# Attachments, measured on player bases (in the frame of what they hang on):
# - tek light on a wall: (-10, y, z), the wall's rotation (its face looks along -x);
#   under a ceiling: (x, y, -10) turned face down (DOWN); powered on the "Power" channel;
# - wall torch on a wall: (+10, y, z), the wall's rotation (its face looks along +x);
# - standing torch on a deck: 10 above its top, any yaw.

from .geometry import Quat as _Quat

TEK_LIGHT, TORCH, WALL_TORCH = "TekLight_C", "StandingTorch_C", "WallTorch_C"
DOWN = _Quat.from_axis_angle((0.0, 1.0, 0.0), -90.0)
GRIFFIN = "/Game/PrimalEarth/Dinos/Griffin/Griffin_Character_BP.Griffin_Character_BP_C"
REX = "/Game/PrimalEarth/Dinos/Rex/Rex_Character_BP.Rex_Character_BP_C"
SABER = "/Game/PrimalEarth/Dinos/Saber/Saber_Character_BP.Saber_Character_BP_C"
DIREWOLF = "/Game/PrimalEarth/Dinos/Direwolf/Direwolf_Character_BP.Direwolf_Character_BP_C"
THYLA = "/Game/PrimalEarth/Dinos/Thylacoleo/Thylacoleo_Character_BP.Thylacoleo_Character_BP_C"
OWL = "/Game/Extinction/Dinos/Owl/Owl_Character_BP.Owl_Character_BP_C"
SPINO = "/Game/PrimalEarth/Dinos/Spino/Spino_Character_BP.Spino_Character_BP_C"
QUARTERS = ["East", "North", "West", "South"]   # +x, +y, -x, -y of the hub


@dataclass
class Guard:
    blueprint: str
    position: Tuple[float, float, float]   # layout frame, where it is dropped (it falls onto the deck)
    yaw: float
    name: str


class Dressed(Round):
    """A Round hub with lights, torches, guards and generator kiosks."""

    def __post_init__(self):
        super().__post_init__()
        self.lights: List[int] = []        # tek lights, each powered by the nearest generator
        self.torches: List[int] = []       # standing and wall torches, to fuel and light
        self.guards: List[Guard] = []

    # -- placing in a turned local frame ---------------------------------------------------

    def at(self, r: float, a: float, dx: float = 0.0, dy: float = 0.0) -> Tuple[float, float]:
        """The point `dx` outward and `dy` anticlockwise of polar (r, a)."""
        cx, cy = polar(r, a)
        c, s = math.cos(a), math.sin(a)
        return (cx + dx * c - dy * s, cy + dx * s + dy * c)

    def place(self, cls: str, r: float, a: float, dx: float, dy: float, z: float, turn: float = 0.0,
              role: str = "", support: Optional[int] = None) -> int:
        x, y = self.at(r, a, dx, dy)
        return self.layout.add(cls, (x, y, z), yaw=math.degrees(a) + turn, role=role, support=support)

    def ring(self, n: int, z: float, pick: Callable[[int], Optional[str]], offset: float = 0.0
             ) -> Tuple[float, Dict[int, int]]:
        """Like wall_ring, also returning each segment's piece key."""
        r, keys = apothem(n), {}
        for k in range(n):
            cls = pick(k)
            if cls:
                keys[k] = self.put(cls, r, offset + 2 * math.pi * k / n, z, role="wall")
        return r, keys

    # -- dressing --------------------------------------------------------------------------

    def _on(self, host: int, cls: str, local: Tuple[float, float, float], turn: float, role: str) -> int:
        w = self.layout.pieces[host]
        pos = tuple(a + b for a, b in zip(w.position, w.rotation.rotate(local)))
        return self.layout.add(cls, pos, rotation=w.rotation * _Quat.from_yaw(turn), role=role, support=host)

    def wall_light(self, wall: int, dz: float = 0.0, outside: bool = False) -> int:
        """A tek light on a wall's inner (centre-facing, local -x) face, or its outer face."""
        k = self._on(wall, TEK_LIGHT, (10.0 if outside else -10.0, 0.0, dz), 180.0 if outside else 0.0, "light")
        self.lights.append(k)
        return k

    def wall_torch(self, wall: int, dz: float = 60.0, outside: bool = True, dy: float = 0.0,
                   depth: float = 10.0) -> int:
        """A wall torch on a wall's outer (local +x) face, or its inner one; `depth` is how far
        the face is from the pivot (10 on a wall, 30 on a pillar)."""
        k = self._on(wall, WALL_TORCH, (depth if outside else -depth, dy, dz), 0.0 if outside else 180.0, "torch")
        self.torches.append(k)
        return k

    def hanging_light(self, x: float, y: float, ceiling_z: float) -> int:
        """A tek light under a ceiling (pivot `ceiling_z`), shining down."""
        k = self.layout.add(TEK_LIGHT, (x, y, ceiling_z - 10.0), rotation=DOWN, role="light")
        self.lights.append(k)
        return k

    def torch(self, r: float, a: float, z: float, dx: float = 0.0, dy: float = 0.0) -> int:
        k = self.place(TORCH, r, a, dx, dy, z, turn=180.0, role="torch")
        self.torches.append(k)
        return k

    def guard(self, blueprint: str, r: float, a: float, z: float, name: str, dx: float = 0.0, dy: float = 0.0,
              facing_out: bool = True) -> None:
        x, y = self.at(r, a, dx, dy)
        self.guards.append(Guard(blueprint, (x, y, z + 250.0), math.degrees(a) + (0.0 if facing_out else 180.0), name))

    def guard_pair(self, blueprint: str, r: float, a: float, z: float, gap: float, name: str,
                   facing_out: bool = True) -> None:
        for side, label in ((1, "Left"), (-1, "Right")):
            self.guard(blueprint, r, a, z, f"{name} {label}", dy=side * gap, facing_out=facing_out)

    def kiosk(self, r: float, a: float, top: float, cls: str = GENERATOR) -> int:
        """A 1-cell glass booth at (r, a), open towards the centre (sealed for a generator), a tek light under its glass
        roof and a standing torch either side of its mouth; `cls` stands inside."""
        self.place(GLASS, r, a, 150, 0, top + 150, role="kiosk")
        if cls == GENERATOR:
            # Sealed: a glass front too, so players see the generator but can't reach it.
            self.place(GLASS, r, a, -150, 0, top + 150, role="kiosk")
        for s in (1, -1):
            self.place(GLASS, r, a, 0, 150 * s, top + 150, turn=90.0, role="kiosk")
            self.place(PILLAR, r, a, -150, 150 * s, top + 150, role="kiosk")
        self.place(GLASS_CEILING, r, a, 0, 0, top + 300, role="kiosk")
        self.place(HALF_WALL, r, a, 150, 0, top + 375, role="kiosk")
        x, y = self.at(r, a)
        self.hanging_light(x, y, top + 300)
        k = self.place(cls, r, a, 0, 0, top + 10, turn=180.0, role="generator" if cls == GENERATOR else "item")
        if cls == GENERATOR:
            self.generators.append(k)
        return k

    def generator_court(self, top: float, r: float = 750.0) -> None:
        """Four generator kiosks on the diagonals round the teleporter."""
        for a in DIAGONALS:
            self.kiosk(r, a, top)

    def centre(self, top: float) -> None:
        self.teleporter = self.item_at(TELEPORTER, 0, 0, top + 10, role="teleporter")
        self.arrival = (300.0, 0.0, top + 120)
        self.generator_court(top)

    def rim(self, r_deck: float, z: float, torches_every: float = 15.0, glow_every: float = 15.0) -> None:
        """Railing round the deck edge, a stepped skirt under it with tek lights glowing down
        from it, and torches along the edge."""
        top = z + 50
        self.rail_ring(r_deck - 150, top + 50)
        self.wall_ring(sides_for(r_deck - 160), z - 100, lambda k: WALL)
        self.wall_ring(sides_for(r_deck - 1200), z - 400, lambda k: WALL)
        self.round_deck(r_deck - 1200, r_deck - 160, z - 250, CEILING)
        for d in range(0, 360, int(glow_every)):
            x, y = polar(r_deck - 700, math.radians(d + glow_every / 2))
            self.hanging_light(x, y, z - 250)
        for d in range(0, 360, int(torches_every)):
            self.torch(r_deck - 330, math.radians(d + torches_every / 2), top + 10)

    def finish(self, origin: Tuple[float, float, float], yaw: float = 0.0
               ) -> Tuple[Dict[UUID, Piece], List[Edge], Dict[int, UUID]]:
        pieces, edges, ids = super().finish(origin, yaw)
        gens = [ids[g] for g in self.generators]
        if gens:
            for k in self.lights:
                u = ids[k]
                best = min(gens, key=lambda g: math.dist(pieces[g].position, pieces[u].position))
                edges.append(Edge(EdgeKind.POWER, u, best, "Power"))
        return pieces, edges, ids

    def world_guards(self) -> List[Guard]:
        f = self.layout.frame
        return [Guard(g.blueprint, f.to_world(g.position), g.yaw + f.yaw, g.name) for g in self.guards]

    # -- shared architecture ---------------------------------------------------------------

    def stepped_dome(self, base_z: float, sides: List[int], cls_wall: str = GLASS, cls_roof: str = GLASS_CEILING,
                     lights: bool = True) -> float:
        """A dome of glass rings stepping inward: ring t (sides[t]) stands on the roof of the
        ring below. `base_z` is the pivot (top) of the roof the first ring stands on; the
        roof ring under it spans from it to sides[0]'s apothem. Returns the cap's height."""
        z = base_z
        for t, n in enumerate(sides):
            r = apothem(n)
            _, keys = self.ring(n, z + 150, lambda k: cls_wall)
            inner = apothem(sides[t + 1]) - 150 if t + 1 < len(sides) else 0.0
            self.round_deck(inner, r + 150, z + 300, cls_roof)
            if lights:
                for k in range(0, n, max(1, n // 8)):
                    self.wall_light(keys[k], dz=100.0)
            z += 300
        for k in range(8):
            x, y = polar(apothem(sides[-1]) * 0.5, 2 * math.pi * k / 8)
            self.hanging_light(x, y, z)
        self.hanging_light(0.0, 0.0, z)
        return z

    def vault_lights(self, upper: Dict[int, int], spots: Iterable[int], dz: float = -60.0,
                     outside: bool = False) -> None:
        """A tek light on the wall above each vault (keys of the storey above)."""
        for k in spots:
            if k in upper:
                self.wall_light(upper[k], dz=dz, outside=outside)


def _ranges_text(ranges: List[Tuple[str, List[int]]]) -> str:
    return "\n".join(f"{label} {v[0]} - {v[-1]}" for label, v in ranges if v)


def pantheon(h: Dressed) -> None:
    """The rotunda grown a stepped glass dome: a 40-sided glass hall, two storeys, with four
    glass doors; inside it the dome rises in four glass rings to a lit lantern over the
    teleporter, which sits among four generator kiosks. A tek-roofed portico rings the hall,
    a torch-lit terrace runs to the railed rim, griffins and rexes guard the doors."""
    R_DECK, N_HALL, N_PORTICO = 4500.0, 40, 24
    z = 0.0
    h.round_deck(0, R_DECK, z)
    top = z + 50
    wall_z = [top + 150, top + 450]
    roof_z = top + 600
    doors = {0, 10, 20, 30}
    r_hall, low = h.ring(N_HALL, wall_z[0], lambda k: GLASS_DOOR if k in doors else GLASS)
    _, high = h.ring(N_HALL, wall_z[1], lambda k: GLASS if k % 2 else TEK_WINDOW)
    for s in wall_z:
        h.pillar_ring(N_HALL, s, every=2)
    spots = [k for k in range(N_HALL) if k not in doors]
    for k in spots:
        h.vault_at(r_hall, 2 * math.pi * k / N_HALL, top + 10)
    h.vault_lights(high, spots, dz=-80.0)

    # Dome: the hall's roof ring, then glass rings stepping in to a capped lantern.
    dome = [30, 22, 15, 9]
    h.round_deck(apothem(dome[0]) - 150, r_hall + 150, roof_z, GLASS_CEILING)
    h.rail_ring(r_hall + 100, roof_z + 50)
    cap = h.stepped_dome(roof_z, dome)
    h.guard(OWL, 0, 0, cap + 50, "Dome Watcher")

    # Arcade: a ring of open tek arches (double doorframes) with tek windows above, under a
    # glass roof reaching back to the hall; lights under the roof, torches on the arches.
    n_arc = 64
    r_por, arches = h.ring(n_arc, wall_z[0], lambda k: TEK_DOOR)
    h.ring(n_arc, wall_z[1], lambda k: TEK_WINDOW if k % 2 else WALL)
    for s in wall_z:
        h.pillar_ring(n_arc, s, every=4)
    for k in range(0, n_arc, 2):
        a = 2 * math.pi * k / n_arc
        x, y = polar((r_hall + r_por) / 2, a)
        h.hanging_light(x, y, roof_z)
    h.round_deck(r_hall + 150, r_por + 150, roof_z, GLASS_CEILING)
    h.rail_ring(r_por + 100, roof_z + 50)
    for k in range(0, n_arc, 4):
        h.torch(r_por - 150, 2 * math.pi * (k + 2) / n_arc, roof_z + 10)

    # Doors: torches either side, outside; guards on the terrace in front of each.
    for q, a in enumerate(COMPASS):
        for s in (1, -1):
            h.torch(r_hall, a, top + 10, dx=200, dy=s * 260)
        h.guard_pair(GRIFFIN if q % 2 == 0 else REX, r_por + 500, a, top, 450, f"{QUARTERS[q]} Gate Warden")

    h.rim(R_DECK, z)
    h.centre(top)
    h.sign = h.item_at(SIGN, r_hall + 450, math.pi, top + 10, role="sign")
    per = len(spots) // 4
    for q in range(4):
        h.signpost(420, math.pi / 4 + q * math.pi / 2, top + 10, f"VAULTS {q * per + 1} - {q * per + per}\nthis way")
    h.label_vaults()


def lantern(h: Dressed) -> None:
    """A three-storey glass rotunda with a vault gallery: vaults line the ground floor and a
    railed gallery ring above it, reached by four tek ramps; a glass roof with a lit lantern
    tops it. Outside, stepped tek buttresses fan out from the hall and pairs of them frame a
    glass-roofed porch at each door."""
    R_DECK, N = 4300.0, 48
    z = 0.0
    h.round_deck(0, R_DECK, z)
    top = z + 50
    storeys = [top + 150, top + 450, top + 750]
    doors = {0, 12, 24, 36}
    r_hall, low = h.ring(N, storeys[0], lambda k: GLASS_DOOR if k in doors else GLASS)
    _, mid = h.ring(N, storeys[1], lambda k: GLASS)
    _, high = h.ring(N, storeys[2], lambda k: TEK_WINDOW if k % 2 else WALL)
    for s in storeys:
        h.pillar_ring(N, s, every=2)
    roof_z = top + 900

    # Gallery: a ceiling ring at the first floor, railed on its inner edge but for the
    # four ramps on the diagonals that climb outward onto it.
    gal_z = top + 300
    r_gal = r_hall - 750
    h.round_deck(r_gal, r_hall + 150, gal_z, CEILING)
    ramp_half = 220.0 / r_gal
    h.rail_ring(r_gal + 20, gal_z + 50, skip=lambda a: _near_axis(a, DIAGONALS, ramp_half))
    for a in DIAGONALS:
        h.put(TEK_RAMP, r_gal - 150, a, top + 150, role="ramp")
        for s in (1, -1):
            h.torch(r_gal - 300, a, top + 10, dy=s * 230)

    ground = [k for k in range(N) if k not in doors]
    gallery = [k for k in range(N) if k % 12 not in (0,)]
    for k in ground:
        h.vault_at(r_hall, 2 * math.pi * k / N, top + 10)
        x, y = polar(r_hall - 380, 2 * math.pi * k / N)
        h.hanging_light(x, y, gal_z)
    n_ground = len(h.vaults)
    for k in gallery:
        h.vault_at(r_hall, 2 * math.pi * k / N, gal_z + 10)
    h.vault_lights(high, gallery, dz=-60.0)

    # Roof and lantern.
    h.round_deck(apothem(16) - 150, r_hall + 150, roof_z, GLASS_CEILING)
    h.rail_ring(r_hall + 100, roof_z + 50)
    cap = h.stepped_dome(roof_z, [16, 9])
    for k in range(12):
        x, y = polar(1200, 2 * math.pi * (k + .5) / 12)
        h.hanging_light(x, y, roof_z)

    # Buttresses: radial tek walls stepping down outward, at chosen corners; the pair at
    # each door frames a porch with a glass roof.
    corners = [c for q in range(4) for c in (q * 12 + .5, q * 12 + 4.5, q * 12 + 7.5, q * 12 + 11.5)]
    for c in corners:
        a = 2 * math.pi * c / N
        rc = CELL / 2 / math.sin(math.pi / N)
        for step, storeys_up in ((0, 3), (1, 2), (2, 1)):
            for s in range(storeys_up):
                w = h.place(WALL, rc, a, 150 + 300 * step, 0, top + 150 + 300 * s, turn=90.0, role="buttress")
        for outside in (True, False):
            h.wall_torch(w, dz=60.0, outside=outside)
    rc = CELL / 2 / math.sin(math.pi / N)
    for q, a in enumerate(COMPASS):
        # The porch: a glass roof two storeys up between the door's flanking buttresses.
        for dx in (150, 450):
            h.place(GLASS_CEILING, rc, a, dx, 0, top + 600, role="porch")
        x, y = h.at(rc, a, 300)
        h.hanging_light(x, y, top + 600)
        for s in (1, -1):
            h.torch(r_hall, a, top + 10, dx=900, dy=s * 190)
        h.guard_pair(GRIFFIN if q % 2 == 0 else SABER, r_hall + 1500, a, top, 500, f"{QUARTERS[q]} Porch Warden")
    h.guard(OWL, 0, 0, cap + 50, "Lantern Watcher")

    h.rim(R_DECK, z)
    h.centre(top)
    h.sign = h.item_at(SIGN, r_hall + 1200, math.pi * 0.875, top + 10, role="sign")
    per_g, per_u = len(ground) // 4, len(gallery) // 4
    for q in range(4):
        g0, u0 = q * per_g + 1, n_ground + q * per_u + 1
        h.signpost(420, DIAGONALS[q], top + 10,
                   f"GROUND {g0} - {g0 + per_g - 1}\nGALLERY {u0} - {u0 + per_u - 1}\nramp this way")
    h.label_vaults()


def _citadel_walls(h: Dressed, R_DECK: float, top: float, gates_on: List[float]):
    """The citadel's outer curtain wall (tek, glass band, tek windows, a parapet walk with
    merlons and torches) with gates of tek double doors; returns its apothem, its storey
    keys and the gate segments."""
    N_OUT = 112
    storeys = [top + 150, top + 450, top + 750]
    gate = {k for k in range(N_OUT) if _near_axis(2 * math.pi * k / N_OUT, gates_on, 2.1 * math.pi / N_OUT)}
    r_out, s0 = h.ring(N_OUT, storeys[0], lambda k: TEK_DOOR if k in gate else WALL)
    _, s1 = h.ring(N_OUT, storeys[1], lambda k: GLASS)
    _, s2 = h.ring(N_OUT, storeys[2], lambda k: TEK_WINDOW if k % 2 else WALL)
    for s in storeys:
        h.pillar_ring(N_OUT, s, every=4)
    wall_top = top + 900
    h.round_deck(r_out - 450, r_out + 150, wall_top, CEILING)
    n_merlon = sides_for(r_out + 150, CELL)
    for k in range(n_merlon):
        h.put(HALF_WALL, apothem(n_merlon), 2 * math.pi * k / n_merlon, wall_top + 75, role="battlement")
    h.rail_ring(r_out - 430, wall_top + 50, skip=lambda a: _near_axis(a, DIAGONALS, 220.0 / (r_out - 450)))
    for k in range(0, 360, 10):
        h.torch(r_out - 150, math.radians(k + 5), wall_top + 10)
    # Wall torches on the outside of the curtain, either side of every buttress pillar.
    for k in range(0, N_OUT, 8):
        if k not in gate and k + 1 not in gate and k - 1 not in gate:
            h.wall_torch(s0[k], dz=60.0)
    # Flying stairs: three tek ramps on each diagonal climb outward onto the parapet walk.
    for a in DIAGONALS:
        for i in range(3):
            h.put(TEK_RAMP, r_out - 600 - 300 * i, a, top + 750 - 300 * i, role="ramp")
    return r_out, (s0, s1, s2), gate, N_OUT


def _gatehouse(h: Dressed, r_out: float, a: float, top: float) -> float:
    """An arched gatehouse in front of a 3-segment gate: side walls three storeys high run
    out two cells, an arch of tek windows spans their front above a passage two storeys
    tall, under a tek roof with merlons. Returns the roof's height."""
    half = 450.0
    for s in (1, -1):
        for step in range(2):
            for st in range(3):
                w = h.place(WALL, r_out, a, 150 + 300 * step, s * half, top + 150 + 300 * st, turn=90.0,
                            role="gatehouse")
                if st == 0 and step == 1:
                    h.wall_torch(w, dz=60.0, outside=s < 0)
    for t in (-300, 0, 300):
        h.place(TEK_WINDOW, r_out, a, 600, t, top + 750, role="gatehouse")
    roof = top + 900
    for i in range(2):
        for t in (-300, 0, 300):
            h.place(CEILING, r_out, a, 150 + 300 * i, t, roof, role="gatehouse")
            if t == 0:
                x, y = h.at(r_out, a, 150 + 300 * i, t)
                h.hanging_light(x, y, roof)
    for t in (-300, 0, 300):
        h.place(HALF_WALL, r_out, a, 600, t, roof + 75, role="battlement")
    for s in (1, -1):
        h.torch(r_out, a, top + 10, dx=780, dy=s * 330)
    return roof


def crown(h: Dressed) -> None:
    """The citadel crowned: a tek curtain wall with arched gatehouses at the compass gates,
    flying tek stairs on the diagonals up to a torch-lit parapet walk, an inner glass wall
    with glass gates on the diagonals, vaults lit from above along both walls, and in the
    court a stepped glass dome on eight columns over the teleporter and generator kiosks.
    Rexes guard the gatehouses, griffins sit on their roofs."""
    R_DECK = 7000.0
    z = 0.0
    h.round_deck(0, R_DECK, z)
    top = z + 50
    r_out, (s0, s1, s2), gate_out, N_OUT = _citadel_walls(h, R_DECK, top, COMPASS)
    for q, a in enumerate(COMPASS):
        roof = _gatehouse(h, r_out, a, top)
        h.guard_pair(REX, r_out + 1300, a, top, 520, f"{QUARTERS[q]} Gate Rex")
        h.guard(GRIFFIN, r_out + 300, a, roof, f"{QUARTERS[q]} Gate Griffin")

    N_IN = 64
    storeys = [top + 150, top + 450]
    gate_in = {k for k in range(N_IN) if _near_axis(2 * math.pi * (k + .5) / N_IN, DIAGONALS, 1.1 * math.pi / N_IN)}
    r_in, i0 = h.ring(N_IN, storeys[0], lambda k: GLASS_DOOR if k in gate_in else GLASS)
    _, i1 = h.ring(N_IN, storeys[1], lambda k: TEK_WINDOW if k % 2 else GLASS)
    for s in storeys:
        h.pillar_ring(N_IN, s, every=2)
    h.round_deck(r_in - 300, r_in + 150, top + 600, CEILING)
    for k in range(0, N_IN, 4):
        h.torch(r_in, 2 * math.pi * (k + 2) / N_IN, top + 610, dx=-150)

    spots = []
    for k in range(0, N_OUT, 2):
        if k not in gate_out and k + 1 not in gate_out and k - 1 not in gate_out \
                and not _near_axis(2 * math.pi * k / N_OUT, DIAGONALS, 300.0 / r_out):
            spots.append((2 * math.pi * k / N_OUT, 0, k))
    for k in range(0, N_IN, 2):
        if k not in gate_in:
            spots.append((2 * math.pi * k / N_IN, 1, k))
    quarter = lambda a: int((a % (2 * math.pi)) // (math.pi / 2))
    spots.sort(key=lambda s: (quarter(s[0]), s[1], s[0]))
    ranges: Dict[Tuple[int, int], List[int]] = {}
    for a, ring, k in spots:
        if ring == 0:
            h.vault_at(r_out, a, top + 10, inward=True)
            h.wall_light(s1[k], dz=-60.0)
        else:
            h.vault_at(r_in, a, top + 10, inward=False)
            h.wall_light(i1[k], dz=-60.0, outside=True)
        ranges.setdefault((quarter(a), ring), []).append(len(h.vaults))

    # Court: eight columns carry a glass roof and a stepped glass dome.
    r_pav = 1200.0
    for k in range(8):
        for s in storeys:
            col = h.put(PILLAR, r_pav, 2 * math.pi * (k + .5) / 8, s, role="column")
        h.wall_torch(col, dz=-60.0, depth=30.0)
    h.round_deck(apothem(16) - 150, r_pav + 150, top + 600, GLASS_CEILING)
    cap = h.stepped_dome(top + 600, [16, 10])
    h.guard(OWL, 0, 0, cap + 50, "Crown Watcher")

    h.rim(R_DECK, z, torches_every=10.0)
    h.centre(top)
    h.sign = h.item_at(SIGN, r_in - 600, math.pi, top + 10, role="sign")
    for q in range(4):
        a = DIAGONALS[q]
        outer, inner = ranges[(q, 0)], ranges[(q, 1)]
        h.signpost(420, a, top + 10, f"VAULTS {outer[0]} - {inner[-1]}\nthrough this gate")
        h.signpost(r_in + 700, a, top + 10, _ranges_text([("OUTER WALL", outer), ("INNER WALL", inner)]))
    h.label_vaults()


def sanctum(h: Dressed) -> None:
    """A walled sanctuary: the citadel's tek curtain wall (gates on the compass points,
    flying stairs on the diagonals) round a domed glass rotunda. Vaults line the rotunda's
    inside and the curtain wall; the garden between is lit by a ring of torches and guarded
    by sabers and direwolves; spinos stand outside the gates."""
    R_DECK = 7000.0
    z = 0.0
    h.round_deck(0, R_DECK, z)
    top = z + 50
    r_out, (s0, s1, s2), gate_out, N_OUT = _citadel_walls(h, R_DECK, top, COMPASS)
    for q, a in enumerate(COMPASS):
        for s in (1, -1):
            h.torch(r_out, a, top + 10, dx=300, dy=s * 560)
        h.guard_pair(SPINO, r_out + 1100, a, top, 560, f"{QUARTERS[q]} Gate Spino")

    # The rotunda: 36-sided glass hall, doors on the compass points, stepped glass dome.
    N = 36
    doors = {0, 9, 18, 27}
    r_hall, low = h.ring(N, top + 150, lambda k: GLASS_DOOR if k in doors else GLASS)
    _, high = h.ring(N, top + 450, lambda k: GLASS if k % 2 else TEK_WINDOW)
    for s in (top + 150, top + 450):
        h.pillar_ring(N, s, every=3)
    roof_z = top + 600
    dome = [27, 19, 12, 6]
    h.round_deck(apothem(dome[0]) - 150, r_hall + 150, roof_z, GLASS_CEILING)
    h.rail_ring(r_hall + 100, roof_z + 50)
    cap = h.stepped_dome(roof_z, dome)
    h.guard(OWL, 0, 0, cap + 50, "Sanctum Watcher")
    for a in COMPASS:
        for s in (1, -1):
            h.torch(r_hall, a, top + 10, dx=200, dy=s * 260)

    spots = []
    for k in range(N):
        if k not in doors:
            spots.append((2 * math.pi * k / N, 1, k))
    for k in range(0, N_OUT, 2):
        if k not in gate_out and k + 1 not in gate_out and k - 1 not in gate_out \
                and not _near_axis(2 * math.pi * k / N_OUT, DIAGONALS, 300.0 / r_out):
            spots.append((2 * math.pi * k / N_OUT, 0, k))
    quarter = lambda a: int((a % (2 * math.pi)) // (math.pi / 2))
    spots.sort(key=lambda s: (s[1] == 0, quarter(s[0]), s[0]))
    ranges: Dict[Tuple[int, int], List[int]] = {}
    for a, ring, k in spots:
        if ring == 1:
            h.vault_at(r_hall, a, top + 10)
            h.wall_light(high[k], dz=-80.0)
        else:
            h.vault_at(r_out, a, top + 10)
            h.wall_light(s1[k], dz=-60.0)
        ranges.setdefault((quarter(a), ring), []).append(len(h.vaults))

    # Garden: torch rings and guards on the diagonals.
    r_mid = (r_hall + r_out) / 2
    for k in range(32):
        h.torch(r_mid, 2 * math.pi * (k + .5) / 32, top + 10)
    for q, a in enumerate(DIAGONALS):
        h.guard_pair(SABER if q % 2 == 0 else DIREWOLF, r_mid, a, top, 350,
                     f"{QUARTERS[q]} Garden Warden", facing_out=False)

    h.rim(R_DECK, z, torches_every=10.0)
    h.centre(top)
    h.sign = h.item_at(SIGN, r_hall + 600, math.pi * 0.875, top + 10, role="sign")
    for q in range(4):
        hall = ranges.get((q, 1), [])
        h.signpost(420, DIAGONALS[q], top + 10, f"HALL {hall[0]} - {hall[-1]}\nthis way")
    for q, a in enumerate(COMPASS):
        # A gate opens between two quarters of the curtain wall.
        left, right = ranges.get(((q - 1) % 4, 0), []), ranges.get((q, 0), [])
        h.signpost(r_hall + 900, a + 0.12, top + 10, _ranges_text([("WALL", right)]))
        h.signpost(r_hall + 900, a - 0.12, top + 10, _ranges_text([("WALL", left)]))
    h.label_vaults()


DRESSED_DESIGNS: Dict[str, Callable[[Dressed], None]] = {
    "pantheon": pantheon, "lantern": lantern, "crown": crown, "sanctum": sanctum}


def portal_station(h: Dressed) -> None:
    """A small ground station with the public teleporter that leads up to the hubs: a
    12-sided glass pavilion with an open arch on each compass side, a tek-windowed upper
    storey under a glass roof and a little glass dome, four sealed generator kiosks on the
    diagonals, torches at the arches, signposts outside and two passive wardens. The skirt
    under the deck reaches two storeys down to hide uneven ground."""
    R_DECK, N = 1500.0, 12
    z = 0.0
    h.round_deck(0, R_DECK, z)
    top = z + 50
    doors = {0, 3, 6, 9}
    r_hall, _ = h.ring(N, top + 150, lambda k: GLASS_DOOR if k in doors else GLASS)
    _, upper = h.ring(N, top + 450, lambda k: TEK_WINDOW if k % 2 else WALL)
    for s in (top + 150, top + 450):
        h.pillar_ring(N, s)
    roof_z = top + 600
    h.round_deck(apothem(8) - 150, r_hall + 150, roof_z, GLASS_CEILING)
    h.rail_ring(r_hall + 100, roof_z + 50)
    h.stepped_dome(roof_z, [8])
    for k in range(8):
        x, y = polar(r_hall - 200, 2 * math.pi * (k + .5) / 8)
        h.hanging_light(x, y, roof_z)
    for k in upper:
        if k % 2 == 0 and k not in doors:
            h.wall_light(upper[k], dz=-60.0, outside=True)
    h.centre(top)
    for q, a in enumerate(COMPASS):
        for s in (1, -1):
            h.torch(r_hall, a, top + 10, dx=300, dy=s * 190)
        k = h.put(SIGNPOST, r_hall + 700, a + 0.18, top + 10, role="signpost")
        h.texts[k] = "PORTAL STATION\nPublic teleporter inside\nto the Reward Hubs"
    h.guard_pair(DIREWOLF, r_hall + 450, COMPASS[0], top, 380, "Portal Warden")
    h.rim(R_DECK, z, torches_every=30.0, glow_every=360.0)


def test_pad(h: Dressed) -> None:
    """A small round tek pad with a public teleporter, one sealed generator kiosk, a torch on
    each side and a skirt down to the ground: a quick teleport point for testing."""
    R_DECK = 750.0
    z = 0.0
    h.round_deck(0, R_DECK, z)
    top = z + 50
    h.teleporter = h.item_at(TELEPORTER, 0, 0, top + 10, role="teleporter")
    h.arrival = (-350.0, 0.0, top + 120)
    h.kiosk(450, DIAGONALS[0], top)
    for a in COMPASS[1:]:
        h.torch(R_DECK - 200, a, top + 10)
    h.rail_ring(R_DECK - 150, top + 50, skip=lambda a: _near_axis(a, [math.pi], 0.35))
    for dz in (-100.0, -400.0):
        h.wall_ring(sides_for(R_DECK - 160), z + dz, lambda k: WALL)


STATION_DESIGNS: Dict[str, Callable[[Dressed], None]] = {"portal_station": portal_station, "test_pad": test_pad}


def make_dressed(design: str, seed: int = 0) -> Dressed:
    h = Dressed(design, seed)
    {**DRESSED_DESIGNS, **STATION_DESIGNS}[design](h)
    return h
