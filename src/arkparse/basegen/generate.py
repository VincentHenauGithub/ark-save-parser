"""Generating bases for spots, sized and armed by tier and shaped by a genome (see
`genome`): the architect plans a massing (footprint and heights), builds it on a plinth,
dresses it with features, prunes what doesn't connect, then mounts turrets, generators and
a vault. Every link comes from the linker, and the result is checked.

    gen = generate_main(spot, "medium", seed=7, style="chaos", creativity=0.8)
    gen.problems  # [] when valid
    gen.pieces, gen.edges  # world pieces and every link (see emit.emit)
"""
from __future__ import annotations

import math
import random
from collections import defaultdict
from dataclasses import dataclass, field, replace
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple
from uuid import UUID

import numpy as np

from .arch import Built, Massing, build_massing, dress
from .attachments import AttachmentModel, Mount, default_model
from .build import CELL, LEVEL, Layout, Snapper, clip, is_attachment, keep_only, prune
from .categories import Category, category_of
from .corpus import CorpusBase, Edge, EdgeKind, Piece
from .genome import Genome, fringe, genome_for, plan, stacked_crowns, style_of
from .geometry import Frame, Quat, Vec3
from .linker import GENERATOR_RULES, derive_links, needs_power, unpowered
from .modules import MountStyle, mount, mount_style
from .outposts import Outpost, add_outposts, plan_outposts, room_for
from .spots import Spot

# Bumped whenever what a seed generates changes, so scores stay tied to the generator that made the base.
GENERATOR_VERSION = 13

TURRETS = {
    "auto": "StructureTurretBaseBP_C",
    "heavy": "StructureTurretBaseBP_Heavy_C",
    "tek": "StructureTurretTek_C",
}
TURRET_CAP = 100          # turrets within TURRET_CAP_RADIUS of each other, in ASA by default
TURRET_CAP_RADIUS = 10000.0
# With outposts, the share of the turrets outside that stand on them, and the most per tower.
OUTPOST_SHARE = (0.35, 0.55)
OUTPOST_MOST = 10
# Generators are placed this much inside their measured range, so the game links them too.
RANGE_MARGIN = 200.0


@dataclass(frozen=True)
class Tier:
    name: str
    cells: Tuple[int, int]          # main base, most cells across
    levels: int                     # base storeys
    extra: int                      # storeys a genome can add
    material: str                   # Stone, Metal or Tek
    turrets: Tuple[int, int]        # per spot, min and max (Plant X included)
    mix: Dict[str, float]           # turret kind -> share
    budget: int                     # most pieces per spot
    under_mounts: bool = False      # turrets hanging under beams as well
    tower_levels: Tuple[int, int] = (3, 4)
    layers: Tuple[int, int] = (1, 2)        # honeycomb wall layers round the vault, min and max
    inner_material: Optional[str] = None    # the vault room's walls (the innermost layer)
    redundancy: int = 1             # generators each turret is in reach of
    per_generator: int = 40         # at least one generator per this many turrets
    plants: float = 0.0             # Plant Species X per turret
    gate: float = 0.0               # chance the entrance is a gateway
    forcefield: bool = False        # a Tek forcefield over the core
    spikes: bool = False            # spike walls in a compound's yard
    band: Tuple[float, float] = (0.0, 1e9)  # wanted difficulty (see raidsim), min and max
    upright: bool = False           # only pieces turned about z (no wall-face or hanging turrets)
    min_c4: float = 0.0             # the vault takes at least this many charges (rebuilt with more layers if not)
    outposts: Tuple[int, int] = (0, 0)      # turret towers apart from the main base, fewest and most when there are any
    outpost_width: int = 1          # cells across such a tower, at most
    overlap: float = 0.5            # turret cover: a spot already seen n times counts overlap**n (higher: more crossfire, fewer turrets to soak alone)
    skirt_guns: int = 0             # storeys below the deck where turrets may go on wall faces (a cliff face, a wall run's plinth)


