"""Work out a base's links from where its pieces are: which pieces snap together,
what each piece rests on, and which generators power which turrets.

Generated bases only place pieces; every link the game needs comes from here, so
it can be checked against real bases (`score_links`).
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, Iterator, List, Optional, Sequence, Set, Tuple
from uuid import UUID

from .attachments import AttachmentModel, Mount, mount_of
from .categories import Category
from .corpus import Edge, EdgeKind, Piece
from .sockets import ATTACHMENT_CATEGORIES, Relation, SocketTable, shape_key


class _Grid:
    """Pieces bucketed by position, for neighbour queries."""

    def __init__(self, pieces: Iterable[Piece], cell: float):
        self.cell = cell
        self.buckets: Dict[Tuple[int, int, int], List[Piece]] = defaultdict(list)
        for p in pieces:
            self.buckets[self._key(p.position)].append(p)

    def _key(self, pos) -> Tuple[int, int, int]:
        return (math.floor(pos[0] / self.cell), math.floor(pos[1] / self.cell), math.floor(pos[2] / self.cell))

    def near(self, pos, radius: float) -> Iterator[Piece]:
        r = math.ceil(radius / self.cell)
        cx, cy, cz = self._key(pos)
        for dx in range(-r, r + 1):
            for dy in range(-r, r + 1):
                for dz in range(-r, r + 1):
                    for p in self.buckets.get((cx + dx, cy + dy, cz + dz), ()):
                        if math.dist(p.position, pos) <= radius:
                            yield p


def link_pairs(pieces: Dict[UUID, Piece], table: SocketTable, radius: float = 800.0) -> List[Edge]:
    """LINKED edges: every pair of pieces within `radius` whose relation is a snap socket."""
    candidates = [p for p in pieces.values() if p.category not in (Category.TURRET,)]
    grid = _Grid(candidates, radius)
    edges = []
    for a in candidates:
        for b in grid.near(a.position, radius):
            if str(b.uuid) <= str(a.uuid):
                continue
            rel = Relation.between(a.position, a.rotation, b.position, b.rotation)
            if table.match(EdgeKind.LINKED, a.class_name, b.class_name, rel) is not None:
                s, t = sorted((a.uuid, b.uuid), key=str)
                edges.append(Edge(EdgeKind.LINKED, s, t))
    return edges


def support_pairs(pieces: Dict[UUID, Piece], table: SocketTable, radius: float = 800.0) -> List[Edge]:
    """SUPPORT edges of snapped pieces (a pillar on a ceiling, say): pairs at a support socket.
    A piece rests on at most one piece: the nearest one at a support socket, and one below it before one
    above. In real saves some pillars were put under a ceiling and are recorded as held by it; a base
    built like that loses the pillar with whatever stands on it (seen in game, 2026-12-24)."""
    structural = [p for p in pieces.values() if p.category not in ATTACHMENT_CATEGORIES]
    grid = _Grid(structural, radius)
    edges = []
    for a in structural:
        best, best_d = None, None
        for b in grid.near(a.position, radius):
            if b.uuid == a.uuid:
                continue
            # Support sockets are kept from the placed piece's side: where its floor is.
            rel = Relation.between(a.position, a.rotation, b.position, b.rotation)
            s = table.match(EdgeKind.SUPPORT, a.class_name, b.class_name, rel)
            if s is not None:
                # In a stack (pillar, ceiling, pillar) the piece right under it is the floor.
                d = (b.position[2] > a.position[2] + 1, math.dist(a.position, b.position))
                if best_d is None or d < best_d:
                    best, best_d = b, d
        if best is not None:
            edges.append(Edge(EdgeKind.SUPPORT, a.uuid, best.uuid))
    return edges


@dataclass
class LinkScore:
    kind: EdgeKind
    true_positive: int = 0
    false_positive: int = 0
    false_negative: int = 0
    misses: Dict[Tuple[str, str], int] = field(default_factory=lambda: defaultdict(int))
    extras: Dict[Tuple[str, str], int] = field(default_factory=lambda: defaultdict(int))

    @property
    def precision(self) -> float:
        n = self.true_positive + self.false_positive
        return self.true_positive / n if n else 1.0

    @property
    def recall(self) -> float:
        n = self.true_positive + self.false_negative
        return self.true_positive / n if n else 1.0

    def add(self, other: "LinkScore") -> None:
        self.true_positive += other.true_positive
        self.false_positive += other.false_positive
        self.false_negative += other.false_negative
        for k, v in other.misses.items():
            self.misses[k] += v
        for k, v in other.extras.items():
            self.extras[k] += v

    def __str__(self) -> str:
        return (f"{self.kind.value}: recall {self.recall:.2%} precision {self.precision:.2%} "
                f"({self.true_positive} right, {self.false_negative} missed, {self.false_positive} extra)")


def _key(e: Edge) -> Tuple:
    if e.kind is EdgeKind.LINKED:
        return (e.kind, *sorted((e.source, e.target), key=str), None)
    return (e.kind, e.source, e.target, e.channel if e.kind in (EdgeKind.POWER, EdgeKind.WIRELESS) else None)


def score_links(pieces: Dict[UUID, Piece], derived: Sequence[Edge], actual: Sequence[Edge], kind: EdgeKind,
                only: Optional[Set[UUID]] = None) -> LinkScore:
    """Compare derived edges of `kind` with the actual ones. With `only`, edges whose
    source is outside it are ignored (for scoring part of a base)."""
    def pick(edges):
        return {_key(e) for e in edges if e.kind is kind and (only is None or e.source in only)}
    d, a = pick(derived), pick(actual)
    score = LinkScore(kind, len(d & a), len(d - a), len(a - d))
    def shape(u):
        return shape_key(pieces[u].class_name) if u in pieces else "?"
    for k in a - d:
        score.misses[(shape(k[1]), shape(k[2]))] += 1
    for k in d - a:
        score.extras[(shape(k[1]), shape(k[2]))] += 1
    return score


@dataclass(frozen=True)
class GeneratorRule:
    """Which consumers a generator powers: everything of a powered kind within `range`
    (pivot to pivot, in uu), on these channels."""
    range: float
    channels: Tuple[str, ...]
    powers_tek: bool                  # tek turrets only take tek power
    tek_channels: Tuple[str, ...] = ()


# Measured on 2,364 player bases and the raid exports: in range, a turret is linked to
# every such generator (none missed but ~0.5% around tek generators); out of range, to none.
GENERATOR_RULES: Dict[str, GeneratorRule] = {
    "ElectricGenerator_C": GeneratorRule(3000.0, ("Power",), powers_tek=False),
    "StructureBP_ElectricGenerator_Outpost_C": GeneratorRule(3000.0, ("Power",), powers_tek=False),
    "Generator_CS_C": GeneratorRule(3000.0, ("Power",), powers_tek=False),  # few samples (all < 650 uu)
    "StorageBox_TekGenerator_C": GeneratorRule(10200.0, ("Power", "TekPower"), powers_tek=True,
                                               tek_channels=("TekPower",)),
}


def _is_tek_consumer(p: Piece) -> bool:
    return "Tek" in p.class_name


def needs_power(p: Piece) -> bool:
    """Auto, heavy and tek turrets (and their mod variants); plant, ballista, minigun
    and other manned or unpowered turrets don't."""
    return p.category is Category.TURRET and ("StructureTurretBaseBP" in p.class_name
                                              or "StructureTurretTek" in p.class_name)


