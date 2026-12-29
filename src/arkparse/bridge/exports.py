"""A base export (a folder with base.json, str_/inv_/itm_ files and loc_ transforms) as a BaseSpec for the live mod.

    spec = export_spec(folder, at=(x, y, z), yaw=90, owner=Owner(team), contents=("items", "ammo", "fuel"))
    spec.base                      # the BaseSpec to build
    spec.leaning                   # keys of the pieces left out: the mod only turns pieces, it can't tilt them
    spec.lost                      # what can't come along, e.g. {"item names": 2, "pin codes": 1}

or all in one go: `BridgeClient.build_export(folder, at, ...)`.

Contents come only on request (`contents`, or `ALL` for everything):
- "items": the items in storage (boxes, vaults, fridges, ...);
- "ammo": the items in turrets;
- "fuel": the items in generators, Tek shields and fires;
- "health": max health and how damaged each piece is;
- "locks": locked doors, gates and containers (a PIN lock comes as a plain lock: the mod can't write PIN codes);
- "signs": the text of signs.

Not carried over: item names (the mod can't set them), PIN codes, durability of items (the mod refills it), the dinos in
cryopods (they come as empty pods). `lost` counts each of them.
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Union
from uuid import UUID

from .basespec import from_pieces
from .spec import BaseSpec, ItemSpec, Owner, StructureSpec

CONTENTS = ("items", "ammo", "fuel", "health", "locks", "signs")
ALL = CONTENTS

_AMMO = ("Turret",)
_FUEL = ("Generator", "TekShield", "ForceField", "Campfire", "Forge", "Grill", "Fireplace", "Torch", "Brazier")


def leans(rotation: Any) -> bool:
    """A piece that is tilted or hangs upside down, not just turned (a basegen Quat)."""
    return abs(rotation.x) > 1e-3 or abs(rotation.y) > 1e-3


def container_kind(blueprint: str) -> str:
    """What a structure's inventory holds: "ammo" (turrets), "fuel" (generators, shields, fires) or "items"."""
    name = blueprint.rsplit(".", 1)[-1]
    if any(w in name for w in _AMMO):
        return "ammo"
    if any(w in name for w in _FUEL):
        return "fuel"
    return "items"


@dataclass
class ExportSpec:
    base: BaseSpec
    leaning: List[str] = field(default_factory=list)       # keys of the pieces left out
    lost: Dict[str, int] = field(default_factory=dict)      # what can't come along -> how often


@dataclass
class ExportBuild:
    """What `BridgeClient.build_export` did: the base it built, key -> ActorRef, the keys of the leaning pieces left
    out, what couldn't come along, and with dryrun the report instead of refs."""
    base: BaseSpec
    refs: Dict[str, Any]
    leaning: List[str] = field(default_factory=list)
    lost: Dict[str, int] = field(default_factory=dict)
    report: Optional[Dict[str, Any]] = None


def _objects(folder: Path, prefix: str) -> Dict[UUID, Any]:
    from arkparse.object_model.ark_game_object import ArkGameObject
    from arkparse.utils import ImportFile
    out = {}
    for path in sorted(folder.glob(f"{prefix}_*.bin")):
        f = ImportFile(str(path))
        out[f.uuid] = ArkGameObject(uuid=f.uuid, binary_reader=f.standalone_parser())
    return out


def _ref(value: Any) -> Optional[UUID]:
    v = getattr(value, "value", value)
    try:
        return UUID(str(v))
    except (TypeError, ValueError):
        return None


