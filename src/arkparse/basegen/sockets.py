"""Sockets: the ways two pieces snap together, learned from real bases.

A socket says: a piece of shape B sits at `offset` from a piece of shape A, in A's
own frame, turned by `rotation` relative to A. Pieces of the same shape in another
material (a stone and a metal wall) share their sockets. Square and triangle grids
both come out of this naturally; no global lattice is needed.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from .categories import Category, class_name
from .corpus import CorpusBase, EdgeKind
from .geometry import Quat, Vec3

# Materials that don't change a piece's shape. "MetalCeiling_CS" is a ceiling, "TekWall_..." a wall.
_MATERIAL = re.compile(r"(?i)(?<![A-Za-z])(Thatch|Wood|Adobe|Stone|Metal|Tek|Greenhouse)(?=_|$|[A-Z])")


def shape_key(blueprint_or_class: str) -> str:
    """'Wall_Metal_C' -> 'Wall_*', 'Pillar_Flat_Thin_Tek_C' -> 'Pillar_Flat_Thin_*',
    'MetalCeiling_CS_C' -> '*Ceiling_CS'."""
    name = class_name(blueprint_or_class)
    name = re.sub(r"_C$", "", name)
    name = _MATERIAL.sub("*", name)
    return re.sub(r"_?\*_?\*", "*", name)


def class_key(blueprint_or_class: str) -> str:
    return re.sub(r"_C$", "", class_name(blueprint_or_class))


def symmetry(key: str) -> Tuple[float, ...]:
    """Turns about its own up axis (degrees) that leave a piece looking the same: square
    pieces 4, walls and beams 2 (front and back alike), triangles 3."""
    k = key.lower()
    if "tri" in k:
        return (0.0, 120.0, 240.0)
    if any(w in k for w in ("wall", "beam", "flat", "frame", "railing", "door", "gate", "sloped")):
        return (0.0, 180.0)
    if any(w in k for w in ("floor", "ceiling", "pillar", "foundation")):
        return (0.0, 90.0, 180.0, 270.0)
    return (0.0,)


def angle_between(a: Quat, b: Quat) -> float:
    """Smallest rotation (degrees) taking a to b."""
    dot = abs(a.x * b.x + a.y * b.y + a.z * b.z + a.w * b.w)
    return math.degrees(2 * math.acos(min(1.0, dot)))


@dataclass(frozen=True)
class Relation:
    """Where piece B is relative to piece A, in A's own frame."""
    offset: Vec3
    rotation: Quat

    @staticmethod
    def between(a_pos: Vec3, a_rot: Quat, b_pos: Vec3, b_rot: Quat) -> "Relation":
        inv = a_rot.conjugate()
        d = (b_pos[0] - a_pos[0], b_pos[1] - a_pos[1], b_pos[2] - a_pos[2])
        return Relation(inv.rotate(d), (inv * b_rot))

    def inverse(self) -> "Relation":
        inv = self.rotation.conjugate()
        o = inv.rotate(self.offset)
        return Relation((-o[0], -o[1], -o[2]), inv)

    def distance(self, other: "Relation") -> Tuple[float, float]:
        """(position difference in uu, rotation difference in degrees)."""
        return math.dist(self.offset, other.offset), angle_between(self.rotation, other.rotation)

    def turned(self, a_turn: float, b_turn: float) -> "Relation":
        """The same relation seen from A turned by `a_turn` degrees and with B turned by
        `b_turn`: for pieces with that symmetry, the same physical placement."""
        ra = Quat.from_yaw(-a_turn)
        return Relation(ra.rotate(self.offset), ra * self.rotation * Quat.from_yaw(b_turn))

    def variants(self, a_turns: Sequence[float], b_turns: Sequence[float]) -> List["Relation"]:
        return [self.turned(sa, sb) for sa in a_turns for sb in b_turns]

    def apply(self, a_pos: Vec3, a_rot: Quat) -> Tuple[Vec3, Quat]:
        """The world position and rotation of B, given A's."""
        d = a_rot.rotate(self.offset)
        return (a_pos[0] + d[0], a_pos[1] + d[1], a_pos[2] + d[2]), a_rot * self.rotation