# Turret mixes follow defended player bases (survey of the test saves: of bases with 20+
# turrets, 52% heavy, 42% tek, 3% Plant X, 1% auto); smaller tiers keep autos for fairness.
TIERS: Dict[str, Tier] = {
    "starter": Tier("starter", (5, 5), 1, 2, "Stone", (8, 20), {"auto": 0.6, "heavy": 0.4}, 700,
                    tower_levels=(3, 5), layers=(1, 2), inner_material="Metal", per_generator=40,
                    min_c4=1.5, overlap=0.5, band=(8, 30), outposts=(2, 3)),
    "medium": Tier("medium", (7, 7), 2, 3, "Metal", (20, 40), {"heavy": 0.6, "auto": 0.25, "tek": 0.15}, 1300,
                   under_mounts=True, tower_levels=(4, 6), layers=(2, 3), inner_material="Tek", per_generator=35,
                   gate=0.3, min_c4=5, overlap=0.6, band=(30, 85), outposts=(2, 4), outpost_width=2),
    "large": Tier("large", (9, 9), 2, 4, "Metal", (40, 70), {"heavy": 0.55, "tek": 0.4, "auto": 0.05}, 2100,
                  under_mounts=True, tower_levels=(5, 7), layers=(3, 4), inner_material="Tek", redundancy=2,
                  per_generator=30, plants=1 / 30, gate=0.5, spikes=True, min_c4=8, overlap=0.7, band=(68, 205),
                  outposts=(2, 5), outpost_width=2),
    "mixed": Tier("mixed", (9, 9), 2, 4, "Metal", (30, 60), {"auto": 0.3, "heavy": 0.4, "tek": 0.3}, 1800,
                  under_mounts=True, tower_levels=(4, 7), layers=(3, 4), inner_material="Tek", redundancy=2,
                  per_generator=30,
                  plants=1 / 40, gate=0.5, spikes=True, min_c4=6, overlap=0.65, band=(48, 128),
                  outposts=(2, 4), outpost_width=2),
    "fortress": Tier("fortress", (11, 11), 3, 4, "Tek", (60, 90), {"heavy": 0.5, "tek": 0.5}, 3200,
                     under_mounts=True, tower_levels=(6, 8), layers=(4, 5), redundancy=2, per_generator=30,
                     plants=1 / 30, gate=0.7, forcefield=True, spikes=True, min_c4=75, overlap=0.8, band=(280, 560),
                     outposts=(3, 6), outpost_width=3),
    "mega": Tier("mega", (17, 17), 2, 5, "Tek", (85, 100), {"heavy": 0.5, "tek": 0.5}, 5000, under_mounts=True,
                 tower_levels=(6, 9), layers=(4, 6), redundancy=3, per_generator=25, plants=1 / 30, gate=1.0,
                 forcefield=True, spikes=True, min_c4=70, overlap=0.8, band=(370, 980),
                 outposts=(4, 8), outpost_width=3),
}


@dataclass
class Generated:
    spot: Spot
    tier: str
    seed: int
    layout: Layout
    pieces: Dict[UUID, Piece]
    edges: List[Edge]
    keystone: UUID
    style: str = ""
    genome: Optional[Genome] = None
    massing: str = ""
    features: Dict[str, int] = field(default_factory=dict)
    problems: List[str] = field(default_factory=list)
    raid: Dict[str, object] = field(default_factory=dict)   # the raid simulation's report (raidsim)
    outposts: List[UUID] = field(default_factory=list)      # the keystone of each turret tower standing apart

    @property
    def valid(self) -> bool:
        return not self.problems

    def counts(self) -> Dict[str, int]:
        out: Dict[str, int] = defaultdict(int)
        for p in self.pieces.values():
            out[p.category.value] += 1
        return dict(out)

    def as_corpus_base(self, name: str = "generated") -> CorpusBase:
        """As a `CorpusBase`, for rendering and analysis."""
        from pathlib import Path
        return CorpusBase(name, Path(name), self.keystone, self.pieces, self.edges)


# -- turrets, generators, vault ---------------------------------------------------------------


def _turret_kinds(n: int, mix: Dict[str, float], rng: random.Random) -> List[str]:
    kinds = []
    for kind, share in sorted(mix.items()):
        kinds += [kind] * round(n * share)
    while len(kinds) < n:
        kinds.append(max(mix, key=mix.get))
    rng.shuffle(kinds)
    return kinds[:n]


def _spread(points: List[Vec3], n: int, rng: random.Random) -> List[int]:
    """Indices of `n` of `points` far apart from each other (farthest-point sampling)."""
    if not points:
        return []
    chosen = [rng.randrange(len(points))]
    nearest = [math.dist(p, points[chosen[0]]) for p in points]
    while len(chosen) < min(n, len(points)):
        i = max(range(len(points)), key=lambda k: nearest[k])
        if nearest[i] <= 0:
            break
        chosen.append(i)
        nearest = [min(nearest[k], math.dist(points[k], points[i])) for k in range(len(points))]
    return chosen


def place_turrets(layout: Layout, supports: Sequence[int], n: int, tier: Tier, rng: random.Random,
                  model: AttachmentModel) -> List[int]:
    """Up to `n` turrets on `supports` (ring and arm beams, balconies, roofs), spread over
    them, facing away from the middle; under beams too when the tier allows."""
    styles: Dict[Tuple[str, str, Mount], Optional[MountStyle]] = {}

    def style(kind: str, support_cls: str, m: Mount) -> Optional[MountStyle]:
        key = (kind, support_cls, m)
        if key not in styles:
            styles[key] = mount_style(model, TURRETS[kind], support_cls, m)
        return styles[key]

    slots: List[Tuple[int, Mount]] = []
    for s in dict.fromkeys(supports):
        cls = layout.pieces[s].cls
        mounts = [Mount.TOP] + ([Mount.UNDER] if tier.under_mounts and "Flat_Thin" in cls else [])
        for m in mounts:
            if any(style(k, cls, m) for k in tier.mix):
                slots.append((s, m))
    points = [tuple(layout.pieces[s].position[:2]) + (layout.pieces[s].position[2] + (-60 if m is Mount.UNDER else 60),)
              for s, m in slots]
    order = _spread(points, n, rng)
    placed = []
    for kind, i in zip(_turret_kinds(len(order), tier.mix, rng), order):
        s, m = slots[i]
        cls = layout.pieces[s].cls
        st = style(kind, cls, m) or next((style(k, cls, m) for k in TURRETS if style(k, cls, m)), None)
        if st is None:
            continue
        sp = layout.pieces[s].position
        facing = math.degrees(math.atan2(sp[1], sp[0])) if (abs(sp[0]) + abs(sp[1]) > 1) else rng.uniform(-180, 180)
        forward = layout.pieces[s].rotation.rotate((1.0, 0.0, 0.0))
        yaw = facing - math.degrees(math.atan2(forward[1], forward[0]))
        at = (rng.uniform(-60, 60), rng.uniform(-60, 60))
        placed.append(mount(layout, TURRETS[kind], s, st, at=at, yaw=yaw, role="turret"))
    return placed


