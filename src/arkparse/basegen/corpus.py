"""Read exported bases (as written by `Base.store_binary`) into a plain model, without a save.

Each structure becomes a `Piece` (class, transform, inventory) and the references
between them become typed `Edge`s:

- LINKED: snap adjacency (`LinkedStructures`), unordered
- SUPPORT: a piece and the floor it was placed on (`PlacedOnFloorStructure` /
  `StructuresPlacedOnFloor`), source = placed piece, target = floor
- POWER: wireless power (`WirelessExchangeRefs[channel].WirelessSources/Consumers` on
  the "Power" or "TekPower" channel), source = consumer, target = generator
- WIRELESS: the other wireless channels (water between tanks and crop plots, dedicated
  storage networks, ammo crates...), same direction, with the channel
- SNAP: primary snap parent (`PrimarySnappedStructureChild/Parent`), source = child

The game stores every edge on both ends; `Edge.both_ends` says whether it was.
"""
from __future__ import annotations

import json
import logging
import os
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple
from uuid import UUID

from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.parsing.struct.actor_transform import ActorTransform
from arkparse.utils import ImportFile

from .categories import Category, category_of, class_name
from .geometry import Frame, Quat, Vec3, dominant_yaw

_log = logging.getLogger(__name__)


class EdgeKind(str, Enum):
    LINKED = "linked"
    SUPPORT = "support"
    POWER = "power"
    WIRELESS = "wireless"
    SNAP = "snap"


POWER_CHANNELS = ("Power", "TekPower")


@dataclass(frozen=True)
class Edge:
    kind: EdgeKind
    source: UUID
    target: UUID
    channel: Optional[str] = None  # POWER / WIRELESS: the channel ("Power", "TekPower", "Water", ...)
    both_ends: bool = True


@dataclass
class Piece:
    uuid: UUID
    blueprint: str
    transform: ActorTransform
    inventory: Optional[UUID] = None
    properties: Dict[str, object] = field(default_factory=dict)  # a few scalar properties worth keeping

    @property
    def class_name(self) -> str:
        return class_name(self.blueprint)

    @property
    def category(self) -> Category:
        return category_of(self.blueprint)

    @property
    def position(self) -> Vec3:
        return (self.transform.x, self.transform.y, self.transform.z)

    @property
    def rotation(self) -> Quat:
        return Quat.of(self.transform)

    @property
    def team(self) -> Optional[int]:
        """The owning tribe's (or solo player's) targeting team."""
        return self.properties.get("TargetingTeam")


@dataclass
class CorpusBase:
    name: str
    path: Path
    keystone: Optional[UUID]
    pieces: Dict[UUID, Piece]
    edges: List[Edge]
    meta: Dict[str, object] = field(default_factory=dict)
    aliases: List[str] = field(default_factory=list)  # names of exports with the same layout

    @property
    def frame(self) -> Frame:
        """The keystone's position and yaw (the spot marker the base was built on), or,
        without a keystone, the pieces' centre and the heading most of them line up with."""
        k = self.pieces.get(self.keystone) if self.keystone else None
        if k is not None:
            return Frame(k.position, k.rotation.yaw)
        ps = [p.position for p in self.pieces.values()]
        centre = tuple(sum(c) / len(ps) for c in zip(*ps))
        upright = [p.rotation.yaw for p in self.pieces.values() if p.category is not Category.TURRET]
        return Frame(centre, dominant_yaw(upright))

    def edges_of(self, kind: EdgeKind) -> List[Edge]:
        return [e for e in self.edges if e.kind is kind]

    def signature(self) -> Tuple:
        """Identifies the layout: classes at their (rounded) positions in the base frame."""
        frame = self.frame
        return tuple(sorted((p.class_name,) + tuple(round(c) for c in frame.to_local(p.position))
                            for p in self.pieces.values()))


# property -> (kind, the referring piece is the edge's source)
_REFERENCE_PROPERTIES = {
    "LinkedStructures": (EdgeKind.LINKED, True),
    "PlacedOnFloorStructure": (EdgeKind.SUPPORT, True),
    "StructuresPlacedOnFloor": (EdgeKind.SUPPORT, False),
    "PrimarySnappedStructureParent": (EdgeKind.SNAP, True),
    "PrimarySnappedStructureChild": (EdgeKind.SNAP, False),
}
_KEPT_PROPERTIES = ("MaxHealth", "bIsFoundation", "CurrentVariantTag", "TargetingTeam")


def _uuids(value) -> List[UUID]:
    values = value if isinstance(value, list) else [value]
    out = []
    for v in values:
        ref = getattr(v, "value", v)
        try:
            out.append(UUID(str(ref)))
        except ValueError:
            pass
    return out


def _wireless(obj: ArkGameObject) -> Iterable[Tuple[str, str, List[UUID]]]:
    """(channel, 'WirelessSources' | 'WirelessConsumers', uuids) from WirelessExchangeRefs."""
    refs = obj.find_property("WirelessExchangeRefs")
    if refs is None:
        return
    for channel in getattr(refs.value, "properties", []):
        for direction in getattr(channel.value, "properties", []):
            values = getattr(direction.value, "values", None) or []
            yield channel.name, direction.name, _uuids(list(values))


def _claims(obj: ArkGameObject) -> Iterable[Tuple[EdgeKind, UUID, UUID, Optional[str]]]:
    me = obj.uuid
    for prop in obj.properties:
        rule = _REFERENCE_PROPERTIES.get(prop.name)
        if rule is None:
            continue
        kind, i_am_source = rule
        for other in _uuids(prop.value):
            yield (kind, me, other, None) if i_am_source else (kind, other, me, None)
    for channel, direction, others in _wireless(obj):
        kind = EdgeKind.POWER if channel in POWER_CHANNELS else EdgeKind.WIRELESS
        for other in others:
            # A consumer lists its sources; a source lists its consumers.
            yield (kind, me, other, channel) if direction == "WirelessSources" else (kind, other, me, channel)


