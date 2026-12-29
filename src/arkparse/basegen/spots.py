"""Spots for bases, marked in a save with marker pieces.

You place a marker piece where a base should go: a tek foundation for a main base, a
tek quarter foundation for a tower and so on (`DEFAULT_MARKERS`, configurable). A marker
is a piece on its own, snapped to nothing, so pieces of real bases never count; pieces
around a "palette" sign don't either. Each marker is a `Spot`: a type, where and which
way, and the footprint a base there may take. Spots near each other form a `Location`
(a main spot with its towers, say), written to the location files raid spawning reads.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple
from uuid import UUID

from .categories import class_name
from .corpus import CorpusBase, EdgeKind, Piece
from .geometry import CELL, Quat, Vec3

# Spot types that start a location of their own; the others join the nearest one.
ANCHOR_TYPES = ("huge", "main", "outpost", "water", "cliff")


@dataclass(frozen=True)
class MarkerRule:
    spot_type: str
    classes: Tuple[str, ...]          # placed class names (with _C) that mark it
    footprint: Tuple[int, int]        # cells (300 uu) across, along the marker's x and y
    paired: bool = False              # two markers make one spot (the ends of a wall run)


DEFAULT_MARKERS: Tuple[MarkerRule, ...] = (
    MarkerRule("main", ("Floor_Tek_C",), (12, 12)),
    MarkerRule("tower", ("Floor_Quarter_Tek_C", "BP_ASR_Foundation_Tall_Tek_C"), (3, 3)),
    MarkerRule("water", ("BP_TriFoundation_Tek_C",), (6, 6)),
    MarkerRule("huge", ("Floor_Stone_C",), (50, 50)),
    MarkerRule("outpost", ("Floor_Metal_C",), (5, 5)),
    MarkerRule("cliff", ("Metal_Platform_BP_Small_C",), (6, 6)),
    MarkerRule("vault", ("BP_TriFoundation_Metal_C",), (2, 2)),
    MarkerRule("wall_run", ("Pillar_Metal_C",), (1, 1), paired=True),
)


@dataclass
class Spot:
    spot_type: str
    markers: List[UUID]
    position: Vec3            # the marker (for a wall run: the middle of its ends)
    yaw: float                # the marker's heading (wall run: along the run)
    footprint: Tuple[float, float]  # uu, along the heading and across it
    ends: Optional[Tuple[Vec3, Vec3]] = None

    @property
    def marker(self) -> UUID:
        return self.markers[0]

    def as_json(self) -> dict:
        t = Quat.from_yaw(self.yaw).to_transform(self.position)
        out = {"type": self.spot_type, "location": t.as_json(), "yaw": round(self.yaw, 2),
               "footprint": [round(self.footprint[0]), round(self.footprint[1])]}
        if len(self.markers) > 1:
            out["markers"] = [str(u) for u in self.markers]
        if self.ends:
            out["ends"] = [[round(c, 1) for c in e] for e in self.ends]
        return out

    @staticmethod
    def from_json(marker: str, data: dict, rules: Sequence[MarkerRule] = DEFAULT_MARKERS) -> "Spot":
        """A spot from its location-file entry. Older files have no heading or footprint: the
        heading then comes from the transform and the footprint from the spot type's rule."""
        from ..parsing.struct.actor_transform import ActorTransform
        t = data["location"]
        yaw = data.get("yaw")
        if yaw is None:
            yaw = Quat.of(ActorTransform.from_json(t)).yaw
        footprint = data.get("footprint")
        if footprint is None:
            rule = next((r for r in rules if r.spot_type == data["type"]), None)
            footprint = tuple(c * CELL for c in rule.footprint) if rule else (CELL, CELL)
        markers = [UUID(u) for u in data.get("markers", [marker])]
        ends = tuple(tuple(e) for e in data["ends"]) if data.get("ends") else None
        return Spot(data["type"], markers, (t["x"], t["y"], t["z"]), float(yaw),
                    (float(footprint[0]), float(footprint[1])), ends)


@dataclass
class Location:
    anchor: Spot
    spots: List[Spot] = field(default_factory=list)  # the anchor first

    @staticmethod
    def from_json(data: Dict[str, dict], rules: Sequence[MarkerRule] = DEFAULT_MARKERS) -> "Location":
        """A location from its file (see `as_json`); the anchor is its biggest anchor-type spot."""
        spots = [Spot.from_json(k, v, rules) for k, v in data.items() if isinstance(v, dict) and "location" in v]
        if not spots:
            raise ValueError("a location file needs at least one spot")
        rank = {t: i for i, t in enumerate(ANCHOR_TYPES)}
        anchor = min(spots, key=lambda s: rank.get(s.spot_type, len(rank)))
        return Location(anchor, [anchor] + [s for s in spots if s is not anchor])

    def name(self, ark_map=None) -> str:
        """'base_<lat>_<lon>' like the existing location files (map coordinates when the map is known)."""
        if ark_map is not None:
            c = Quat.from_yaw(0).to_transform(self.anchor.position).as_map_coords(ark_map)
            lat, lon = c.lat, c.long
        else:
            lat, lon = self.anchor.position[0] / 1000, self.anchor.position[1] / 1000
        return f"base_{lat:.1f}_{lon:.1f}".replace(".", "_")

    def as_json(self) -> Dict[str, dict]:
        """The location file: per marker UUID its spot (type and location, as raid spawning
        reads them, plus heading and footprint)."""
        return {str(s.marker): s.as_json() for s in self.spots}


def _rules_by_class(rules: Sequence[MarkerRule]) -> Dict[str, MarkerRule]:
    return {c: r for r in rules for c in r.classes}