def stilt_beams(layout: Layout, deck_z: float, open_levels: int, material: str, rng: random.Random,
                available: Optional[Callable[[str], bool]] = None, share: float = 0.35) -> int:
    """Flat beams between the open stilts under the deck, where stacked pillars meet, so
    turrets can hang under them and cover the space under the base (else a hiding place)."""
    from .build import kit
    beam = f"Pillar_Flat_Thin_{'Metal' if material == 'Tek' else material}_C"
    if open_levels <= 0 or (available is not None and not available(beam)):
        return 0
    snapper = Snapper(layout)
    stilts = [p for p in layout.pieces if p.role == "skirt" and p.cls.startswith("Pillar_") and "Flat" not in p.cls]
    added = 0
    for p in stilts:
        level = round((deck_z + kit.PILLAR_UNDER_FOUNDATION_Z - p.position[2]) / 300)
        if not 0 <= level < open_levels or rng.random() > share:
            continue
        dx, dy = rng.choice(((150, 0), (-150, 0), (0, 150), (0, -150)))
        near = (p.position[0] + dx, p.position[1] + dy, p.position[2] - 150)
        if snapper.place(p.key, beam, near, role="stilt beam", max_distance=40) is not None:
            added += 1
    return added


def place_covering_turrets(layout: Layout, n: int, tier: Tier, rng: random.Random, model: AttachmentModel,
                           taken: Set[int], deck_z: float, fixed: Sequence[int] = (),
                           wallguns: float = 0.0, groups: Sequence[Tuple[Set[int], int]] = ()) -> Tuple[List[int], Dict[str, float]]:
    """Up to `n` turrets on the base's free surfaces (deck, ledges, terraces, courtyards, roofs,
    under beams) and, as `wallguns` says, on wall faces (outside and in the honeycomb's air
    gaps), picked for line of sight to where raiders would be (see `coverage`), on top of
    what the `fixed` turrets (interior ones) see already. `groups` (pieces, how many) get their
    share first: the towers standing apart. Returns them and the coverage reached."""
    from . import coverage as cv
    from .defence import side_mount, side_style
    if n <= 0:
        return [], {}
    grid = cv.build_grid(layout)
    styles: Dict[Tuple[str, str, Mount], Optional[MountStyle]] = {}

    def style(kind: str, cls: str, m: Mount) -> Optional[MountStyle]:
        if (kind, cls, m) not in styles:
            styles[(kind, cls, m)] = mount_style(model, TURRETS[kind], cls, m)
        return styles[(kind, cls, m)]

    sides: Dict[Tuple[str, str], object] = {}

    def side(kind: str, cls: str):
        if (kind, cls) not in sides:
            sides[(kind, cls)] = side_style(model, TURRETS[kind], cls)
        return sides[(kind, cls)]

    def usable(s) -> bool:
        cls = layout.pieces[s.support].cls
        if s.mount == "SIDE":
            return any(side(k, cls) for k in tier.mix)
        return any(style(k, cls, Mount[s.mount]) for k in tier.mix)

    busy = set(taken) | {p.support for p in layout.pieces if p.support is not None}
    keep_side = 0.15 + 0.85 * wallguns
    slots = [s for s in cv.candidate_slots(layout, grid, busy, deck_z - 10 - LEVEL * tier.skirt_guns, tier.under_mounts,
                                           side_ok=wallguns > 0)
             if (s.mount != "SIDE" or rng.random() < keep_side) and usable(s)]
    if not slots:
        return [], {}
    def thinned(some: List, most: int) -> List:
        return some if len(some) <= most else [some[i] for i in cv._farthest(np.array([s.eye for s in some]), most, rng)]
    grouped = [thinned([s for s in slots if s.support in keys], 60) for keys, _ in groups]
    apart = set().union(*(keys for keys, _ in groups)) if groups else set()
    slots = thinned([s for s in slots if s.support not in apart], 450)
    n_main = len(slots)
    slots += [s for some in grouped for s in some]
    targets = cv.raid_targets(layout, grid, deck_z, rng)
    seen = cv.visibility(grid, np.array([s.eye for s in slots]), targets.points)
    fixed_eyes = np.array([tuple(layout.pieces[k].position[:2]) + (layout.pieces[k].position[2] + 60,) for k in fixed]) \
        if fixed else np.zeros((0, 3))
    fixed_seen = cv.visibility(grid, fixed_eyes, targets.points)
    order: List[int] = []
    start = n_main
    for some, (_, want) in zip(grouped, groups):
        picked = cv.choose(some, seen[start:start + len(some)], targets.weights, min(want, n - len(order)), rng,
                           fixed_seen=np.vstack([fixed_seen, seen[order]]), decay=tier.overlap)
        order += [start + i for i in picked]
        start += len(some)
    order += cv.choose(slots[:n_main], seen[:n_main], targets.weights, n - len(order), rng,
                       fixed_seen=np.vstack([fixed_seen, seen[order]]), decay=tier.overlap)
    placed = []
    for kind, i in zip(_turret_kinds(len(order), tier.mix, rng), order):
        slot = slots[i]
        support = layout.pieces[slot.support]
        if slot.mount == "SIDE":
            k = kind if side(kind, support.cls) else next((k for k in TURRETS if side(k, support.cls)), None)
            if k is None:
                continue
            placed.append(side_mount(layout, TURRETS[k], slot.support, side(k, support.cls), slot.sign,
                                     along=rng.uniform(-60, 60), role="turret"))
            continue
        m = Mount[slot.mount]
        st = style(kind, support.cls, m) or next((style(k, support.cls, m) for k in TURRETS if style(k, support.cls, m)), None)
        if st is None:
            continue
        sp = support.position
        facing = math.degrees(math.atan2(sp[1], sp[0])) if (abs(sp[0]) + abs(sp[1]) > 1) else rng.uniform(-180, 180)
        forward = support.rotation.rotate((1.0, 0.0, 0.0))
        yaw = facing - math.degrees(math.atan2(forward[1], forward[0]))
        placed.append(mount(layout, TURRETS[kind], slot.support, st, at=(rng.uniform(-40, 40), rng.uniform(-40, 40)),
                            yaw=yaw, role="turret"))
    chosen = np.vstack([fixed_seen, seen[order]]) if len(order) else fixed_seen
    return placed, cv.coverage(chosen, targets.kinds)