@dataclass
class Socket:
    kind: EdgeKind
    source: str
    target: str
    relation: Relation
    count: int = 1
    bases: Counter = field(default_factory=Counter)  # where it was seen, and how often

    def as_json(self, with_bases: bool = True) -> dict:
        r = self.relation
        return {"kind": self.kind.value, "source": self.source, "target": self.target,
                "offset": [round(c, 2) for c in r.offset],
                "rotation": [round(c, 6) for c in (r.rotation.x, r.rotation.y, r.rotation.z, r.rotation.w)],
                "yaw": round(r.rotation.yaw, 1), "tilt": round(r.rotation.tilt, 1),
                "count": self.count, "bases": dict(sorted(self.bases.items())) if with_bases else len(self.bases)}

    @staticmethod
    def from_json(d: dict) -> "Socket":
        bases = d.get("bases", {})
        # A compact table keeps only how many bases had it.
        bases = Counter({f"#{i}": 1 for i in range(bases)}) if isinstance(bases, int) else Counter(bases)
        return Socket(EdgeKind(d["kind"]), d["source"], d["target"],
                      Relation(tuple(d["offset"]), Quat(*d["rotation"]).normalised()), d["count"], bases)


# Placed freely on a support instead of snapped to it (furniture, crop plots, boxes...).
ATTACHMENT_CATEGORIES = (Category.TURRET, Category.GENERATOR, Category.STORAGE, Category.DECOR, Category.OTHER)

Observation = Tuple[EdgeKind, str, str, str, Relation]  # kind, source class, target class, base name, relation


def observations(base: CorpusBase, kinds: Sequence[EdgeKind] = (EdgeKind.LINKED,)) -> List[Observation]:
    """Every edge of `kinds` as a relation: the target seen from the source. LINKED is
    symmetric, so it's kept both ways; SUPPORT only from the placed piece to what it
    rests on (both ways, a pillar on a pillar couldn't tell which is on top). SUPPORT
    edges of pieces placed freely (turrets, generators, boxes, furniture) are left out:
    those sit anywhere on their support, see `attachments`. Whatever snapped (LINKED)
    did so at a socket, whatever it is."""
    out = []
    for e in base.edges:
        if e.kind not in kinds:
            continue
        a, b = base.pieces[e.source], base.pieces[e.target]
        if e.kind is EdgeKind.SUPPORT and a.category in ATTACHMENT_CATEGORIES:
            continue
        rel = Relation.between(a.position, a.rotation, b.position, b.rotation)
        out.append((e.kind, a.class_name, b.class_name, base.name, rel))
        if e.kind is EdgeKind.LINKED:
            out.append((e.kind, b.class_name, a.class_name, base.name, rel.inverse()))
    return out


def _cells() -> Dict[Tuple[int, int, int], List]:
    return defaultdict(list)


