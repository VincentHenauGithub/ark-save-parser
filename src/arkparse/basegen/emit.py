"""Put a laid-out base into a save: clone a template per piece, give it its place and
the base's links (snap, support, power), and return it as a `Base`.

The pieces come as `Piece`s whose UUIDs are the ones the new objects get, and the links
as `Edge`s between those UUIDs (see `linker.derive_links`). Templates come from a
`TemplateStore` (the palette harvest, or `templates_from_exports`).
"""
from __future__ import annotations

import json
import shutil
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple
from uuid import UUID, uuid4

from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.object_model.bases.base import Base
from arkparse.object_model.misc.object_owner import ObjectOwner
from arkparse.parsing.property_editor import PropertyEditor
from arkparse.parsing.struct.object_reference import ObjectReference
from arkparse.utils import ImportFile
from arkparse.utils.import_file import _name_encoder

from .categories import category_of, class_name
from .corpus import Edge, EdgeKind, Piece, find_exports
from .palette import TEMPLATE_FILE, TemplateStore
from .sockets import class_key, shape_key

# Link properties a template may carry from where it was built; all are rewritten.
LINK_PROPERTIES = ("LinkedStructures", "PlacedOnFloorStructure", "StructuresPlacedOnFloor",
                   "WirelessExchangeRefs", "PrimarySnappedStructureChild", "PrimarySnappedStructureParent")
# Other things a template brings that aren't the new piece's: its paint lives in a
# separate object that exports don't carry; a piece built on a platform saddle points at
# that dino, and the game deletes a structure whose saddle dino is gone. The number of
# items counts what the template held, and the new piece starts empty.
TEMPLATE_ONLY_PROPERTIES = ("PaintingComponent", "SaddleDino", "CurrentItemCount")
# What a dedicated storage box holds is an amount on the box itself; other containers keep
# such an amount too. A new piece starts empty.
BOX_CONTENT_PROPERTIES = ("SelectedResourceClass", "ResourceCount", "SaveGameResourceCount")
# Inventory contents aren't cloned: a template's ammo or fuel is not the new base's.
INVENTORY_CONTENT_PROPERTIES = ("InventoryItems", "EquippedItems", "ItemSlots")


@dataclass
class EmitReport:
    base: Base
    missing_templates: List[str]
    dangling: Dict[UUID, List[str]]  # references outside the base, stripped from the pieces: uuid -> property names


def _editor(save, data: bytes) -> Tuple[PropertyEditor, ArkGameObject]:
    from arkparse.saves.save_connection import object_parser
    obj = ArkGameObject(uuid=None, binary_reader=object_parser(data, save.save_context))
    encode = _name_encoder(save)
    return PropertyEditor(data, obj.properties[0].name_position, save.save_context.get_name, encode), obj


def _links_by_piece(edges: Iterable[Edge]):
    linked: Dict[UUID, Set[UUID]] = defaultdict(set)
    placed_on: Dict[UUID, UUID] = {}
    carries: Dict[UUID, List[UUID]] = defaultdict(list)
    wireless: Dict[UUID, Dict[str, Tuple[List[UUID], List[UUID]]]] = defaultdict(dict)
    for e in edges:
        if e.kind is EdgeKind.LINKED:
            linked[e.source].add(e.target)
            linked[e.target].add(e.source)
        elif e.kind is EdgeKind.SUPPORT:
            placed_on[e.source] = e.target
            carries[e.target].append(e.source)
        elif e.kind in (EdgeKind.POWER, EdgeKind.WIRELESS):
            wireless[e.source].setdefault(e.channel, ([], []))[0].append(e.target)
            wireless[e.target].setdefault(e.channel, ([], []))[1].append(e.source)
    return linked, placed_on, carries, wireless


def _references(value, out: Set[UUID]) -> None:
    """Every object UUID referenced anywhere in a property value."""
    if isinstance(value, ObjectReference):
        try:
            out.add(UUID(str(value.value)))
        except (ValueError, TypeError):
            pass
        return
    for attr in ("properties", "values", "value"):
        inner = getattr(value, attr, None)
        if inner is not None and inner is not value and not isinstance(inner, (str, bytes, int, float)):
            if isinstance(inner, (list, tuple, set)):
                for v in inner:
                    _references(v, out)
            else:
                _references(inner, out)
    if isinstance(value, (list, tuple, set)):
        for v in value:
            _references(v, out)


def dangling_references(obj: ArkGameObject, known: Set[UUID]) -> List[str]:
    """Properties of `obj` that refer to objects outside `known`."""
    out = []
    for prop in obj.properties:
        refs: Set[UUID] = set()
        _references(prop.value, refs)
        if refs - known:
            out.append(prop.name)
    return out