def power_pairs(pieces: Dict[UUID, Piece], rules: Dict[str, GeneratorRule] = GENERATOR_RULES,
                consumer: Callable[[Piece], bool] = needs_power) -> List[Edge]:
    """POWER edges (consumer -> generator, one per channel): each consumer to every
    generator that reaches it."""
    generators = [(p, rules[p.class_name]) for p in pieces.values() if p.class_name in rules]
    edges = []
    for c in pieces.values():
        if not consumer(c):
            continue
        tek = _is_tek_consumer(c)
        for g, rule in generators:
            if tek and not rule.powers_tek:
                continue
            if math.dist(c.position, g.position) > rule.range:
                continue
            for channel in (rule.tek_channels if tek and rule.tek_channels else rule.channels):
                edges.append(Edge(EdgeKind.POWER, c.uuid, g.uuid, channel))
    return edges


def unpowered(pieces: Dict[UUID, Piece], edges: Iterable[Edge], consumer: Callable[[Piece], bool] = needs_power
              ) -> List[UUID]:
    """Consumers without a power edge."""
    powered = {e.source for e in edges if e.kind is EdgeKind.POWER}
    return [u for u, p in pieces.items() if consumer(p) and u not in powered]


@dataclass(frozen=True)
class ContactBox:
    """Where attachments sit on a support (in its frame): offset ranges per axis, and the
    usual height (the support's surface for that mount)."""
    low: Tuple[float, float, float]
    high: Tuple[float, float, float]
    height: float

    def contains(self, offset, margin: float) -> bool:
        return all(lo - margin <= o <= hi + margin for lo, hi, o in zip(self.low, self.high, offset))