def read_export(folder: Path, name: Optional[str] = None) -> CorpusBase:
    """Read one exported base folder (with a base.json)."""
    folder = Path(folder)
    meta = json.loads((folder / "base.json").read_text())
    pieces: Dict[UUID, Piece] = {}
    claims: Dict[Tuple[EdgeKind, UUID, UUID, Optional[str]], set] = defaultdict(set)
    for path in sorted(folder.glob("str_*.bin")):
        f = ImportFile(str(path))
        loc = folder / f"loc_{f.uuid}.json"
        if not loc.exists():
            _log.warning("%s has no transform, skipped", path.name)
            continue
        obj = ArkGameObject(uuid=f.uuid, binary_reader=f.standalone_parser())
        inventory = obj.get_property_value("MyInventoryComponent")
        pieces[f.uuid] = Piece(
            uuid=f.uuid, blueprint=obj.blueprint, transform=ActorTransform(from_json=loc),
            inventory=_uuids(inventory)[0] if inventory is not None and _uuids(inventory) else None,
            properties={k: obj.get_property_value(k) for k in _KEPT_PROPERTIES if obj.has_property(k)},
        )
        for kind, source, target, channel in _claims(obj):
            key = (kind, *sorted((source, target), key=str), None) if kind is EdgeKind.LINKED \
                else (kind, source, target, channel)
            claims[key].add(f.uuid)

    edges = []
    for (kind, source, target, channel), claimed_by in claims.items():
        if source not in pieces or target not in pieces or source == target:
            continue  # a reference to something outside the export
        edges.append(Edge(kind, source, target, channel, both_ends={source, target} <= claimed_by))
    keystone = UUID(meta["keystone"]) if meta.get("keystone") else None
    return CorpusBase(name=name or folder.name, path=folder, keystone=keystone if keystone in pieces else None,
                      pieces=pieces, edges=edges, meta=meta)


def _connected(pieces: Dict[UUID, Piece], edges: List[Edge]) -> List[List[UUID]]:
    """Groups of pieces joined by any edge, largest first."""
    neighbours: Dict[UUID, set] = defaultdict(set)
    for e in edges:
        neighbours[e.source].add(e.target)
        neighbours[e.target].add(e.source)
    seen: set = set()
    groups = []
    for start in pieces:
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
        groups.append(group)
    return sorted(groups, key=len, reverse=True)


def from_save(save, name: str = "save", min_pieces: int = 5) -> List[CorpusBase]:
    """The structures of a loaded save as bases: each group of pieces joined by links
    (snap, support or power) is one base. Groups under `min_pieces` are left out."""
    from arkparse.api.structure_api import StructureApi

    transforms = save.save_context.actor_transforms
    pieces: Dict[UUID, Piece] = {}
    claims: Dict[Tuple[EdgeKind, UUID, UUID, Optional[str]], set] = defaultdict(set)
    for uuid, obj in StructureApi(save).get_all_objects().items():
        t = transforms.get(uuid)
        if t is None or t.in_cryopod or not obj.blueprint:
            continue
        inventory = obj.get_property_value("MyInventoryComponent")
        refs = _uuids(inventory) if inventory is not None else []
        pieces[uuid] = Piece(uuid=uuid, blueprint=obj.blueprint, transform=t, inventory=refs[0] if refs else None,
                             properties={k: obj.get_property_value(k) for k in _KEPT_PROPERTIES if obj.has_property(k)})
        for kind, source, target, channel in _claims(obj):
            key = (kind, *sorted((source, target), key=str), None) if kind is EdgeKind.LINKED \
                else (kind, source, target, channel)
            claims[key].add(uuid)

    edges = [Edge(kind, s, t, ch, both_ends={s, t} <= by)
             for (kind, s, t, ch), by in claims.items() if s in pieces and t in pieces and s != t]
    by_piece: Dict[UUID, List[Edge]] = defaultdict(list)
    for e in edges:
        by_piece[e.source].append(e)
    bases = []
    for i, group in enumerate(_connected(pieces, edges)):
        if len(group) < min_pieces:
            break
        members = set(group)
        bases.append(CorpusBase(name=f"{name}#{i}", path=Path(name), keystone=None,
                                pieces={u: pieces[u] for u in group},
                                edges=[e for u in group for e in by_piece[u] if e.target in members]))
    return bases


def find_exports(root: Path) -> List[Path]:
    """Every exported base folder below `root`, in a stable order."""
    out = []
    for directory, _, files in os.walk(root):
        if "base.json" in files:
            out.append(Path(directory))
    return sorted(out)


def load_corpus(root: Path, dedupe: bool = True) -> List[CorpusBase]:
    """Read every export below `root`. With `dedupe`, exports with the same layout are
    read once; the others are listed in the kept base's `aliases`."""
    root = Path(root)
    bases: List[CorpusBase] = []
    by_signature: Dict[Tuple, CorpusBase] = {}
    for folder in find_exports(root):
        name = folder.relative_to(root).as_posix()
        try:
            base = read_export(folder, name)
        except Exception as e:  # one broken export shouldn't stop the rest
            _log.warning("Could not read %s: %r", name, e)
            continue
        if not base.pieces:
            continue
        if dedupe:
            sig = base.signature()
            if sig in by_signature:
                by_signature[sig].aliases.append(name)
                continue
            by_signature[sig] = base
        bases.append(base)
    return bases