def emit(save, pieces: Dict[UUID, Piece], edges: Iterable[Edge], templates: TemplateStore,
         owner: Optional[ObjectOwner] = None, keystone: Optional[UUID] = None) -> EmitReport:
    """Create the base's objects in `save` and return it. Pieces without a template are
    left out (listed in the report)."""
    from arkparse.api.structure_api import StructureApi
    from arkparse.object_model.structures import StructureWithInventory

    edges = list(edges)
    usable = {c: _usable(templates, c) for c in {p.blueprint for p in pieces.values()}}
    missing = sorted({class_key(b) for b, ok in usable.items() if not ok})
    placed = {u: p for u, p in pieces.items() if usable[p.blueprint]}
    linked, placed_on, carries, wireless = _links_by_piece(e for e in edges if e.source in placed and e.target in placed)

    transforms = b"".join(u.bytes + p.transform.to_bytes() for u, p in placed.items())
    save.add_actor_transforms(transforms)
    save.read_actor_locations()

    known: Set[UUID] = set(placed)
    dangling: Dict[UUID, List[str]] = {}
    created: List[Tuple[UUID, Optional[UUID]]] = []
    for uuid, piece in placed.items():
        folder = templates.path(piece.blueprint)
        info = json.loads((folder / TEMPLATE_FILE).read_text())
        old_uuid = UUID(info["uuid"])
        data = ImportFile(str(folder / f"str_{old_uuid}.bin")).parser_for(save).byte_buffer
        data = data.replace(old_uuid.bytes, uuid.bytes)

        inv_uuid = None
        if info.get("inventory"):
            old_inv = UUID(info["inventory"])
            inv_uuid = uuid4()
            inv = ImportFile(str(folder / f"inv_{old_inv}.bin")).parser_for(save).byte_buffer
            inv = inv.replace(old_inv.bytes, inv_uuid.bytes).replace(old_uuid.bytes, uuid.bytes)
            ed, _ = _editor(save, inv)
            for name in INVENTORY_CONTENT_PROPERTIES:
                ed.remove(name)
            save.add_obj_to_db(inv_uuid, ed.data)
            known.add(inv_uuid)
            data = data.replace(old_inv.bytes, inv_uuid.bytes)

        ed, _ = _editor(save, data)
        for name in LINK_PROPERTIES + TEMPLATE_ONLY_PROPERTIES + BOX_CONTENT_PROPERTIES:
            ed.remove(name)
        ed.put("LinkedStructures", ed.object_array("LinkedStructures", sorted(linked.get(uuid, ()), key=str)))
        ed.put("PlacedOnFloorStructure", ed.object_property("PlacedOnFloorStructure", placed_on.get(uuid)))
        ed.put("StructuresPlacedOnFloor", ed.object_array("StructuresPlacedOnFloor", carries.get(uuid, [])))
        ed.put("WirelessExchangeRefs", ed.wireless_refs(wireless.get(uuid, {})))
        # Anything else still pointing outside the new base came from the template's own
        # surroundings: drop it rather than leave the game a reference it may act on.
        _, obj = _editor(save, ed.data)
        left = dangling_references(obj, known | ({inv_uuid} if inv_uuid else set()))
        for name in left:
            ed.remove(name)
        if left:
            dangling[uuid] = left
        save.add_obj_to_db(uuid, ed.data)
        created.append((uuid, inv_uuid))

    api = StructureApi(save)
    structures = {}
    for uuid, inv_uuid in created:
        obj = ArkGameObject(uuid=uuid, binary_reader=save.get_parser_for_game_object(uuid))
        structure = api._parse_single_structure(obj, bypass_inventory=False)
        structure.reidentify(uuid)
        if isinstance(structure, StructureWithInventory) and structure.inventory is not None:
            structure.inventory.renumber_name(new_number=structure.object.get_name_number())
            structure.inventory.update_binary()
        structures[uuid] = structure

    base = Base(keystone if keystone in structures else None, structures)
    if owner is not None:
        base.set_owner(owner)
    return EmitReport(base, missing, dangling)


def _usable(templates: TemplateStore, blueprint: str) -> bool:
    """A template exists, and if its structure has an inventory, so does the template's."""
    if not templates.has(blueprint):
        return False
    folder = templates.path(blueprint)
    info = json.loads((folder / TEMPLATE_FILE).read_text())
    if info.get("inventory"):
        return (folder / f"inv_{info['inventory']}.bin").exists()
    f = ImportFile(str(folder / f"str_{info['uuid']}.bin"))
    return ArkGameObject(uuid=f.uuid, binary_reader=f.standalone_parser()).get_property_value("MyInventoryComponent") is None


def templates_from_exports(root: Path, folder: Path) -> TemplateStore:
    """A template store made of objects from exported bases (one per class, from the
    first export that has it), for use before a palette has been harvested."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for export in find_exports(root):
        for path in sorted(export.glob("str_*.bin")):
            f = ImportFile(str(path))
            obj = ArkGameObject(uuid=f.uuid, binary_reader=f.standalone_parser())
            key = class_key(obj.blueprint)
            target = folder / key
            if (target / TEMPLATE_FILE).exists():
                continue
            inventory = obj.get_property_value("MyInventoryComponent")
            inv_uuid = getattr(inventory, "value", None) if inventory is not None else None
            if inv_uuid and not (export / f"inv_{inv_uuid}.bin").exists():
                continue  # its inventory wasn't exported; another export may have a whole one
            target.mkdir(parents=True, exist_ok=True)
            stems = [f"str_{f.uuid}", f"loc_{f.uuid}"] + ([f"inv_{inv_uuid}"] if inv_uuid else [])
            for stem in stems:
                for suffix in (".bin", "_n.json", "_info.json", ".json"):
                    src = export / f"{stem}{suffix}"
                    if src.exists():
                        shutil.copy2(src, target / src.name)
            (target / TEMPLATE_FILE).write_text(json.dumps({
                "blueprint": obj.blueprint, "class": key, "shape": shape_key(obj.blueprint),
                "category": category_of(obj.blueprint).value, "uuid": str(f.uuid),
                "inventory": str(inv_uuid) if inv_uuid else None, "source": str(export),
            }, indent=2))
    return TemplateStore(folder)
