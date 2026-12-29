"""A raid simulation for generated bases: how hard is it to get to the vault?

The base is cut into grid cells (300 uu) by storeys (300 uu, the deck's storey 0, the
dead space under it negative). Raiders move between neighbouring cells; between two
cells stands whatever piece is on their shared edge (a wall, a door in its frame, a
gate in a gateway) or, going up or down, on their shared face (a ceiling, the deck's
foundation). Breaking it costs C4: its hit points over what a charge does to its
material. Open air costs nothing, and raiders can come from any side, fly to any roof
or come in under the deck where it's open.

`simulate` finds the cheapest way in (Dijkstra) from every side, to the vault and to
each generator, and counts the turrets that see the cells on that way (line of sight
through the coverage grid): the cheapest breach, how exposed it is, how cheaply the
power can be cut.

Then the turrets themselves, from where raiders would be (the approach all round, hugging
walls, courtyards, roofs and the breach route): how many turrets see each spot on average,
the damage per second there, and the soak. Soaking is standing (or parking a dino) where
turrets shoot until they run dry: `soak time` is the fastest it can be done (each step
stands where the most still-loaded turrets see, and lasts until the slowest of them is
empty), `soak hp` the damage a soaker has to take for it (against dinos), and the one-by-one
numbers say how easy it is to soak turrets singly: for each turret the least fire one has
to face while it is shooting at you (`soak pressure`), and the share of turrets that can be
soaked from a spot no other turret sees (`one by one %`). One difficulty number comes from
all of it. It's an estimate: real raids use other explosives and tricks, and the game's
settings change damage.
"""
from __future__ import annotations

import heapq
import math
import random
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from .build import CELL, LEVEL, Layout, kit
from .categories import Category, category_of

# Hit points (ark.wiki.gg): walls and ceilings 10,000, foundations 15,000, doors and
# dino gates 6,250 (2 C4 for metal), the Tek forcefield 250,000.
HP = {Category.WALL: 10000.0, Category.CEILING: 10000.0, Category.FOUNDATION: 15000.0, Category.DOOR: 6250.0}
SHIELD_HP = 250000.0
# Damage of one C4 charge by material (ark.wiki.gg, C4 Charge): it breaks stone and wood
# outright; metal takes 3,544 a charge, tek 788.
C4_DAMAGE = {"Thatch": 11813.0, "Wood": 11813.0, "Adobe": 11813.0, "Stone": 11813.0, "Greenhouse": 3544.0,
             "Metal": 3544.0, "Tek": 788.0}
_MATERIAL = re.compile(r"(Thatch|Wood|Adobe|Stone|Metal|Tek|Greenhouse)")

Node = Tuple[int, int, int]   # cell i, cell j, storey k


@dataclass(frozen=True)
class TurretStats:
    """One turret: damage a shot (against players), shots a second, ammo a shot, the ammo
    loaded at build, hit points. `per_shot` 0: never runs dry here (Plant X lives on
    fertilizer and water, not counted)."""
    kind: str
    damage: float
    rps: float
    per_shot: int
    load: int
    hp: float

    @property
    def dps(self) -> float:
        return self.damage * self.rps

    def seconds(self, load: Optional[int] = None) -> float:
        """How long it fires before it's empty."""
        n = self.load if load is None else load
        return math.inf if self.per_shot <= 0 else n / self.per_shot / self.rps

    def soak_hp(self, load: Optional[int] = None) -> float:
        """Damage it does to dinos (2.2x) before it's empty."""
        n = self.load if load is None else load
        return 0.0 if self.per_shot <= 0 else n / self.per_shot * self.damage * DINO_FACTOR


# ark.wiki.gg: auto 77 a bullet at 2.86 a second (220 DPS), 3,000 HP; heavy 300 +15% a shot,
# four bullets a shot, 20,000 HP; tek 500 + 400
# splash, two shards a shot, 18,000 HP; it used 5.4 to 6 shards a second on a live server
# (2026-12-28), so 2.9 shots a second at two shards; Plant X 32 a shot,
# 1,500 HP. The game's own files (2026-12-29): auto, heavy and tek fire every 0.35 s, with 1, 4 and 2
# per shot; Plant X every 0.6 s, and it reaches 50 m where the others reach 60 (not modelled: it is
# 3% of the turrets). Auto and heavy only spend a bullet that does damage: near the edge of their
# range they seem to fire slowly. Turrets do 2.2x to dinos. Loads are what the workbench and the raid
# manager put in at build (1,400 / 2,500 bullets, 1,500 shards).
DINO_FACTOR = 2.2
TURRET_STATS: Dict[str, TurretStats] = {
    "StructureTurretBaseBP_C": TurretStats("auto", 77.0, 2.86, 1, 1400, 3000.0),
    "StructureTurretBaseBP_Heavy_C": TurretStats("heavy", 345.0, 2.86, 4, 2500, 20000.0),
    "StructureTurretTek_C": TurretStats("tek", 900.0, 2.9, 2, 1500, 18000.0),
    "StructureTurretPlant_C": TurretStats("plant", 32.0, 1.67, 0, 0, 1500.0),
}