def place_interior_turrets(layout: Layout, floors: Sequence[int], ceilings: Sequence[int], n: int, tier: Tier,
                           rng: random.Random, model: AttachmentModel) -> List[int]:
    """Up to `n` turrets inside: standing on interior floor cells and hanging under the
    ceilings above them, spread through the rooms, facing inwards."""
    slots: List[Tuple[int, Mount, MountStyle]] = []
    for keys, m in ((floors, Mount.TOP), (ceilings, Mount.UNDER)):
        for k in keys:
            cls = layout.pieces[k].cls
            styles = {kind: mount_style(model, TURRETS[kind], cls, m) for kind in tier.mix}
            if any(styles.values()):
                slots.append((k, m, styles))
    if not slots or n <= 0:
        return []
    points = [layout.pieces[k].position for k, _, _ in slots]
    order = _spread(points, n, rng)
    placed = []
    for kind, i in zip(_turret_kinds(len(order), tier.mix, rng), order):
        k, m, styles = slots[i]
        st = styles.get(kind) or next((v for v in styles.values() if v), None)
        sp = layout.pieces[k].position
        facing = math.degrees(math.atan2(-sp[1], -sp[0])) + rng.uniform(-60, 60)
        forward = layout.pieces[k].rotation.rotate((1.0, 0.0, 0.0))
        yaw = facing - math.degrees(math.atan2(forward[1], forward[0]))
        placed.append(mount(layout, TURRETS[kind], k, st, at=(rng.uniform(-40, 40), rng.uniform(-40, 40)), yaw=yaw,
                            role="interior turret"))
    return placed


def place_generators(layout: Layout, turrets: Sequence[int], floors: Sequence[int], model: AttachmentModel,
                     prefer_tek: bool) -> List[int]:
    """Generators on `floors` (deck foundations) until every turret is in range of one that
    powers it: an electric generator for autos and heavies within ~3,000 uu, a tek generator
    (needed for tek turrets) within ~10,000. Turrets the floors can't reach (high up a tall
    tower) get generators on free ceilings or foundations nearer them."""
    if not floors or not turrets:
        return []
    need_tek = prefer_tek or any(layout.pieces[t].cls == TURRETS["tek"] for t in turrets)
    cls = "StorageBox_TekGenerator_C" if need_tek else "ElectricGenerator_C"
    reach = GENERATOR_RULES[cls].range - RANGE_MARGIN
    placed = []
    uncovered = list(turrets)

    def cover(candidates: List[int]) -> None:
        nonlocal uncovered
        candidates = list(candidates)
        while uncovered and candidates:
            best = max(candidates, key=lambda f: sum(
                math.dist(layout.pieces[f].position, layout.pieces[t].position) <= reach for t in uncovered))
            covered = [t for t in uncovered if math.dist(layout.pieces[best].position, layout.pieces[t].position) <= reach]
            if not covered:
                return
            candidates.remove(best)
            style = mount_style(model, cls, layout.pieces[best].cls, Mount.TOP)
            if style is None:
                continue
            placed.append(mount(layout, cls, best, style, role="generator"))
            uncovered = [t for t in uncovered if t not in covered]

    cover(sorted(floors, key=lambda f: math.hypot(*layout.pieces[f].position[:2])))
    if uncovered:
        used = {p.support for p in layout.pieces if p.support is not None} | set(floors)
        decks = [p.key for p in layout.pieces if p.key not in used
                 and category_of(p.cls) in (Category.FOUNDATION, Category.CEILING)]
        cover(sorted(decks, key=lambda k: layout.pieces[k].position[2]))
    return placed


def place_vault(layout: Layout, floors: Sequence[int], model: AttachmentModel) -> Optional[int]:
    """The vault on the floor cell nearest the middle."""
    if not floors:
        return None
    centre = sorted(floors, key=lambda f: math.hypot(*layout.pieces[f].position[:2]))[0]
    style = mount_style(model, "StorageBox_Huge_C", layout.pieces[centre].cls, Mount.TOP)
    return mount(layout, "StorageBox_Huge_C", centre, style, role="vault") if style else None


