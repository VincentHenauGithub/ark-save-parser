"""Laying out pieces on the building grid.

A `Layout` collects pieces in a spot's own frame (x along the marker's heading, origin at
the marker) and turns them into world `Piece`s. The `kit` holds where pieces go relative
to each other, read off the socket table: a wall on a foundation's edge, a pillar under
its corner, a ceiling on a wall... Every relation in it is a real snap socket (tested), so
a layout built from it snaps the way the game does.

Grid conventions (a foundation's frame, its pivot at 0):
- foundations sit 300 apart; their top surface is at +50;
- walls and pillars have their pivot at their middle and stand 300 high: a wall on a
  foundation's edge is at +200, a pillar under its corner at -100;
- a wall with yaw 0 runs along y, one with yaw 90 along x;
- a ceiling's pivot is at the top of the walls it rests on.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from typing import Callable, Dict, Iterable, List, Optional, Tuple
from uuid import UUID, uuid4

from .categories import Category, category_of
from .corpus import Edge, EdgeKind, Piece
from .geometry import CELL, Frame, Quat, Vec3

HALF = CELL / 2
FOUNDATION_TOP = 50.0      # above a foundation's pivot
FOUNDATION_UNDER = 50.0    # its underside, below the pivot
PIECE_HALF_HEIGHT = 150.0  # walls and pillars: pivot to top or bottom
LEVEL = 300.0


class kit:
    """Offsets between pieces on the grid (from the first piece's pivot, both at yaw 0
    unless said otherwise)."""
    WALL_ON_FOUNDATION_Z = FOUNDATION_TOP + PIECE_HALF_HEIGHT          # 200
    PILLAR_ON_FOUNDATION_Z = FOUNDATION_TOP + PIECE_HALF_HEIGHT        # 200
    PILLAR_UNDER_FOUNDATION_Z = FOUNDATION_TOP - PIECE_HALF_HEIGHT     # -100
    CEILING_ON_WALL_Z = PIECE_HALF_HEIGHT                              # 150, at the wall's top
    WALL_ON_CEILING_Z = PIECE_HALF_HEIGHT                              # 150
    BEAM_ON_THIN_PILLAR = (0.0, HALF, PIECE_HALF_HEIGHT)               # a flat thin pillar at a thin pillar's top


@lru_cache(maxsize=1)
def blueprints() -> Dict[str, str]:
    """Placed class name -> blueprint, for every structure arkparse knows of."""
    from .structure_items import _classes
    return dict(_classes()[0])


def blueprint(cls: str) -> str:
    try:
        return blueprints()[cls]
    except KeyError:
        raise KeyError(f"No blueprint known for {cls}") from None


@dataclass
class Placed:
    """A piece in the layout's frame."""
    key: int
    cls: str
    position: Vec3
    rotation: Quat
    role: str = ""                    # what it's for: "deck", "skirt", "tower", "turret"...
    support: Optional[int] = None     # the piece it rests on (attachments)


def _spot_key(cls: str, position: Vec3) -> Tuple:
    return (cls,) + tuple(round(c / 10) for c in position)


@dataclass
class Layout:
    frame: Frame
    pieces: List[Placed] = field(default_factory=list)
    keystone: Optional[int] = None
    _index: Dict[Tuple, int] = field(default_factory=dict, repr=False)
    level: float = 0.0                  # the ground raiders come over (layout z), below the marker where the deck lies lower
    ground: Optional[Callable[[float, float], Optional[float]]] = None     # its height (layout x, y -> z) where it is known

    def add(self, cls: str, position: Vec3, yaw: float = 0.0, role: str = "", support: Optional[int] = None,
            rotation: Optional[Quat] = None) -> int:
        """Add a piece at `position` (layout frame), turned by `yaw` (or `rotation`). Where a
        piece of the same class already stands (two features claiming one corner), that one
        is returned instead of a second copy."""
        position = tuple(float(c) for c in position)
        spot = _spot_key(cls, position)
        if spot in self._index and support is None:
            return self._index[spot]
        key = len(self.pieces)
        self.pieces.append(Placed(key, cls, position, rotation if rotation is not None else Quat.from_yaw(yaw), role, support))
        self._index.setdefault(spot, key)
        return key

    def by_role(self, role: str) -> List[Placed]:
        return [p for p in self.pieces if p.role == role]

    def occupied(self, cls: str, position: Vec3, tolerance: float = 5.0) -> bool:
        return _spot_key(cls, position) in self._index

    def to_world(self) -> Tuple[Dict[UUID, Piece], Dict[int, UUID], List[Edge]]:
        """World pieces (with fresh UUIDs), the UUID of each layout key, and the support
        edges the layout already knows (attachments on what they were placed on)."""
        ids = {p.key: uuid4() for p in self.pieces}
        out: Dict[UUID, Piece] = {}
        for p in self.pieces:
            world_rot = self.frame.rotation_to_world(p.rotation)
            out[ids[p.key]] = Piece(ids[p.key], blueprint(p.cls), world_rot.to_transform(self.frame.to_world(p.position)))
        supports = [Edge(EdgeKind.SUPPORT, ids[p.key], ids[p.support]) for p in self.pieces if p.support is not None]
        return out, ids, supports