def turret_stats(cls: str) -> TurretStats:
    return TURRET_STATS.get(cls, TURRET_STATS["StructureTurretBaseBP_C"])


def material_of(cls: str) -> str:
    m = _MATERIAL.search(cls)
    return m.group(1) if m else "Metal"


def c4_cost(cls: str) -> float:
    """C4 charges to break one piece of class `cls` (fractions kept: they add up)."""
    cat = category_of(cls)
    hp = HP.get(cat, 10000.0)
    if "Gate" in cls and cat is Category.DOOR:
        hp = 6250.0
    return hp / C4_DAMAGE.get(material_of(cls), 3544.0)


@dataclass
class Breach:
    c4: float                       # charges along the cheapest way in
    path: List[Node]
    pieces: int                     # pieces broken on the way
    exposure: float = 0.0           # mean turrets seeing each cell on the way
    exposure_peak: int = 0


@dataclass
class RaidReport:
    vault: Optional[Breach]
    by_side: Dict[str, float] = field(default_factory=dict)   # side (N, NE...) -> charges to the vault from there
    power_c4: Optional[float] = None                          # charges to the cheapest generator
    generators: int = 0
    turrets: int = 0
    shield: bool = False
    soak: Optional["Soak"] = None
    difficulty: float = 0.0

    def as_dict(self) -> Dict[str, object]:
        v = self.vault
        return {"vault c4": round(v.c4, 1) if v else None, "pieces to break": v.pieces if v else None,
                "exposure": round(v.exposure, 2) if v else None, "exposure peak": v.exposure_peak if v else None,
                "weakest side": min(self.by_side, key=self.by_side.get) if self.by_side else None,
                "sides c4": {k: round(x, 1) for k, x in self.by_side.items()},
                "power c4": round(self.power_c4, 1) if self.power_c4 is not None else None,
                "generators": self.generators, "turrets": self.turrets, "shield": self.shield,
                **(self.soak.as_dict() if self.soak else {}),
                "difficulty": round(self.difficulty, 1)}


@dataclass
class Soak:
    """What the turrets do to raiders (see the module's notes)."""
    coverage_avg: float = 0.0        # turrets seeing a raider's spot, on average (weighted)
    dps_avg: float = 0.0             # damage a second at a raider's spot, on average (against players)
    dps_peak: float = 0.0
    route_dps: float = 0.0           # on average along the cheapest way to the vault
    soak_time: float = 0.0           # seconds, soaking as many at once as one can
    soak_steps: int = 0              # spots to stand on for that
    soak_hp: float = 0.0             # damage to dinos while soaking them all dry
    one_by_one: float = 0.0          # share of soakable turrets that have a spot only they see
    pressure: float = 0.0            # least DPS one faces soaking a turret, on average over turrets
    pressure_peak: float = 0.0       # ... for the hardest one
    soakable: int = 0                # turrets that see somewhere raiders would be (and run dry)
    blind: int = 0                   # turrets that see none of it (inside: met on the way in)

    def as_dict(self) -> Dict[str, object]:
        return {"coverage avg": round(self.coverage_avg, 2), "dps avg": round(self.dps_avg),
                "dps peak": round(self.dps_peak), "route dps": round(self.route_dps),
                "soak time s": round(self.soak_time), "soak spots": self.soak_steps,
                "soak hp M": round(self.soak_hp / 1e6, 2), "one by one %": round(100 * self.one_by_one),
                "soak pressure dps": round(self.pressure), "soak pressure peak": round(self.pressure_peak),
                "soakable": self.soakable, "blind turrets": self.blind}