def contact_boxes(model: AttachmentModel, trim: float = 0.02, min_samples: int = 3
                  ) -> Dict[Tuple[str, Mount], ContactBox]:
    """A contact box per (support shape, mount), from every attachment sample on it,
    ignoring the outer `trim` share of each axis."""
    by: Dict[Tuple[str, Mount], List] = defaultdict(list)
    for (_, support, mount), samples in model.samples.items():
        by[(support, mount)].extend(x.relation.offset for x in samples)
    boxes = {}
    for key, offsets in by.items():
        if len(offsets) < min_samples:
            continue
        axes = [sorted(o[i] for o in offsets) for i in range(3)]
        cut = int(len(offsets) * trim)
        low = tuple(a[cut] for a in axes)
        high = tuple(a[len(a) - 1 - cut] for a in axes)
        boxes[key] = ContactBox(low, high, axes[2][len(offsets) // 2])
    return boxes


def attachment_supports(pieces: Dict[UUID, Piece], model: AttachmentModel, radius: float = 600.0,
                        margin: float = 25.0, categories: Iterable[Category] = ATTACHMENT_CATEGORIES,
                        boxes: Optional[Dict[Tuple[str, Mount], ContactBox]] = None) -> List[Edge]:
    """SUPPORT edges of freely placed pieces (turrets, generators, boxes...): the nearby
    structural piece whose contact box (for how the piece is mounted on it) holds it;
    the closest to that box's surface height wins. Turrets on terrain get none."""
    categories = tuple(categories)
    boxes = boxes if boxes is not None else contact_boxes(model)
    structural = [p for p in pieces.values() if p.category not in ATTACHMENT_CATEGORIES]
    grid = _Grid(structural, radius)
    edges = []
    for a in pieces.values():
        if a.category not in categories:
            continue
        best, best_d = None, None
        for s in grid.near(a.position, radius):
            rel = Relation.between(s.position, s.rotation, a.position, a.rotation)
            box = boxes.get((shape_key(s.class_name), mount_of(rel)))
            if box is None or not box.contains(rel.offset, margin):
                continue
            d = abs(rel.offset[2] - box.height)
            if best_d is None or d < best_d:
                best, best_d = s, d
        if best is not None:
            edges.append(Edge(EdgeKind.SUPPORT, a.uuid, best.uuid))
    return edges


def derive_links(pieces: Dict[UUID, Piece], linked: Optional[SocketTable] = None,
                 support: Optional[SocketTable] = None, attachments: Optional[AttachmentModel] = None,
                 rules: Dict[str, GeneratorRule] = GENERATOR_RULES) -> List[Edge]:
    """Every link a base needs, from its pieces alone: snap links, what each piece rests
    on (snapped pieces and freely placed ones) and power. Uses the shipped tables unless
    given others.

    Which of several equally good pieces is recorded as a support (a pillar on the corner
    of four ceilings, a turret where two beams meet) is up to the player in game; any of
    them holds the piece."""
    from .attachments import default_model
    from .sockets import default_table
    linked = linked or default_table(EdgeKind.LINKED)
    support = support or default_table(EdgeKind.SUPPORT)
    attachments = attachments or default_model()
    return (link_pairs(pieces, linked) + support_pairs(pieces, support)
            + attachment_supports(pieces, attachments) + power_pairs(pieces, rules))
