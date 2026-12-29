"""Raid bases for every kind of place a marker can stand for, not only main bases and towers (S8).

    gen = generate_place(spot, "medium", seed=3)        # by spot.spot_type
    gen.problems                                        # check() plus the kind's own rules

Kinds (the marker rules in `spots.DEFAULT_MARKERS`):
- **cliff**: on a cliff edge, the marker's heading pointing out over the drop. The part over the drop stands on a
  sheer wall down the cliff face, upper floors step out over it, and wall turrets look down it. `edge` and `drop`
  (or `ground`) give the cliff.
- **outpost**: a low, thick bunker filling its small spot: battlements, ledges and wall turrets on every side.
- **vault**: a small, deep strongroom: a solid block round the loot, few turrets, many charges to the loot.
- **wall_run**: a fortified wall between two markers (`spot.ends`): curtain, towers along it at varied spacing and
  heights (some bulging out to both sides), a keep in the middle with the loot behind as many wall layers as the
  tier has, turrets on both sides.
- **main**/**huge**/**tower**: as `generate_main` and `generate_tower`.

Every kind is parametrised by the genome (`style`, `creativity`, `genome`), so seeds give different bases, not one
block. `compound_spots` puts towers on range rings round a main spot (their turret cover overlapping), with wall runs
between the outer ones; `generate_compound` builds them all with the turret cap kept compound-wide.
"""
from __future__ import annotations

import math
import random
from dataclasses import replace
from typing import Callable, Dict, List, Optional, Sequence, Tuple
from uuid import uuid4

from .arch import Massing, footprint
from .attachments import AttachmentModel, default_model
from .build import CELL, LEVEL
from .categories import Category
from .corpus import Piece
from .coverage import RANGE
from .genome import Genome, genome_for, plan
from .geometry import Frame
from .generate import (TIERS, TURRET_CAP, TURRET_CAP_RADIUS, Generated, GroundFn, Tier, _finish, _generate,
                       _local_ground, _upright, generate_main, generate_tower)
from .spots import Spot

PLACE_KINDS = ("cliff", "outpost", "vault", "wall_run")
CLIFF_DROP = 1800.0       # uu the ground falls beyond a cliff's edge when nothing says
PLACE_OVERLAP = 0.8       # turret cover of the place kinds stacks crossfire like the big tiers' (see Tier.overlap)


# -- massings ---------------------------------------------------------------------------------------