def item_spec(obj: Any, lost: Optional[Dict[str, int]] = None) -> Optional[ItemSpec]:
    """One saved item object as an ItemSpec: class, quantity, blueprint or not, raw stats, tier and rating.
    Engrams and hidden items give None. What can't come along is counted in `lost`."""
    def note(what: str) -> None:
        if lost is not None:
            lost[what] = lost.get(what, 0) + 1

    if obj.get_property_value("bIsEngram", False) or obj.get_property_value("bHideFromInventoryDisplay", False):
        return None
    raw = {int(p.position or 0): int(p.value) for p in obj.properties if p.name == "ItemStatValues" and p.value}
    quality = obj.get_property_value("ItemQualityIndex", None)
    if obj.get_property_value("CustomItemName", None):
        note("item names")
    if obj.get_property_value("CustomItemDatas", None) and "Cryopod" in obj.blueprint:
        note("dinos in cryopods")
    return ItemSpec(obj.blueprint, quantity=max(1, int(obj.get_property_value("ItemQuantity", 1) or 1)),
                    is_blueprint=bool(obj.get_property_value("bIsBlueprint", False)), raw_stats=raw,
                    quality_index=int(quality) if quality is not None and raw else None,
                    rating=float(obj.get_property_value("ItemRating", 0.0) or 0.0) if quality is not None and raw else None)


def export_spec(folder: Union[str, Path], at: Optional[Sequence[float]] = None, yaw: float = 0.0,
                owner: Optional[Owner] = None, name: Optional[str] = None,
                contents: Iterable[str] = (), tag_prefix: Optional[str] = None) -> ExportSpec:
    """Read an export as a BaseSpec: its keystone at `at` (default: where it was), turned `yaw` degrees around it,
    for `owner`. Leaning pieces are left out (`leaning`), the others stand upright. `contents` picks what comes along
    besides the pieces (see the module documentation); unknown names raise ValueError."""
    from arkparse.basegen.corpus import read_export
    from arkparse.basegen.geometry import Quat

    wanted = set(contents)
    unknown = wanted - set(CONTENTS)
    if unknown:
        raise ValueError(f"Unknown contents {sorted(unknown)}: choose from {list(CONTENTS)}")
    folder = Path(folder)
    saved = read_export(folder, name=name)
    if saved.keystone is None:
        raise ValueError("This export has no keystone to put it down by.")
    keep = [p for p in saved.pieces.values() if not leans(p.rotation)]
    leaning = [str(p.uuid) for p in saved.pieces.values() if leans(p.rotation)]
    upright = [dataclasses.replace(p, transform=Quat.from_yaw(p.rotation.yaw).to_transform(p.position)) for p in keep]
    base = from_pieces(upright, saved.edges, saved.keystone, at=at, yaw=yaw, owner=owner, name=saved.name,
                       tag_prefix=tag_prefix)
    lost: Dict[str, int] = {}
    if wanted:
        base = dataclasses.replace(base, structures=_with_contents(folder, base.structures, wanted, lost))
    return ExportSpec(base, leaning, lost)


def _with_contents(folder: Path, structures: List[StructureSpec], wanted: set, lost: Dict[str, int]) -> List[StructureSpec]:
    objs = _objects(folder, "str")
    invs = _objects(folder, "inv") if wanted & {"items", "ammo", "fuel"} else {}
    items = _objects(folder, "itm") if invs else {}
    out = []
    for spec in structures:
        obj = objs.get(UUID(spec.key))
        if obj is None:
            out.append(spec)
            continue
        change: Dict[str, Any] = {}
        if "health" in wanted:
            top, now = obj.get_property_value("MaxHealth", None), obj.get_property_value("Health", None)
            if top:
                change["max_health"] = float(top)
                if now is not None and now < top:
                    change["health_pct"] = round(100.0 * float(now) / float(top), 3)
        if "locks" in wanted:
            pin = obj.get_property_value("bIsPinLocked", False)
            if obj.get_property_value("bIsLocked", False) or pin:
                change["locked"] = True
            if pin or obj.get_property_value("CurrentPinCode", 0):
                lost["pin codes"] = lost.get("pin codes", 0) + 1
        if "signs" in wanted and obj.get_property_value("SignText", None):
            change["sign_text"] = str(obj.get_property_value("SignText"))
        if container_kind(spec.blueprint) in wanted:
            inv = invs.get(_ref(obj.get_property_value("MyInventoryComponent", None)))
            if inv is not None:
                found = [items.get(_ref(r)) for r in inv.get_property_value("InventoryItems", None) or []]
                change["items"] = [it for it in (item_spec(o, lost) for o in found if o is not None) if it is not None]
        out.append(dataclasses.replace(spec, **change) if change else spec)
    return out