class SocketTable:
    """Sockets per (kind, source key, target key), clustered within a tolerance."""

    def __init__(self, key: Callable[[str], str] = shape_key, tolerance: float = 5.0, angle_tolerance: float = 3.0,
                 use_symmetry: bool = True):
        self.key = key
        self.tolerance = tolerance
        self.angle_tolerance = angle_tolerance
        self.use_symmetry = use_symmetry
        self.sockets: Dict[Tuple[EdgeKind, str, str], List[Socket]] = defaultdict(list)
        # Per pair: offset cell -> (socket, turns) for each symmetric variant of each socket.
        # Cells are twice the tolerance wide, so a socket whose mean drifted a little since
        # it was indexed is still found among the neighbouring cells.
        self._index: Dict[Tuple[EdgeKind, str, str], Dict[Tuple[int, int, int], List]] = defaultdict(_cells)

    def _cell(self, offset: Vec3) -> Tuple[int, int, int]:
        size = 2 * self.tolerance
        return (math.floor(offset[0] / size), math.floor(offset[1] / size), math.floor(offset[2] / size))

    def _turns(self, key: Tuple[EdgeKind, str, str]) -> List[Tuple[float, float]]:
        if not self.use_symmetry:
            return [(0.0, 0.0)]
        return [(sa, sb) for sa in symmetry(key[1]) for sb in symmetry(key[2])]

    def _index_socket(self, key: Tuple[EdgeKind, str, str], s: Socket) -> None:
        cells = self._index[key]
        for sa, sb in self._turns(key):
            cells[self._cell(s.relation.turned(sa, sb).offset)].append((s, sa, sb))

    def _near(self, rel: Relation, key: Tuple[EdgeKind, str, str]) -> Tuple[Optional[Socket], Optional[Relation]]:
        """The closest socket within tolerance, and `rel` as seen in that socket's own
        orientation (it may have matched one of the socket's symmetric variants)."""
        cells = self._index.get(key)
        if not cells:
            return None, None
        cx, cy, cz = self._cell(rel.offset)
        best, best_rel, best_d = None, None, None
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for s, sa, sb in cells.get((cx + dx, cy + dy, cz + dz), ()):
                        d, a = s.relation.turned(sa, sb).distance(rel)
                        if d <= self.tolerance and a <= self.angle_tolerance and (best_d is None or d < best_d):
                            best, best_d = s, d
                            best_rel = rel.turned(-sa, -sb)
        return best, best_rel

    def add(self, kind: EdgeKind, source_cls: str, target_cls: str, rel: Relation, base: str = "") -> Socket:
        k = (kind, self.key(source_cls), self.key(target_cls))
        s, matched = self._near(rel, k)
        if s is not None:
            rel = matched
        else:
            s = Socket(kind, k[1], k[2], rel, 0)
            self.sockets[k].append(s)
            self._index_socket(k, s)
        # running mean of the offset; the rotation of the first sighting is kept (they agree within tolerance)
        n = s.count
        s.relation = Relation(tuple((c * n + o) / (n + 1) for c, o in zip(s.relation.offset, rel.offset)), s.relation.rotation)
        s.count += 1
        if base:
            s.bases[base] += 1
        return s

    @classmethod
    def learn(cls, bases: Iterable[CorpusBase], kinds: Sequence[EdgeKind] = (EdgeKind.LINKED,), **kwargs) -> "SocketTable":
        table = cls(**kwargs)
        for base in bases:
            for kind, a, b, name, rel in observations(base, kinds):
                table.add(kind, a, b, rel, name)
        return table

    def match(self, kind: EdgeKind, source_cls: str, target_cls: str, rel: Relation) -> Optional[Socket]:
        return self._near(rel, (kind, self.key(source_cls), self.key(target_cls)))[0]

    def sockets_from(self, source_cls: str, kind: EdgeKind = EdgeKind.LINKED, expand: bool = True) -> List[Socket]:
        """Every socket of a piece; with `expand`, each in all its symmetric variants
        (the distinct places a neighbour can go)."""
        key = self.key(source_cls)
        out = []
        for (k, src, dst), ss in self.sockets.items():
            if k is not kind or src != key:
                continue
            for s in ss:
                rels = s.relation.variants(symmetry(src), symmetry(dst)) if expand and self.use_symmetry else [s.relation]
                distinct: List[Relation] = []
                for r in rels:
                    if not any(math.dist(r.offset, o.offset) <= self.tolerance and
                               angle_between(r.rotation, o.rotation) <= self.angle_tolerance for o in distinct):
                        distinct.append(r)
                out.extend(Socket(s.kind, s.source, s.target, r, s.count, s.bases) for r in distinct)
        return out

    def pruned(self, min_bases: int = 3, keep: Optional[Callable[[Socket], bool]] = None) -> "SocketTable":
        """A copy with only the sockets seen in at least `min_bases` different bases:
        common placements, without one-off oddities. Sockets `keep` says yes to stay anyway."""
        table = SocketTable(self.key, self.tolerance, self.angle_tolerance, self.use_symmetry)
        for k, ss in self.sockets.items():
            for s in ss:
                if len(s.bases) >= min_bases or (keep is not None and keep(s)):
                    table.sockets[k].append(s)
                    table._index_socket(k, s)
        return table

    def __len__(self) -> int:
        return sum(len(v) for v in self.sockets.values())

    def save(self, path: Path, with_bases: bool = True) -> None:
        """Write the table as JSON; without `with_bases` only the number of bases per socket is kept."""
        data = {"tolerance": self.tolerance, "angle_tolerance": self.angle_tolerance, "use_symmetry": self.use_symmetry,
                "sockets": [s.as_json(with_bases) for ss in self.sockets.values() for s in sorted(ss, key=lambda s: -s.count)]}
        Path(path).write_text(json.dumps(data, indent=None if not with_bases else 1, separators=None if with_bases else (",", ":")))

    @classmethod
    def load(cls, path: Path, key: Callable[[str], str] = shape_key) -> "SocketTable":
        data = json.loads(Path(path).read_text())
        table = cls(key=key, tolerance=data["tolerance"], angle_tolerance=data["angle_tolerance"],
                    use_symmetry=data.get("use_symmetry", True))
        for d in data["sockets"]:
            s = Socket.from_json(d)
            table.sockets[(s.kind, s.source, s.target)].append(s)
            table._index_socket((s.kind, s.source, s.target), s)
        return table