def soak(seen: np.ndarray, weights: np.ndarray, stats: Sequence[TurretStats],
         loads: Optional[Sequence[Optional[int]]] = None, route: Optional[np.ndarray] = None) -> Soak:
    """The soak numbers from `seen` (turrets x spots raiders would be at, `weights` per spot),
    each turret's stats and loads; `route` marks the spots on the way to the vault."""
    out = Soak()
    n, m = seen.shape if seen.ndim == 2 else (0, 0)
    if not n or not m:
        return out
    loads = list(loads) if loads is not None else [None] * n
    dps = np.array([s.dps for s in stats])
    secs = np.array([s.seconds(l) for s, l in zip(stats, loads)])
    hp = np.array([s.soak_hp(l) for s, l in zip(stats, loads)])
    w = weights / weights.sum() if weights.sum() > 0 else np.full(m, 1.0 / m)
    counts = seen.sum(axis=0)
    fire = dps @ seen
    out.coverage_avg = float(counts @ w)
    out.dps_avg = float(fire @ w)
    out.dps_peak = float(fire.max())
    if route is not None and route.any():
        out.route_dps = float(fire[route].mean())
    sees = seen.any(axis=1)
    drains = sees & np.isfinite(secs)
    out.soakable = int(drains.sum())
    out.blind = int((~sees).sum())
    out.soak_hp = float(hp[drains].sum())
    # Fastest soak: stand where the most loaded turrets see, until the slowest of them is dry.
    left = drains.copy()
    while left.any():
        c = seen[left].sum(axis=0)
        p = int(np.argmax(c))
        group = left & seen[:, p]
        out.soak_time += float(secs[group].max())
        out.soak_steps += 1
        left &= ~group
    # One by one: the least fire faced while each turret shoots at you.
    least, alone = [], []
    for t in np.nonzero(drains)[0]:
        cols = seen[t]
        least.append(float(fire[cols].min()))
        others = fire[cols] - dps[t]
        alone.append(bool(others.min() < 1.0))
    if least:
        out.pressure = float(np.mean(least))
        out.pressure_peak = float(np.max(least))
        out.one_by_one = float(np.mean(alone))
    return out


class _Barriers:
    """What stands on each cell edge and face, in C4."""

    def __init__(self, layout: Layout, deck_z: float):
        self.deck_z = deck_z
        self.edges: Dict[Tuple[int, int, int], float] = defaultdict(float)   # (2x, 2y, storey) of edge middles
        self.faces: Dict[Tuple[int, int, int], float] = defaultdict(float)   # (i, j, boundary under storey k)
        frames: Dict[Tuple[int, int, int], Tuple[int, str]] = {}
        doors: Dict[Tuple[int, int, int], str] = {}
        gates: List = []
        for p in layout.pieces:
            cat = category_of(p.cls)
            if 5 < p.rotation.tilt < 175 and cat is not Category.WALL:
                continue
            x, y, z = p.position
            if cat in (Category.WALL, Category.DOOR):
                if "Half" in p.cls or "Railing" in p.cls:
                    continue
                k = (z - (deck_z + kit.WALL_ON_FOUNDATION_Z)) / LEVEL
                if abs(k - round(k)) > 0.15 or abs((p.rotation.yaw + 45.0) % 90.0 - 45.0) > 5.0:
                    continue  # not on a storey, or not along the grid (the sides of edge triangles)
                key = (round(2 * x / CELL), round(2 * y / CELL), round(k))
                if "Gate" in p.cls and cat is Category.DOOR:
                    gates.append((key, p.cls))
                elif "GateFrame" in p.cls:
                    run = p.rotation.rotate((0.0, 1.0, 0.0))
                    along_y = abs(run[1]) > abs(run[0])
                    for s in (-1, 1):
                        edge = (key[0], key[1] + s, key[2]) if along_y else (key[0] + s, key[1], key[2])
                        frames[edge] = (0, p.cls)
                elif "Doorframe" in p.cls:
                    frames[key] = (0, p.cls)
                elif cat is Category.DOOR:
                    doors[key] = p.cls
                else:
                    self.edges[key] += c4_cost(p.cls)
            elif cat in (Category.CEILING, Category.FOUNDATION):
                if "Tri" in p.cls or "Doorway" in p.cls:
                    continue
                kb = (z - (deck_z + kit.WALL_ON_FOUNDATION_Z - kit.CEILING_ON_WALL_Z)) / LEVEL
                if cat is Category.FOUNDATION:
                    kb = (z - deck_z) / LEVEL
                if abs(kb - round(kb)) > 0.2:
                    continue
                i, j = round(x / CELL), round(y / CELL)
                if abs(x / CELL - i) > 0.1 or abs(y / CELL - j) > 0.1:
                    continue  # ledges and the like hang off the grid's cells
                self.faces[(i, j, round(kb))] += c4_cost(p.cls)
        for key, door_cls in doors.items():
            self.edges[key] += c4_cost(door_cls)
        for key, gate_cls in gates:
            # The gate fills the gateway's two edges either side of its middle.
            for edge, (_, frame_cls) in frames.items():
                if edge[2] == key[2] and abs(edge[0] - key[0]) + abs(edge[1] - key[1]) == 1:
                    self.edges[edge] = max(self.edges[edge], c4_cost(gate_cls))

    def horizontal(self, a: Node, b: Node) -> float:
        return self.edges.get((a[0] + b[0], a[1] + b[1], a[2]), 0.0)

    def vertical(self, lower: Node) -> float:
        """Between storey k and k+1 of a cell."""
        return self.faces.get((lower[0], lower[1], lower[2] + 1), 0.0)