# -- checks -----------------------------------------------------------------------------------


def check(gen: "Generated", others: Sequence[Piece] = ()) -> List[str]:
    """What's wrong with a generated base (empty when nothing): structure not all snapped
    together (each outpost with itself), turrets without support or power, two pieces in one place, pieces outside the
    spot, more turrets in range than the cap (counting `others` already around)."""
    problems = []
    pieces, edges = gen.pieces, gen.edges
    structural = {u for u, p in pieces.items() if not is_attachment(p.class_name)}
    if not any("StorageBox_Huge" in p.class_name for p in pieces.values()):
        problems.append("no vault")
    vault_c4 = gen.raid.get("vault c4") if gen.raid else None
    if vault_c4 is not None and vault_c4 < 0.5:
        problems.append("the vault can be reached without breaking anything")
    neighbours: Dict[UUID, set] = defaultdict(set)
    for e in edges:
        if e.kind in (EdgeKind.LINKED, EdgeKind.SUPPORT):
            neighbours[e.source].add(e.target)
            neighbours[e.target].add(e.source)
    seen, stack = {gen.keystone, *gen.outposts}, [gen.keystone, *gen.outposts]
    while stack:
        u = stack.pop()
        for v in neighbours[u] - seen:
            seen.add(v)
            stack.append(v)
    loose = structural - seen
    if loose:
        problems.append(f"{len(loose)} structure piece(s) not snapped to the rest, e.g. "
                        + ", ".join(sorted({pieces[u].class_name for u in loose})[:4]))
    supported = {e.source for e in edges if e.kind is EdgeKind.SUPPORT}
    turrets = [u for u, p in pieces.items() if p.category is Category.TURRET]
    if any(u not in supported for u in turrets):
        problems.append(f"{sum(u not in supported for u in turrets)} turret(s) without a support")
    dark = unpowered(pieces, edges)
    if dark:
        problems.append(f"{len(dark)} turret(s) without power")
    spots: Dict[Tuple, int] = defaultdict(int)
    for p in pieces.values():
        spots[(p.class_name,) + tuple(round(c / 10) for c in p.position)] += 1
    doubles = sum(n - 1 for n in spots.values() if n > 1)
    if doubles:
        problems.append(f"{doubles} piece(s) placed twice")
    frame = Frame(gen.spot.position, gen.spot.yaw)
    hx, hy = gen.spot.footprint[0] / 2 + CELL, gen.spot.footprint[1] / 2 + CELL
    outside = [u for u, p in pieces.items()
               if abs(frame.to_local(p.position)[0]) > hx or abs(frame.to_local(p.position)[1]) > hy]
    if outside:
        problems.append(f"{len(outside)} piece(s) outside the spot's footprint")
    all_turrets = [pieces[u].position for u in turrets] + [p.position for p in others if p.category is Category.TURRET]
    if all_turrets and turrets:
        worst = max(sum(math.dist(pieces[u].position, q) <= TURRET_CAP_RADIUS for q in all_turrets) for u in turrets)
        if worst > TURRET_CAP:
            problems.append(f"{worst} turrets within {TURRET_CAP_RADIUS:.0f} uu (cap {TURRET_CAP})")
    return problems


def _finish(spot: Spot, tier: str, seed: int, layout: Layout, others: Sequence[Piece], outposts: Sequence[Outpost] = (),
            **extra) -> Generated:
    pieces, ids, supports = layout.to_world()
    # Snap and power links come from the geometry; the supports of what was mounted are known.
    mounted = {e.source for e in supports}
    derived = [e for e in derive_links(pieces) if not (e.kind is EdgeKind.SUPPORT and e.source in mounted)]
    gen = Generated(spot, tier, seed, layout, pieces, derived + supports, ids[layout.keystone],
                    outposts=[ids[o.keystone] for o in outposts], **extra)
    gen.problems = check(gen, others)
    return gen


# -- generators -------------------------------------------------------------------------------


GroundFn = Callable[[float, float], Optional[float]]


def _local_ground(spot: Spot, ground: Optional[GroundFn]) -> Optional[GroundFn]:
    """`ground` (world x, y -> world z, None where unknown) in the spot's own frame."""
    if ground is None:
        return None
    frame = Frame(spot.position, spot.yaw)

    def local(x: float, y: float) -> Optional[float]:
        w = frame.to_world((x, y, 0.0))
        g = ground(w[0], w[1])
        return None if g is None else g - spot.position[2]
    return local


@dataclass
class _Build:
    layout: Layout
    massing: Massing
    features: Dict[str, object]
    raid: Dict[str, object]
    difficulty: float
    outposts: List[Outpost] = field(default_factory=list)