def leave_one_out(bases: List[CorpusBase], kinds: Sequence[EdgeKind] = (EdgeKind.LINKED,),
                  group: Callable[[CorpusBase], str] = lambda b: b.name, **kwargs) -> Dict[str, object]:
    """For each group of bases (by default each base on its own; pass `group` to hold out,
    say, a whole save at a time): is each of its edge relations explained by a socket also
    seen outside the group? Reported separately for piece pairs that occur in other groups
    ("known pairs", the real test) and pairs only that group has (which no other can teach)."""
    table = SocketTable(**kwargs)
    all_obs: Dict[str, List[Observation]] = defaultdict(list)
    for b in bases:
        all_obs[group(b)].extend((k, a, c, group(b), rel) for k, a, c, _, rel in observations(b, kinds))
    for name, obs in all_obs.items():
        for kind, a, b, _, rel in obs:
            table.add(kind, a, b, rel, name)
    pair_bases: Dict[Tuple, set] = defaultdict(set)
    for (kind, src, dst), ss in table.sockets.items():
        for s in ss:
            pair_bases[(kind, src, dst)].update(s.bases)

    known = [0, 0]
    novel = 0
    per_base = {}
    misses: Dict[Tuple[str, str], int] = defaultdict(int)
    for name, obs in all_obs.items():
        f = t = 0
        for kind, a, b, _, rel in obs:
            k = (kind, table.key(a), table.key(b))
            if not pair_bases[k] - {name}:
                novel += 1
                continue
            s = table.match(kind, a, b, rel)
            ok = s is not None and (len(s.bases) > 1 or name not in s.bases)
            f += ok
            t += 1
            if not ok:
                misses[(k[1], k[2])] += 1
        per_base[name] = (f, t)
        known[0] += f
        known[1] += t
    return {"coverage": known[0] / known[1] if known[1] else 1.0, "relations": known[1],
            "novel_pair_relations": novel, "sockets": len(table),
            "per_base": {k: round(f / t, 4) for k, (f, t) in per_base.items() if t},
            "misses": sorted(misses.items(), key=lambda kv: -kv[1])[:15]}


def default_table(kind: EdgeKind = EdgeKind.LINKED) -> SocketTable:
    """The socket table shipped with arkparse (`assets/basegen/sockets_<kind>.json`): learned
    from raid-base exports and thousands of player bases, keeping sockets seen in at least
    3 bases. Rebuild it with `python -m arkparse.basegen learn`."""
    from importlib.resources import as_file, files
    with as_file(files("arkparse.assets") / "basegen" / f"sockets_{kind.value}.json") as path:
        return SocketTable.load(path)