def _bounds(layout: Layout, deck_z: float) -> Tuple[range, range, range]:
    xs = [p.position[0] for p in layout.pieces]
    ys = [p.position[1] for p in layout.pieces]
    zs = [p.position[2] for p in layout.pieces]
    i0, i1 = math.floor(min(xs) / CELL) - 2, math.ceil(max(xs) / CELL) + 2
    j0, j1 = math.floor(min(ys) / CELL) - 2, math.ceil(max(ys) / CELL) + 2
    # Storeys from the lowest one above the ground (terrain near the layout's `level`) to above the top.
    k0 = math.ceil((layout.level - 50.0 - (deck_z + kit.WALL_ON_FOUNDATION_Z - LEVEL / 2)) / LEVEL)
    k1 = math.ceil((max(zs) - deck_z) / LEVEL) + 2
    return range(i0, i1 + 1), range(j0, j1 + 1), range(min(k0, 0), k1 + 1)


def _dijkstra(bar: _Barriers, bounds, sources: Iterable[Node]) -> Tuple[Dict[Node, float], Dict[Node, Node]]:
    ir, jr, kr = bounds
    dist: Dict[Node, float] = {}
    prev: Dict[Node, Node] = {}
    heap = []
    for s in sources:
        dist[s] = 0.0
        heap.append((0.0, s))
    heapq.heapify(heap)
    while heap:
        d, u = heapq.heappop(heap)
        if d > dist.get(u, math.inf):
            continue
        i, j, k = u
        steps = []
        for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            v = (i + di, j + dj, k)
            if v[0] in ir and v[1] in jr:
                steps.append((v, bar.horizontal(u, v)))
        if k + 1 in kr:
            steps.append(((i, j, k + 1), bar.vertical(u)))
        if k - 1 in kr:
            steps.append(((i, j, k - 1), bar.vertical((i, j, k - 1))))
        for v, w in steps:
            nd = d + w + 1e-4   # a hair per step: of equal ways, the shortest
            if nd < dist.get(v, math.inf):
                dist[v] = nd
                prev[v] = u
                heapq.heappush(heap, (nd, v))
    return dist, prev


def _path(prev: Dict[Node, Node], goal: Node) -> List[Node]:
    out = [goal]
    while out[-1] in prev:
        out.append(prev[out[-1]])
    return out[::-1]


_SIDES = ("E", "NE", "N", "NW", "W", "SW", "S", "SE")