def find_markers(pieces: Dict[UUID, Piece], edges: Iterable, rules: Sequence[MarkerRule] = DEFAULT_MARKERS,
                 ignore_near: Iterable[Vec3] = (), ignore_radius: float = 6000.0,
                 team: Optional[int] = None) -> List[Tuple[Piece, MarkerRule]]:
    """Marker pieces: of a marker class, snapped to nothing, not near `ignore_near`
    (palette signs) and, with `team`, owned by that team (a raid base's keystone is a lone
    tek foundation too)."""
    by_class = _rules_by_class(rules)
    snapped = {u for e in edges if e.kind is EdgeKind.LINKED for u in (e.source, e.target)}
    ignore = list(ignore_near)
    out = []
    for p in pieces.values():
        rule = by_class.get(p.class_name)
        if rule is None or p.uuid in snapped:
            continue
        if team is not None and p.team != team:
            continue
        if any(math.dist(p.position, q) <= ignore_radius for q in ignore):
            continue
        out.append((p, rule))
    return out


def _spot(piece: Piece, rule: MarkerRule) -> Spot:
    return Spot(rule.spot_type, [piece.uuid], piece.position, piece.rotation.yaw,
                (rule.footprint[0] * CELL, rule.footprint[1] * CELL))


def _pair(pieces: List[Piece], rule: MarkerRule) -> Tuple[List[Spot], List[Piece]]:
    """Wall runs: markers paired closest pair first, so a stray marker far away doesn't take
    one end of a run. Returns the spots and any marker left over."""
    pairs = sorted(((math.dist(a.position, b.position), str(a.uuid), str(b.uuid), a, b)
                    for i, a in enumerate(pieces) for b in pieces[i + 1:]), key=lambda t: t[:3])
    taken = set()
    spots = []
    for _, _, _, a, b in pairs:
        if a.uuid in taken or b.uuid in taken:
            continue
        taken.update((a.uuid, b.uuid))
        mid = tuple((x + y) / 2 for x, y in zip(a.position, b.position))
        heading = math.degrees(math.atan2(b.position[1] - a.position[1], b.position[0] - a.position[0]))
        length = math.dist(a.position[:2], b.position[:2])
        spots.append(Spot(rule.spot_type, [a.uuid, b.uuid], mid, heading, (length, rule.footprint[1] * CELL),
                          ends=(a.position, b.position)))
    return spots, [p for p in pieces if p.uuid not in taken]


def find_spots(pieces: Dict[UUID, Piece], edges: Iterable, rules: Sequence[MarkerRule] = DEFAULT_MARKERS,
               ignore_near: Iterable[Vec3] = (), team: Optional[int] = None) -> Tuple[List[Spot], List[Piece]]:
    """Every spot the markers make, and the markers that make none (a lone wall-run end)."""
    edges = list(edges)
    singles, paired = [], defaultdict(list)
    for piece, rule in find_markers(pieces, edges, rules, ignore_near, team=team):
        (paired[rule] if rule.paired else singles).append(_spot(piece, rule) if not rule.paired else piece)
    spots = list(singles)
    unpaired: List[Piece] = []
    for rule, ends in paired.items():
        made, left = _pair(ends, rule)
        spots += made
        unpaired += left
    return spots, unpaired


def _within(a: Vec3, b: Vec3, radius: float, square: bool) -> bool:
    """Horizontally within `radius` of each other: in a circle, or (`square`) within it
    along x and y each, as the older location tools measured."""
    if square:
        return abs(a[0] - b[0]) <= radius and abs(a[1] - b[1]) <= radius
    return math.dist(a[:2], b[:2]) <= radius


def group_locations(spots: Sequence[Spot], radius: float = 10000.0, square: bool = False
                    ) -> Tuple[List[Location], List[Spot]]:
    """Spots into locations: each anchor spot (main, huge, outpost, water, cliff) starts one
    unless it lies within `radius` uu (horizontally) of a bigger anchor; the other spots join
    the nearest anchor within `radius`. Returns the locations and the spots near no anchor."""
    rank = {t: i for i, t in enumerate(ANCHOR_TYPES)}
    anchors = sorted((s for s in spots if s.spot_type in rank), key=lambda s: (rank[s.spot_type], str(s.marker)))
    locations: List[Location] = []
    for s in anchors:
        host = next((l for l in locations if _within(l.anchor.position, s.position, radius, square)), None)
        if host is None:
            locations.append(Location(s, [s]))
        else:
            host.spots.append(s)
    orphans = []
    for s in spots:
        if s.spot_type in rank:
            continue
        near = [l for l in locations if _within(l.anchor.position, s.position, radius, square)]
        if near:
            min(near, key=lambda l: math.dist(l.anchor.position[:2], s.position[:2])).spots.append(s)
        else:
            orphans.append(s)
    return locations, orphans


def locations_in(bases: Iterable[CorpusBase], rules: Sequence[MarkerRule] = DEFAULT_MARKERS,
                 ignore_near: Iterable[Vec3] = (), radius: float = 10000.0, team: Optional[int] = None,
                 square: bool = False):
    """Locations from the pieces and links of `bases` (as `corpus.from_save` gives them,
    with `min_pieces=1` so lone markers are included)."""
    pieces: Dict[UUID, Piece] = {}
    edges = []
    for b in bases:
        pieces.update(b.pieces)
        edges += b.edges
    spots, unpaired = find_spots(pieces, edges, rules, ignore_near, team=team)
    locations, orphans = group_locations(spots, radius, square)
    return locations, orphans, unpaired


def palette_positions(save, text: str = "palette") -> List[Vec3]:
    """Where the palette signs of a save are, to leave their pieces out of the markers."""
    from .palette import find_signs
    return [(s.location.x, s.location.y, s.location.z) for s in find_signs(save, text) if s.location is not None]