def _build(spot: Spot, t: Tier, nx: int, ny: int, levels: int, extra: int, genome: Genome, rng: random.Random,
           model: AttachmentModel, n_turrets: int, available: Optional[Callable[[str], bool]] = None,
           ground: Optional[GroundFn] = None, forcefield: Optional[bool] = None, layers_bonus: int = 0,
           massing: Optional[Callable[..., Massing]] = None) -> _Build:
    """Plan the massing; build it with its honeycomb, breach route and gateway; dress it;
    prune; then the vault, killbox and covering turrets, Plant X, generators in pockets,
    the forcefield and spikes; then simulate a raid on it."""
    from . import defence as df
    from .raidsim import simulate
    has = (lambda cls: True) if available is None else available
    layout = Layout(Frame(spot.position, spot.yaw))
    # Turret towers standing apart need room in the spot: the main base shrinks a little for them,
    # and where it would shrink too much there are none (or narrower ones).
    apart = plan_outposts(genome, t.outposts, t.outpost_width, rng)
    if apart:
        while (room := [room_for(side / CELL, n, apart.width) for side, n in zip(spot.footprint, (nx, ny))]) and None in room \
                and apart.width > 1:
            apart.width -= 1
        if None in room:
            apart = None
        else:
            nx, ny = room
    m = (massing or plan)(nx, ny, levels, extra, genome, rng)
    style = style_of(genome)
    # The deck lies on the ground: nobody gets under it there. Only stilted genomes stand up, on open
    # storeys over a closed one (a blended genome's middling stilts don't lift the whole base).
    dead = 1 + round(genome.stilts ** 2 * 3) if genome.stilts > 0.5 else 0
    open_below = max(0, dead - 1)
    lo, hi = t.layers
    layers = max(1, lo + round(genome.layers * (hi - lo)) + layers_bonus)
    if style.solid:
        df.raise_core(m, layers, levels + extra)
    gate = rng.random() < t.gate and has(f"GateFrame_{t.material}_C") and has(f"Gate_{t.material}_C")
    built = build_massing(layout, m, t.material, style, rng, dead_levels=dead, open_below=open_below, gate=gate,
                          ground=ground)
    layout.level, layout.ground = min(0.0, built.deck_z), ground
    inner = t.inner_material if t.inner_material and has(f"Wall_{t.inner_material}_C") else None
    hc = df.honeycomb(layout, m, built, layers, t.material, rng, route=rng.random() < genome.route,
                      inner_material=inner, dead_levels=dead,   # rings under the deck too, stilts or not
                      solid=style.solid)
    features: Dict[str, object] = {"layers": hc.layers}
    if hc.doors:
        features["breach route doors"] = hc.doors
    if built.gateway is not None:
        features["gateway"] = 1
    features.update(dress(layout, m, built, style, t.material, 0.5, rng, crown_levels=1 + (genome.height > 0.7)))
    if rng.random() < genome.fringe * 1.5:
        features["fringe"] = fringe(layout, Snapper(layout), m, built, t.material, rng, share=0.3 + 0.7 * genome.fringe)
    if features.get("crown"):
        features["stacked rings"] = stacked_crowns(layout, built, t.material, round(genome.crowns * 2 * rng.random()))
    # Keep within the spot (features can reach past it), then keep only what connects.
    half_x, half_y = spot.footprint[0] / 2 + CELL - 1, spot.footprint[1] / 2 + CELL - 1
    deck = built.deck
    keys = {"mounts": built.mounts, "floors": built.floors, "interior": built.interior, "overhead": built.overhead,
            "yard": built.yard, "vault": [deck[hc.vault]] if hc.vault in deck else [],
            "pockets": [deck[c] for c in hc.pockets if c in deck],
            "route": [deck[c] for c in hc.route if c in deck and m.heights[c] > 0],
            "core": [deck[c] for c in hc.core if c in deck]}
    buildable = lambda: keep_only(layout, {p.key for p in layout.pieces if has(p.cls) or p.key == layout.keystone})
    for step in (lambda: clip(layout, half_x, half_y), buildable, lambda: prune(layout)):
        mapping = step()
        keys = {name: [mapping[k] for k in ks if k in mapping] for name, ks in keys.items()}
    mounts = keys["mounts"] or [p.key for p in layout.pieces if p.role in ("roof", "balcony", "ledge")]
    floors = keys["floors"] or [layout.keystone]
    outposts = add_outposts(layout, m.cells, apart, t.tower_levels, t.material, min(spot.footprint) / 2, genome, rng, has,
                            ground) if apart else []
    if outposts:
        features["outposts"] = len(outposts)
    vault = None
    if keys["vault"]:
        st = mount_style(model, "StorageBox_Huge_C", layout.pieces[keys["vault"][0]].cls, Mount.TOP)
        vault = mount(layout, "StorageBox_Huge_C", keys["vault"][0], st, role="vault") if st else None
    if vault is None:
        vault = place_vault(layout, floors, model)
    taken = {layout.pieces[vault].support} if vault is not None else set()
    if open_below:
        features["stilt beams"] = stilt_beams(layout, built.deck_z, open_below, t.material, rng, available)
    # The forcefield's floor is kept before inside turrets and generators take the core.
    want_shield = (t.forcefield if forcefield is None else forcefield) and has(df.SHIELD)
    shield_floor = next((k for k in keys["core"] + keys["pockets"] if k not in taken), None) if want_shield else None
    if shield_floor is not None:
        taken.add(shield_floor)
    # So are floors for the generators: on small bases turrets can take every deck otherwise.
    n_power = max(1, math.ceil(n_turrets / max(1, t.per_generator)))
    power_floors = [k for k in dict.fromkeys(keys["pockets"] + keys["core"] + keys["interior"] + floors)
                    if k not in taken][:n_power]
    taken |= set(power_floors)
    taken |= {k for o in outposts for k in o.floors}   # a tower's ground room is for its generator
    n_plants = round(n_turrets * t.plants) if has(df.PLANT) else 0
    n_guns = n_turrets - n_plants
    # Killbox: inside turrets along the breach route and in the core, then the other rooms.
    killbox = [k for k in keys["route"] + keys["core"] + keys["pockets"] if k not in taken]
    inside = list(dict.fromkeys(killbox + [k for k in keys["interior"] if k not in taken]))
    overhead = [] if t.upright else keys["overhead"]
    room = len(inside) + len(overhead)
    share = genome.interior * 0.45 + (0.1 if hc.route else 0.0)
    n_inside = min(round(n_guns * share), room, len(inside) * 2) if room >= 2 else 0
    turrets = place_interior_turrets(layout, inside, overhead, n_inside, t, rng, model)
    taken |= {layout.pieces[k].support for k in turrets}
    if n_inside:
        features["inside turrets"] = len(turrets)
    n_outside = n_guns - len(turrets)
    groups = []
    if outposts:
        each = round(n_outside * rng.uniform(*OUTPOST_SHARE) / len(outposts))
        groups = [(o.keys, max(3 if n_outside >= 15 else 2, min(OUTPOST_MOST, each))) for o in outposts]
    outside, cover = place_covering_turrets(layout, n_outside, t, rng, model, taken, built.deck_z,
                                            fixed=turrets, wallguns=genome.wallguns, groups=groups)
    if outposts:
        apart_keys = set().union(*(o.keys for o in outposts))
        features["outpost turrets"] = sum(layout.pieces[k].support in apart_keys for k in outside)
    if not outside:
        outside = place_turrets(layout, mounts, n_guns - len(turrets), t, rng, model)
    features["wall turrets"] = sum(1 for k in outside if category_of(layout.pieces[layout.pieces[k].support].cls)
                                   is Category.WALL)
    turrets += outside
    if cover:
        features["coverage %"] = round(100 * cover.get("all seen", 0.0))
        features["covered twice %"] = round(100 * cover.get("all seen twice", 0.0))
        features["approach seen %"] = round(100 * cover.get("approach seen", 0.0))
    plants: List[int] = []
    if n_plants:
        open_tops = keys["yard"] + [k for k in mounts if category_of(layout.pieces[k].cls) is Category.CEILING]
        plants = df.plant_turrets(layout, open_tops, n_plants, rng)
        if plants:
            features["plant x"] = len(plants)
    shield = df.forcefield(layout, [shield_floor]) if shield_floor is not None else None
    if shield is not None:
        features["forcefield"] = 1
    used = {p.support for p in layout.pieces if p.support is not None and is_attachment(p.cls)}
    pockets = [k for k in dict.fromkeys(power_floors + keys["pockets"] + keys["core"]) if k not in used]
    free = [k for k in floors if k not in used] or floors
    free += [k for o in outposts for k in o.floors[:1]]
    generators = df.place_power(layout, turrets, pockets, free, model, prefer_tek=t.material == "Tek",
                                redundancy=t.redundancy, per_generator=t.per_generator, rng=rng)
    # With spare generators around, every tower also has its own: it fights on when the base goes dark.
    own: List[int] = []
    if t.redundancy > 1:
        powered = {layout.pieces[k].support for k in generators}
        for o in outposts:
            if not powered & o.keys:
                guns = [k for k in turrets if layout.pieces[k].support in o.keys]
                own += df.place_power(layout, guns, o.floors, [], model, prefer_tek=t.material == "Tek", rng=rng)
    features["generators"] = len(generators) + len(own)
    if t.spikes and keys["yard"] and has(df.SPIKES):
        n_spikes = _yard_spikes(layout, keys["yard"], rng)
        if n_spikes:
            features["spike walls"] = n_spikes
    report = simulate(layout, built.deck_z, vault, turrets + plants, generators, shield)
    raid = report.as_dict()
    raid["generators"] = len(generators) + len(own)   # (the power's C4 is for the base's own)
    layout.ground = None    # only for the cover: a finished layout can be pickled
    return _Build(layout, m, features, raid, report.difficulty, outposts)