def simulate(layout: Layout, deck_z: float, vault: Optional[int], turrets: Sequence[int] = (),
             generators: Sequence[int] = (), shield: Optional[int] = None, grid=None,
             loads: Optional[Dict[str, int]] = None, targets=None) -> RaidReport:
    """The raid report for a layout (see the module's notes): `vault`, `turrets`,
    `generators` and `shield` are layout keys. `loads` (turret class -> ammo) overrides
    the loads in TURRET_STATS; `targets` (coverage.Targets) where raiders would be."""
    from . import coverage as cv
    bar = _Barriers(layout, deck_z)
    bounds = _bounds(layout, deck_z)
    ir, jr, kr = bounds
    ci, cj = (ir[0] + ir[-1]) / 2, (jr[0] + jr[-1]) / 2
    rim = [(i, j, k) for i in ir for j in jr for k in kr if i in (ir[0], ir[-1]) or j in (jr[0], jr[-1])]
    rim += [(i, j, kr[-1]) for i in ir for j in jr]   # from the sky

    def node_of(key: int) -> Node:
        x, y, z = layout.pieces[key].position
        return (round(x / CELL), round(y / CELL), math.floor((z + 1 - (deck_z + kit.WALL_ON_FOUNDATION_Z - LEVEL / 2)) / LEVEL))

    report = RaidReport(None, generators=len(generators), turrets=len(turrets), shield=shield is not None)
    shield_c4 = SHIELD_HP / C4_DAMAGE["Metal"] if shield is not None else 0.0
    dist, prev = _dijkstra(bar, bounds, rim)
    if vault is not None:
        goal = node_of(vault)
        if goal in dist:
            path = _path(prev, goal)
            pieces = sum(1 for a, b in zip(path, path[1:])
                         if (bar.horizontal(a, b) if a[2] == b[2] else bar.vertical(min(a, b, key=lambda n: n[2]))) > 0)
            report.vault = Breach(dist[goal] + shield_c4, path, pieces)
            # Per side: sources on that side's stretch of the rim (and the sky for every side).
            for s, name in enumerate(_SIDES):
                lo = math.radians(s * 45 - 22.5)
                src = [n for n in rim if n[2] < kr[-1] and _in_sector(n[0] - ci, n[1] - cj, lo)]
                d2, _ = _dijkstra(bar, bounds, src)
                if goal in d2:
                    report.by_side[name] = d2[goal] + shield_c4
    route = np.zeros((0, 3))
    if report.vault is not None:
        route = np.array([(n[0] * CELL, n[1] * CELL, deck_z + kit.WALL_ON_FOUNDATION_Z + LEVEL * n[2] - 40)
                          for n in report.vault.path])
    if turrets:
        grid = grid or cv.build_grid(layout)
        eyes = np.array([_eye(layout, t) for t in turrets])
        if targets is None:
            targets = cv.raid_targets(layout, grid, deck_z, random.Random(0), most=240)
        points = np.vstack([targets.points.reshape(-1, 3), route]) if len(route) else targets.points
        weights = np.concatenate([targets.weights, np.ones(len(route))])
        on_route = np.zeros(len(points), dtype=bool)
        on_route[len(targets.points):] = True
        seen = cv.visibility(grid, eyes, points)
        if report.vault is not None and on_route.any():
            per = seen[:, on_route].sum(axis=0)
            report.vault.exposure = float(per.mean())
            report.vault.exposure_peak = int(per.max())
        classes = [layout.pieces[t].cls for t in turrets]
        report.soak = soak(seen, weights, [turret_stats(c) for c in classes],
                           [(loads or {}).get(c) for c in classes], on_route)
    if generators:
        costs = [dist.get(node_of(g), math.inf) for g in generators]
        report.power_c4 = min(costs) if costs else None
    report.difficulty = difficulty(report)
    return report


# Weights of the soak in the difficulty (in C4-equivalents): a million HP to soak, a minute
# of soaking, and a thousand DPS faced on the softest way to soak each turret.
SOAK_HP_WEIGHT = 0.6
SOAK_MINUTE_WEIGHT = 0.4
PRESSURE_WEIGHT = 1.5


def difficulty(report: RaidReport) -> float:
    """Charges to the vault, made worse by the fire on the way in; plus the work of soaking
    the turrets (damage to take, time, and how much fire one faces even soaking them one by
    one, less when many can be soaked alone); plus cutting the power when there's more than
    one generator."""
    v = report.vault
    if v is None:
        return 0.0
    s = report.soak or Soak()
    breach = v.c4 * (1.0 + 0.15 * v.exposure + 0.1 * s.route_dps / 1000.0)
    work = SOAK_HP_WEIGHT * s.soak_hp / 1e6 + SOAK_MINUTE_WEIGHT * s.soak_time / 60.0 \
        + PRESSURE_WEIGHT * s.pressure / 1000.0 * s.soakable ** 0.5 * (1.0 - 0.5 * s.one_by_one)
    power = 0.25 * (report.power_c4 or 0.0) * (report.generators > 1)
    return breach + work + power


def _in_sector(dx: float, dy: float, lo: float) -> bool:
    a = math.atan2(dy, dx) % (2 * math.pi)
    lo %= 2 * math.pi
    hi = (lo + math.radians(45)) % (2 * math.pi)
    return lo <= a < hi if lo < hi else (a >= lo or a < hi)


def _eye(layout: Layout, key: int) -> Tuple[float, float, float]:
    p = layout.pieces[key]
    up = p.rotation.rotate((0.0, 0.0, 1.0))
    return (p.position[0] + up[0] * 60, p.position[1] + up[1] * 60, p.position[2] + up[2] * 60)
