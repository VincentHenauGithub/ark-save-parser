"""Pieces in their own grid's frame, and how well they sit on the building grid.

A base can hold several separately snapped assemblies (a main building and towers
built on their own grids, say), so grids are found per assembly: the pieces joined
by LINKED edges. Pieces without snap links (turrets, most generators and boxes) are
attachments and belong to none.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Dict, List, Optional, Set, Tuple
from uuid import UUID

from .categories import Category, is_flat_pillar
from .corpus import CorpusBase, EdgeKind, Piece
from .geometry import Frame, Vec3, snap_residual, wrap_degrees


@dataclass(frozen=True)
class LocalPiece:
    piece: Piece
    position: Vec3   # in the frame it was localised to
    yaw: float       # heading in that frame, degrees in (-180, 180]
    tilt: float      # 0 upright, 90 on its side, 180 upside down

    @property
    def category(self) -> Category:
        return self.piece.category


def localise(base: CorpusBase, frame: Optional[Frame] = None) -> Dict[UUID, LocalPiece]:
    frame = frame or base.frame
    out = {}
    for uuid, p in base.pieces.items():
        q = frame.rotation_to_local(p.rotation)
        out[uuid] = LocalPiece(p, frame.to_local(p.position), wrap_degrees(q.yaw), q.tilt)
    return out


@dataclass
class Assembly:
    """Pieces snapped together; they share one grid, whose frame is the position and
    yaw of the assembly's root (its most-linked square piece)."""
    frame: Frame
    root: UUID
    pieces: List[UUID]


# Pieces whose heading is a good reference for the grid (round tek pillars are often turned 30°).
_FRAME_CATEGORIES = (Category.FOUNDATION, Category.WALL, Category.CEILING, Category.PILLAR)


def assemblies(base: CorpusBase) -> List[Assembly]:
    """The base split into snapped assemblies, largest first."""
    neighbours: Dict[UUID, Set[UUID]] = defaultdict(set)
    for e in base.edges_of(EdgeKind.LINKED):
        neighbours[e.source].add(e.target)
        neighbours[e.target].add(e.source)

    def rank(u: UUID):
        p = base.pieces[u]
        return (p.category in _FRAME_CATEGORIES, not is_flat_pillar(p.blueprint), len(neighbours[u]), str(u))

    seen: Set[UUID] = set()
    out = []
    for start in sorted(neighbours, key=str):
        if start in seen:
            continue
        group, stack = [], [start]
        seen.add(start)
        while stack:
            u = stack.pop()
            group.append(u)
            for v in neighbours[u] - seen:
                seen.add(v)
                stack.append(v)
        root = base.pieces[max(group, key=rank)]
        out.append(Assembly(Frame(root.position, root.rotation.yaw), root.uuid, sorted(group, key=str)))
    return sorted(out, key=lambda a: -len(a.pieces))


def localised_assemblies(base: CorpusBase) -> List[Tuple[Assembly, Dict[UUID, LocalPiece]]]:
    """Each assembly with its pieces in its own frame."""
    out = []
    for a in assemblies(base):
        local = localise(base, a.frame)
        out.append((a, {u: local[u] for u in a.pieces}))
    return out


@dataclass(frozen=True)
class GridFit:
    """How far a piece is from the grid: xy to the nearest `xy_step`, z to the nearest
    `z_step` above its class's usual height, yaw to the nearest 90° (or 30°)."""
    xy: float
    z: float
    yaw: float

    def on_grid(self, tolerance: float = 5.0, yaw_tolerance: float = 2.0) -> bool:
        return self.xy <= tolerance and self.z <= tolerance and self.yaw <= yaw_tolerance


def grid_fit(lp: LocalPiece, z_offset: float = 0.0, xy_step: float = 75.0, z_step: float = 75.0) -> GridFit:
    x, y, z = lp.position
    return GridFit(
        xy=max(snap_residual(x, xy_step), snap_residual(y, xy_step)),
        z=snap_residual(z - z_offset, z_step),
        yaw=min(snap_residual(lp.yaw, 90.0), snap_residual(lp.yaw, 30.0)),
    )


ZKey = Tuple[str, str]  # (root class, piece class)


def class_z_offsets(bases: List[CorpusBase], z_step: float = 75.0) -> Dict[ZKey, float]:
    """Per (root class, class), the usual height above the z grid: pieces' pivots aren't
    all at the same point (a foundation's is at its top, a pillar's at its foot)."""
    seen: Dict[ZKey, Counter] = defaultdict(Counter)
    for base in bases:
        for a, local in localised_assemblies(base):
            root_class = base.pieces[a.root].class_name
            for lp in local.values():
                seen[(root_class, lp.piece.class_name)][round(lp.position[2] % z_step) % round(z_step)] += 1
    return {k: float(c.most_common(1)[0][0]) for k, c in seen.items()}


def grid_report(bases: List[CorpusBase], tolerance: float = 5.0) -> Dict[str, object]:
    """Share of snapped pieces on their assembly's grid: overall, per category and per
    base, the worst classes, and how many pieces are attachments."""
    offsets = class_z_offsets(bases)
    total = on = attachments = 0
    per_cat: Dict[str, List[int]] = defaultdict(lambda: [0, 0])
    per_class: Dict[str, List[int]] = defaultdict(lambda: [0, 0])
    per_base: Dict[str, List[int]] = {}
    for base in bases:
        b = [0, 0]
        snapped = 0
        for a, local in localised_assemblies(base):
            root_class = base.pieces[a.root].class_name
            for lp in local.values():
                ok = grid_fit(lp, offsets.get((root_class, lp.piece.class_name), 0.0)).on_grid(tolerance)
                for counter in (per_cat[lp.category.value], per_class[lp.piece.class_name], b):
                    counter[0] += ok
                    counter[1] += 1
                on += ok
                total += 1
                snapped += 1
        attachments += len(base.pieces) - snapped
        per_base[base.name] = b
    worst = sorted(((c, n, t) for c, (n, t) in per_class.items() if n < t), key=lambda r: r[1] / r[2])
    return {
        "on_grid": on / total if total else 1.0, "snapped": total, "attachments": attachments,
        "per_category": {c: round(n / t, 4) for c, (n, t) in per_cat.items()},
        "per_base": {b: round(n / t, 4) for b, (n, t) in per_base.items() if t},
        "worst_classes": [(c, f"{n}/{t}") for c, n, t in worst[:10]],
    }


def edge_offsets(base: CorpusBase, kind: EdgeKind) -> List[Tuple[str, str, Vec3, float, float]]:
    """For each edge of `kind`: source class, target class, the target's offset in the
    source's own frame, the yaw between them and the target's tilt relative to the source."""
    world = localise(base, Frame((0.0, 0.0, 0.0), 0.0))
    out = []
    for e in base.edges_of(kind):
        s, t = world.get(e.source), world.get(e.target)
        if s is None or t is None:
            continue
        own = Frame(s.piece.position, s.piece.rotation.yaw)
        rel = own.rotation_to_local(t.piece.rotation)
        out.append((s.piece.class_name, t.piece.class_name, own.to_local(t.piece.position),
                    wrap_degrees(rel.yaw), rel.tilt))
    return out