def _wall_run_massing(length_cells: int, keep: int):
    """A massing along x: a curtain one cell wide, towers at both ends and along it (spacing and height from the
    genome), some of them three cells across, and in the middle a keep reaching `keep` cells out from the loot on
    every side: `keep` + 1 wall layers fit round it (a gatehouse one cell wide had room for two)."""
    def make(nx: int, ny: int, base: int, extra: int, genome: Genome, r: random.Random) -> Massing:
        half = max(1, length_cells // 2)
        curtain = max(2, base)
        spacing = 3 + round((1 - genome.spikiness) * 3)          # spiky genomes: towers close together
        cells, h = set(), {}
        for i in range(-half, half + 1):
            cells.add((i, 0))
            h[(i, 0)] = curtain
        stops = sorted({-half, half, *range(-half + spacing, half, spacing)})
        for i in stops:
            rise = 1 + round(extra * (0.2 + genome.height) * (0.6 + 0.4 * r.random()))
            h[(i, 0)] = curtain + rise
            if r.random() < 0.35 + 0.5 * genome.bastions:          # bulges to both sides
                for j in (-1, 1):
                    cells.add((i, j))
                    h[(i, j)] = curtain + rise - (r.random() < 0.5)
        top = curtain + 2 + round(extra * genome.height)
        cut = keep > 1 and r.random() < 0.5                      # without its corners: the loot lies as deep
        for i in range(-keep, keep + 1):
            for j in range(-keep, keep + 1):
                out = max(abs(i), abs(j))
                if cut and abs(i) == abs(j) == keep:
                    continue
                cells.add((i, j))
                h[(i, j)] = max(curtain, top - out + (out == keep and r.random() < 0.4 * genome.spikiness))
        return Massing(cells, h, "wall run", f"towers every {spacing}")
    return make


def _vault_massing(rng: random.Random):
    """A small solid block: 3 x 3 (or a plus with arms) round the loot, two to four storeys."""
    def make(nx: int, ny: int, base: int, extra: int, genome: Genome, r: random.Random) -> Massing:
        shape = r.choice(("rect", "rect", "plus", "octo"))
        cells = footprint(shape, 3, 3, r) | {(0, 0)}
        top = max(2, base) + round(extra * genome.height)
        h = {c: top - (c != (0, 0) and r.random() < 0.3 * genome.spikiness) for c in cells}
        h[(0, 0)] = top + (r.random() < genome.spikiness)
        return Massing(cells, h, f"vault/{shape}", "block")
    return make


def _bunker_massing(rng: random.Random):
    """Low and wide: the genome's footprint, then every cell brought down to one or two storeys."""
    def make(nx: int, ny: int, base: int, extra: int, genome: Genome, r: random.Random) -> Massing:
        m = plan(nx, ny, base, extra, genome, r)
        low = {c: max(1, min(v, base + (r.random() < 0.4 * genome.spikiness))) for c, v in m.heights.items()}
        if m.shape.startswith("compound"):
            low = {c: (0 if v == 0 else max(1, min(v, base + 1))) for c, v in m.heights.items()}
        return Massing(m.cells, low, f"bunker/{m.shape}", "low")
    return make


# -- the ground of a cliff ---------------------------------------------------------------------------

def _cliff_ground(spot: Spot, ground: Optional[GroundFn], edge: float, drop: Optional[float]) -> GroundFn:
    """The cliff in the spot's frame: from `ground` where it knows, else level up to `edge` (uu along the marker's
    heading) and `drop` lower beyond it."""
    known = _local_ground(spot, ground)
    fall = drop if drop is not None else CLIFF_DROP

    def local(x: float, y: float) -> Optional[float]:
        g = known(x, y) if known is not None else None
        if g is not None:
            return g
        return 0.0 if x < edge else -fall
    return local


# -- one place --------------------------------------------------------------------------------------

def _scaled(t: Tier, turrets: float = 1.0, band: Optional[float] = 1.0, budget: float = 1.0, **changes) -> Tier:
    lo, hi = t.turrets
    changes.setdefault("overlap", max(t.overlap, PLACE_OVERLAP))
    changes.setdefault("under_mounts", not t.upright)       # turrets under overhangs see who hides there
    out = replace(t, turrets=tuple(min(TURRET_CAP, max(least, round(n * turrets))) for n, least in ((lo, 6), (hi, 8))),
                  budget=max(200, round(t.budget * budget)), **changes)
    if band is None:
        return replace(out, band=(0.0, 1e9))
    return replace(out, band=(t.band[0] * band, t.band[1] * band), min_c4=t.min_c4 * band)


def _place(kind: str, spot: Spot, tier: str, seed: int, model: Optional[AttachmentModel], others: Sequence[Piece],
           turrets: Optional[int], style: Optional[str], creativity: float, genome: Optional[Genome],
           available, ground: Optional[GroundFn], forcefield: Optional[bool], upright: bool,
           edge: float = 0.0, drop: Optional[float] = None) -> Generated:
    if kind not in PLACE_KINDS:
        raise ValueError(f"not a place kind: {kind}")
    base_tier = _upright(TIERS[tier]) if upright else TIERS[tier]
    rng = random.Random(f"{kind}/{tier}/{style}/{seed}")
    model = model or default_model()
    styles = {"cliff": ["keep", "industrial", "mushroom", "sentinels", "chaos", "citadel"],
              "outpost": ["bunker", "starfort", "vaultkeep", "rotunda", "star", "chaos"],
              "vault": ["vaultkeep", "bunker", "keep", "temple"],
              "wall_run": ["keep", "citadel", "industrial", "starfort", "chaos"]}[kind]
    name, g = ("custom", genome) if genome is not None else genome_for(rng, style or rng.choice(styles), creativity)
    fit = max(1, int(min(spot.footprint) // CELL) - 2)
    local_ground = _local_ground(spot, ground)
    massing = None
    if kind == "cliff":
        g = g.with_(overhang=max(g.overhang, 0.6), ledges=max(g.ledges, 0.7), wallguns=0.0 if upright else max(g.wallguns, 0.5),
                    height=min(1.0, g.height + 0.2), interior=max(g.interior, 0.45), yard=0.0, bastions=min(g.bastions, 0.3), stilts=min(g.stilts, 0.3),
                    outposts=min(g.outposts, 0.3))
        t = _scaled(base_tier, turrets=1.0, band=0.85, budget=0.9, skirt_guns=3)
        local_ground = _cliff_ground(spot, ground, edge, drop)
        size = (min(t.cells[0], fit), min(t.cells[1], fit), t.levels, t.extra)
    elif kind == "outpost":
        g = g.with_(height=min(g.height, 0.3), solidity=1.0, windows=min(g.windows, 0.1), battlements=max(g.battlements, 0.6),
                    ledges=max(g.ledges, 0.6), wallguns=0.0 if upright else max(g.wallguns, 0.5), outposts=0.0,
                    stilts=0.0, size=1.0, interior=max(g.interior, 0.6), pylons=min(g.pylons, 0.15), spires=0.0, crowns=min(g.crowns, 0.45),
                    hats=min(g.hats, 0.3))
        t = _scaled(base_tier, turrets=0.8, band=0.6, budget=0.6, outposts=(0, 0), gate=min(base_tier.gate, 0.3),
                    tower_levels=base_tier.tower_levels)
        massing = _bunker_massing(rng)
        size = (fit, fit, 1, 1)
    elif kind == "vault":
        g = g.with_(solidity=1.0, windows=0.0, outposts=0.0, yard=0.0, stilts=0.0, layers=1.0, interior=0.6,
                    route=min(g.route, 0.3), wallguns=0.0 if upright else max(g.wallguns, 0.4))
        t = _scaled(base_tier, turrets=0.5, band=None, budget=0.35, outposts=(0, 0), gate=0.0, spikes=False,
                    inner_material="Tek", min_c4=base_tier.min_c4 * 1.5)
        massing = _vault_massing(rng)
        spot = replace(spot, footprint=(max(spot.footprint[0], 3 * CELL), max(spot.footprint[1], 3 * CELL)))
        size = (3, 3, max(2, base_tier.levels), max(1, base_tier.extra // 2))
    else:                                                     # a wall run
        length = math.dist(spot.ends[0][:2], spot.ends[1][:2]) if spot.ends else spot.footprint[0]
        n_cells = max(5, int(length // CELL) | 1)
        keep = min(max(2, base_tier.layers[1] - 1), n_cells // 2)
        g = g.with_(yard=0.0, outposts=0.0, stilts=0.0, solidity=1.0, layers=1.0, route=min(g.route, 0.3),
                    interior=max(g.interior, 0.55), wallguns=0.0 if upright else max(g.wallguns, 0.4),
                    battlements=max(g.battlements, 0.6), ledges=max(g.ledges, 0.5))
        share = min(1.2, n_cells / 14)
        t = _scaled(base_tier, turrets=max(0.6, share), band=None, budget=max(0.5, share) + 0.4, outposts=(0, 0), skirt_guns=2,
                    spikes=False, inner_material="Tek",
                    min_c4=base_tier.min_c4 * (1.5 if base_tier.forcefield else 2))   # Tek walls alone: 63.5 on a fortress
        massing = _wall_run_massing(n_cells, keep)
        spot = replace(spot, footprint=(max(spot.footprint[0], n_cells * CELL),
                                        max(spot.footprint[1], (2 * keep + 1) * CELL)))
        size = (n_cells, 2 * keep + 1, max(2, base_tier.levels), base_tier.extra)
    if upright:
        g = g.with_(wallguns=0.0)
    n = turrets if turrets is not None else rng.randint(*t.turrets)
    b, g = _generate(kind, spot, t, rng, model, g, size, n, available, local_ground, forcefield, massing)
    gen = _finish(spot, tier, seed, b.layout, others, style=name, genome=g,
                  massing=f"{kind}: {b.massing.shape}/{b.massing.scheme}", features=b.features, raid=b.raid,
                  outposts=b.outposts)
    gen.features["kind"] = kind                                   # type: ignore[assignment]
    gen.problems += check_place(gen, kind, local_ground)
    return gen


def generate_place(spot: Spot, tier: str = "starter", seed: int = 0, model: Optional[AttachmentModel] = None,
                   others: Sequence[Piece] = (), turrets: Optional[int] = None, style: Optional[str] = None,
                   creativity: float = 0.5, genome: Optional[Genome] = None,
                   available: Optional[Callable[[str], bool]] = None, ground: Optional[GroundFn] = None,
                   forcefield: Optional[bool] = None, upright: bool = False, kind: Optional[str] = None,
                   edge: float = 0.0, drop: Optional[float] = None) -> Generated:
    """A base for `spot`, by its kind (`kind`, else `spot.spot_type`): see the module documentation. The arguments
    are those of `generate_main`, plus `edge` and `drop` (cliff: where the edge
    runs along the marker's heading, and how far the ground falls beyond it) for when `ground` doesn't say."""
    kind = kind or spot.spot_type
    common = dict(model=model, others=others, turrets=turrets, style=style, creativity=creativity, genome=genome,
                  available=available, ground=ground, forcefield=forcefield, upright=upright)
    if kind in ("main", "huge"):
        return generate_main(spot, tier, seed, **common)
    if kind == "tower":
        return generate_tower(spot, tier, seed, **common)
    return _place(kind, spot, tier, seed, edge=edge, drop=drop, **common)


# -- each kind's own rules --------------------------------------------------------------------------

def check_place(gen: Generated, kind: str, ground: Optional[GroundFn] = None) -> List[str]:
    """What a kind needs beyond `generate.check` (empty when nothing):
    cliff: the deck clear of the high side, a wall down the face where it stands over the drop;
    outpost: low (at most four storeys over the deck, and the crown);
    vault: the loot behind at least the tier's least charges;
    wall_run: the same, reaching from end to end, turrets on both sides."""
    problems: List[str] = []
    frame = Frame(gen.spot.position, gen.spot.yaw)
    local = {u: frame.to_local(p.position) for u, p in gen.pieces.items()}
    deck = [local[u][2] for u, p in gen.pieces.items() if p.category is Category.FOUNDATION]
    deck_z = max(deck) if deck else 0.0
    turrets = [u for u, p in gen.pieces.items() if p.category is Category.TURRET]
    if kind == "cliff":
        over = [u for u, (x, y, z) in local.items() if ground is not None and (ground(x, y) or 0.0) < -LEVEL
                and gen.pieces[u].category is Category.WALL and z < deck_z - LEVEL]
        if ground is not None and any((ground(x, 0.0) or 0.0) < -LEVEL for x, _, _ in local.values()) and not over:
            problems.append("nothing walls in the part over the drop")
    elif kind == "outpost":
        top = max((local[u][2] for u, p in gen.pieces.items() if p.category not in (Category.TURRET, Category.GENERATOR)),
                  default=0.0)
        if top - deck_z > 5 * LEVEL + 10:                    # four storeys and the crown on them
            problems.append(f"an outpost {round((top - deck_z) / LEVEL)} storeys high")
    if kind in ("vault", "wall_run"):
        least = TIERS[gen.tier].min_c4 * (0.75 if kind == "vault" else 1.0)
        c4 = (gen.raid or {}).get("vault c4") or 0.0
        if c4 < least:
            problems.append(f"the loot takes only {c4} C4 (at least {least:.1f} wanted)")
    if kind == "wall_run":
        xs = [x for x, _, _ in local.values()]
        want = (math.dist(gen.spot.ends[0][:2], gen.spot.ends[1][:2]) if gen.spot.ends else gen.spot.footprint[0]) / 2
        if xs and (min(xs) > -want + 2 * CELL or max(xs) < want - 2 * CELL):
            problems.append("the wall doesn't reach from end to end")
        sides = {1 if local[u][1] > 0 else -1 for u in turrets if abs(local[u][1]) > 10}
        if turrets and len(sides) < 2:
            problems.append("turrets on one side of the wall only")
    return problems


# -- compounds: towers on range rings ---------------------------------------------------------------

RINGS = {"low": 0.25, "mid": 0.55, "high": 0.85}      # share of the turret range out from the main base's edge


def compound_spots(main: Spot, rings: Sequence[str] = ("low", "high"), reach: float = RANGE, tower_cells: int = 3,
                   walls: bool = True, rng: Optional[random.Random] = None) -> List[Spot]:
    """Tower spots on rings round `main` (at its edge plus a share of the turret `reach`), so that each tower's
    cover overlaps its neighbours' (at most 0.8 of the reach apart along the ring) and the next ring's; rings turn
    against each other. With `walls`, wall runs join neighbouring towers of the outermost ring."""
    rng = rng or random.Random(0)
    edge = max(main.footprint) / 2
    out: List[Spot] = []
    outer: List[Spot] = []
    for k, ring in enumerate(rings):
        r = edge + RINGS[ring] * reach + tower_cells * CELL / 2
        n = max(3, math.ceil(2 * math.pi * r / (0.8 * reach)))
        turn = (rng.random() * 360 / n) if k else 0.0
        ring_spots = []
        for i in range(n):
            a = math.radians(main.yaw + turn + 360 * i / n)
            pos = (main.position[0] + r * math.cos(a), main.position[1] + r * math.sin(a), main.position[2])
            ring_spots.append(Spot("tower", [uuid4()], pos, math.degrees(a), (tower_cells * CELL, tower_cells * CELL)))
        out += ring_spots
        outer = ring_spots
    if walls and len(outer) >= 3:
        for a, b in zip(outer, outer[1:] + outer[:1]):
            (ax, ay, az), (bx, by, bz) = a.position, b.position
            dx, dy = bx - ax, by - ay
            d = math.hypot(dx, dy)
            shrink = (tower_cells * CELL / 2 + CELL) / d           # stop short of the towers
            e0 = (ax + dx * shrink, ay + dy * shrink, az)
            e1 = (bx - dx * shrink, by - dy * shrink, bz)
            mid = tuple((p + q) / 2 for p, q in zip(e0, e1))
            out.append(Spot("wall_run", [uuid4(), uuid4()], mid, math.degrees(math.atan2(dy, dx)),
                            (math.dist(e0[:2], e1[:2]), CELL), ends=(e0, e1)))
    return out


def generate_compound(main: Spot, tier: str = "large", seed: int = 0, rings: Sequence[str] = ("low", "high"),
                      walls: bool = True, **kw) -> List[Generated]:
    """The main base, then its towers on range rings and the wall runs between them (`compound_spots`), each seeing
    what was built before it, so the turret cap holds compound-wide: what the main base leaves of the cap is shared
    out over the rest."""
    rng = random.Random(f"compound/{tier}/{seed}")
    first = generate_place(main, tier, seed, **kw)
    built: List[Generated] = [first]
    others: List[Piece] = list(first.pieces.values())
    spots = compound_spots(main, rings, walls=walls, rng=rng)
    used = sum(p.category is Category.TURRET for p in others)
    left = max(0, TURRET_CAP - used)
    each = max(3, left // max(1, len(spots)))
    for i, s in enumerate(spots):
        near = sum(p.category is Category.TURRET and math.dist(p.position, s.position) <= TURRET_CAP_RADIUS
                   for p in others)
        n = max(0, min(each, TURRET_CAP - near - 2))
        if n < 2:
            continue
        g = generate_place(s, tier, seed * 100 + i, others=others, turrets=n, **kw)
        built.append(g)
        others += list(g.pieces.values())
    return built