def is_attachment(cls: str) -> bool:
    return category_of(cls) in (Category.TURRET, Category.GENERATOR, Category.STORAGE, Category.DECOR, Category.OTHER,
                                Category.DEFENCE)


@lru_cache(maxsize=2)
def _table(kind: EdgeKind):
    from .sockets import default_table
    return default_table(kind)


class Snapper:
    """Places pieces at real sockets: given a piece already in the layout and the class to
    attach, it offers every place the socket table allows, and `place` takes the one nearest
    to where a module wants it. Modules can then ask for "a half wall on this ceiling's
    edge, about here" without knowing the exact offsets, and still snap as the game does."""

    def __init__(self, layout: Layout, max_distance: float = 80.0):
        self.layout = layout
        self.max_distance = max_distance
        self.linked = _table(EdgeKind.LINKED)
        self.support = _table(EdgeKind.SUPPORT)
        self._cache: Dict[Tuple[str, str], list] = {}

    def _relations(self, parent_cls: str, cls: str):
        from .sockets import shape_key
        key = (shape_key(parent_cls), shape_key(cls))
        if key not in self._cache:
            self._cache[key] = [s.relation for table in (self.linked, self.support)
                                for s in table.sockets_from(parent_cls) if s.target == key[1]]
        return self._cache[key]

    def options(self, parent: int, cls: str) -> List[Tuple[Vec3, Quat]]:
        """Every socket position and rotation (layout frame) for `cls` on piece `parent`."""
        p = self.layout.pieces[parent]
        out = []
        for rel in self._relations(p.cls, cls):
            offset = p.rotation.rotate(rel.offset)
            out.append((tuple(a + b for a, b in zip(p.position, offset)), p.rotation * rel.rotation))
        return out

    def place(self, parent: int, cls: str, near: Vec3, yaw: Optional[float] = None, role: str = "",
              max_distance: Optional[float] = None) -> Optional[int]:
        """Put `cls` at the socket of `parent` nearest to `near` (layout frame), preferring one
        whose heading is `yaw` (mod 180) when given; None if none is within `max_distance` or
        that place is taken."""
        import math
        limit = self.max_distance if max_distance is None else max_distance
        best, best_d = None, None
        for pos, rot in self.options(parent, cls):
            d = math.dist(pos, near)
            if yaw is not None:
                diff = abs(((rot.yaw - yaw) + 90) % 180 - 90)
                d += diff * 2
            if d <= limit and (best_d is None or d < best_d):
                best, best_d = (pos, rot), d
        if best is None or self.layout.occupied(cls, best[0]):
            return None
        return self.layout.add(cls, best[0], rotation=best[1], role=role)


def keep_only(layout: Layout, keep: Iterable[int]) -> Dict[int, int]:
    """Drop every piece not in `keep`; returns old key -> new key for those kept."""
    keep = set(keep)
    mapping: Dict[int, int] = {}
    pieces = []
    for p in layout.pieces:
        if p.key in keep:
            mapping[p.key] = len(pieces)
            pieces.append(p)
    for p in pieces:
        p.key = mapping[p.key]
        p.support = mapping.get(p.support) if p.support is not None else None
    layout.pieces = pieces
    layout.keystone = mapping.get(layout.keystone) if layout.keystone is not None else None
    layout._index = {}
    for p in pieces:
        layout._index.setdefault(_spot_key(p.cls, p.position), p.key)
    return mapping


def prune(layout: Layout) -> Dict[int, int]:
    """Drop structure pieces that don't snap (through other pieces) to the keystone, and
    anything mounted on them: wild layouts stay one connected base. Returns the key mapping."""
    from .linker import link_pairs, support_pairs
    from .sockets import default_table
    pieces, ids, supports = layout.to_world()
    back = {u: k for k, u in ids.items()}
    edges = link_pairs(pieces, _table(EdgeKind.LINKED)) + support_pairs(pieces, _table(EdgeKind.SUPPORT)) + supports
    neighbours: Dict[UUID, set] = {}
    for e in edges:
        neighbours.setdefault(e.source, set()).add(e.target)
        neighbours.setdefault(e.target, set()).add(e.source)
    start = ids[layout.keystone]
    seen, stack = {start}, [start]
    while stack:
        u = stack.pop()
        for v in neighbours.get(u, ()):
            if v not in seen:
                seen.add(v)
                stack.append(v)
    keep = {back[u] for u in seen}
    # Attachments (no snap links) stay when what they're mounted on stays.
    for p in layout.pieces:
        if p.support is not None and p.support in keep:
            keep.add(p.key)
    return keep_only(layout, keep)


def clip(layout: Layout, half_x: float, half_y: float) -> Dict[int, int]:
    """Drop pieces farther than `half_x` / `half_y` from the layout's origin along its x / y
    (features reaching past the spot), and anything mounted on them."""
    keep = {p.key for p in layout.pieces if abs(p.position[0]) <= half_x and abs(p.position[1]) <= half_y}
    keep |= {p.key for p in layout.pieces if p.support is not None and p.support in keep}
    return keep_only(layout, keep)