def _yard_spikes(layout: Layout, yard: Sequence[int], rng: random.Random, share: float = 0.5) -> int:
    """Spike walls on free yard foundations, facing out from the middle."""
    from .defence import SPIKES, SPIKES_ON_FOUNDATION
    taken = {p.support for p in layout.pieces if p.support is not None}
    n = 0
    for key in yard:
        if key in taken or rng.random() > share:
            continue
        p = layout.pieces[key]
        yaw = round(math.degrees(math.atan2(p.position[1], p.position[0])) / 90) * 90
        layout.add(SPIKES, (p.position[0], p.position[1], p.position[2] + SPIKES_ON_FOUNDATION), yaw=yaw,
                   role="spikes", support=key)
        n += 1
    return n


def _generate(kind: str, spot: Spot, t: Tier, rng: random.Random, model: AttachmentModel, g: Genome,
              size: Tuple[int, int, int, int], n: int, available, ground, forcefield,
              massing: Optional[Callable[..., Massing]] = None) -> Tuple[_Build, Genome]:
    """Build, and build again (up to three more times) while too big for the tier's budget,
    the vault takes fewer charges than the tier's least, or the base is outside its
    difficulty band: smaller when too big, more or fewer layers when too easy or too hard.
    (Turrets alone can make a base hard to soak, but the vault still has to be walled in.)"""
    nx, ny, levels, extra = size
    bonus = 0
    best: Optional[Tuple[float, _Build, Genome]] = None
    lo, hi = t.band
    for attempt in range(4):
        b = _build(spot, t, nx, ny, levels, extra, g, rng, model, n, available, ground, forcefield, bonus, massing)
        over = len(b.layout.pieces) > t.budget
        miss = 0.0 if lo <= b.difficulty <= hi else (lo - b.difficulty if b.difficulty < lo else b.difficulty - hi) / hi
        c4 = b.raid.get("vault c4") or 0.0
        thin = max(0.0, t.min_c4 - c4) / t.min_c4 if t.min_c4 else 0.0
        score = miss + thin + (1.0 if over else 0.0)
        if best is None or score < best[0]:
            best = (score, b, g)
        if score == 0.0:
            break
        if over:
            g = g.with_(size=g.size * 0.75, height=g.height * 0.8)
        elif thin or b.difficulty < lo:
            bonus += 1
            g = g.with_(route=g.route * 0.5)
        else:
            bonus -= 1
    _, b, g = best
    return b, g


def _upright(t: Tier) -> Tier:
    return replace(t, under_mounts=False, upright=True)


def generate_main(spot: Spot, tier: str = "starter", seed: int = 0, model: Optional[AttachmentModel] = None,
                  others: Sequence[Piece] = (), turrets: Optional[int] = None, style: Optional[str] = None,
                  creativity: float = 0.5, genome: Optional[Genome] = None,
                  available: Optional[Callable[[str], bool]] = None, ground: Optional[GroundFn] = None,
                  forcefield: Optional[bool] = None, upright: bool = False) -> Generated:
    """A main base on `spot`, shaped by `genome` (or one made from `style` and `creativity`).
    With `available`, only pieces it says yes to are used (those there are templates for).
    With `ground` (world x, y -> ground z), the plinth follows the terrain. `forcefield`
    overrides the tier's choice of a Tek forcefield. `upright`: no turrets on wall faces or
    hanging under ceilings (for builders that can only turn a piece about z, like the bridge)."""
    t = _upright(TIERS[tier]) if upright else TIERS[tier]
    rng = random.Random(f"main/{tier}/{style}/{seed}")
    model = model or default_model()
    name, g = ("custom", genome) if genome is not None else genome_for(rng, style, creativity)
    if spot.spot_type == "huge" and genome is None:
        g = g.with_(yard=max(g.yard, 0.7))   # huge spots: mostly compounds
    fit = max(1, int(min(spot.footprint) // CELL) - 2)
    n = turrets if turrets is not None else rng.randint(*t.turrets)
    size = (min(t.cells[0], fit), min(t.cells[1], fit), t.levels, t.extra)
    if upright:
        g = g.with_(wallguns=0.0)
    b, g = _generate("main", spot, t, rng, model, g, size, n, available, _local_ground(spot, ground), forcefield)
    return _finish(spot, tier, seed, b.layout, others, style=name, genome=g,
                   massing=f"{b.massing.shape}/{b.massing.scheme}", features=b.features, raid=b.raid,
                   outposts=b.outposts)


def generate_tower(spot: Spot, tier: str = "starter", seed: int = 0, model: Optional[AttachmentModel] = None,
                   others: Sequence[Piece] = (), turrets: Optional[int] = None, style: Optional[str] = None,
                   creativity: float = 0.5, genome: Optional[Genome] = None,
                   available: Optional[Callable[[str], bool]] = None, ground: Optional[GroundFn] = None,
                   forcefield: Optional[bool] = None, upright: bool = False) -> Generated:
    """A tower on `spot`: a narrow, tall massing (skeleton or solid, as the genome says),
    with a vault room but no honeycomb beyond what its width allows. `upright` as for
    `generate_main`."""
    t = _upright(TIERS[tier]) if upright else TIERS[tier]
    rng = random.Random(f"tower/{tier}/{style}/{seed}")
    model = model or default_model()
    name, g = ("custom", genome) if genome is not None else genome_for(rng, style or rng.choice(
        ["skeleton", "keep", "industrial", "chaos", "stilts", "rotunda"]), creativity)
    g = g.with_(stilts=min(g.stilts, 0.4), overhang=g.overhang * 0.5, yard=0.0, bastions=0.0,
                wallguns=0.0 if upright else g.wallguns)
    cells = max(1, min(3, int(min(spot.footprint) // CELL)))
    n = turrets if turrets is not None else max(4, rng.randint(*t.turrets) // 3)
    lo, hi = t.tower_levels
    tower = replace(t, gate=0.0, spikes=False, forcefield=False, band=(0.0, 1e9), min_c4=0.0, per_generator=max(t.per_generator, 60),
                    plants=0.0, outposts=(0, 0))
    b, g = _generate("tower", spot, tower, rng, model, g, (cells, cells, lo, hi - lo + 1), n, available,
                     _local_ground(spot, ground), False if forcefield is None else forcefield)
    return _finish(spot, tier, seed, b.layout, others, style=name, genome=g,
                   massing=f"{b.massing.shape}/{b.massing.scheme}", features=b.features, raid=b.raid,
                   outposts=b.outposts)
