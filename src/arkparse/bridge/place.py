"""One way to put specs into the world, with two backends:

    placer = Placer(SaveBackend(save, templates=store))   # offline: writes into the save
    placer = Placer(LiveBackend(client))                  # live: the ArkparseBridge mod spawns it
    result = placer.place([DinoSpec(...), StructureSpec(...), BaseSpec(...)])

A spec is a `DinoSpec`, a single `StructureSpec` or a whole `BaseSpec`. Fields a backend
can't do are not silently dropped: they are listed in `PlaceResult.skipped` (or raise with
``strict=True``).

What each backend gives back in `PlaceResult.placed`:

| spec | SaveBackend | LiveBackend |
|---|---|---|
| DinoSpec | the new (Tamed)Dino | ActorRef |
| StructureSpec | the new Structure | ActorRef |
| BaseSpec | the new Base (keys -> uuids in `PlaceResult.keys`) | dict key -> ActorRef |

Offline structures are cloned from a basegen `TemplateStore` (a harvested palette, or
`basegen.emit.templates_from_exports`), one template per class; the base's links (support,
power, wireless, linked) are written exactly as `basegen.emit` does.

What a save takes differs from the live mod in a few places:

- An item's `quality` is a roll of the game, so it is refused; `stats`, `quality_index` and
  `rating` give the item exactly. Fertilized eggs and custom recipes are nothing without data
  an `ItemSpec` doesn't have: those are left out.
- An item is written as one stack, however large, and food without its spoiling time.
- `equipped` is for the saddle of a dino. Whether it fits the species isn't checked.
- `powered` switches a structure on or off. The game works out whether it gets power, and
  switches off what has no fuel.
- `properties` take the type the structure already has them with, else the one
  `arkparse.parsing.object_properties` picks.
- A baby grows on from the moment of the save. When it wants a cuddle is up to the game.
- The imprinter is a name only: the game also keeps their account id, which a spec doesn't have.
"""
from __future__ import annotations

import dataclasses
import json
import struct
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Union
from uuid import UUID, uuid4

from .spec import BaseSpec, DinoSpec, ItemSpec, Owner, StructureSpec, ark_stats, class_path, equipment_kind

Spec = Union[DinoSpec, StructureSpec, BaseSpec]
_SPECS = (DinoSpec, StructureSpec, BaseSpec)


@dataclass
class PlaceResult:
    placed: List[Any] = field(default_factory=list)       # see the module table
    skipped: Dict[int, List[str]] = field(default_factory=dict)  # spec index -> fields not applied
    keys: Dict[int, Dict[str, Any]] = field(default_factory=dict)  # base spec index -> key -> uuid (offline)

    @property
    def ok(self) -> bool:
        return not self.skipped


def _prefixed(prefix: str, names: Sequence[str]) -> List[str]:
    return [f"{prefix}.{n}" for n in names]


def _base_unsupported(base: BaseSpec, structure_fields, dino_fields, base_fields: Sequence[str] = ()) -> List[str]:
    """A base's unsupported fields, each named once: ``structures.<field>``, ``dinos.<field>``."""
    out = set(base_fields)
    for s in base.structures:
        out.update(_prefixed("structures", structure_fields(s)))
    for d in base.dinos:
        out.update(_prefixed("dinos", dino_fields(d)))
    return sorted(out)


# What a new item has in a save; the rest of a template is another item's history.
_ITEM_OWN = {"ItemID", "OwnerInventory", "LastAutoDurabilityDecreaseTime", "ItemVersion", "SavedDurability",
             "bIsBlueprint", "bAllowEquppingItem", "bCanSlot"}
_CRYOPOD = "/Game/Extinction/CoreBlueprints/Weapons/PrimalItem_WeaponEmptyCryopod.PrimalItem_WeaponEmptyCryopod_C"
_NUMBERS = {"IntProperty": "<i", "UInt32Property": "<I", "Int64Property": "<q", "UInt64Property": "<Q",
            "Int16Property": "<h", "UInt16Property": "<H", "Int8Property": "<b", "ByteProperty": "<B",
            "FloatProperty": "<f", "DoubleProperty": "<d"}


def _is_set(value: Any) -> bool:
    return value not in (None, False, [], {})


def _encoded(value: Any, type_name: Optional[str]) -> Any:
    """`value` as `set_properties` takes it, of the type the structure already has the property
    with (None: it hasn't). Raises when it can't be of that type."""
    if isinstance(value, (tuple, list)):
        kind, payload = value
        if not isinstance(kind, str) or not isinstance(payload, bytes):
            raise ValueError("not a (type name, bytes) pair")
        return kind, payload
    if not isinstance(value, (bool, str, int, float)):
        raise ValueError(f"a {type(value).__name__} can't be a property")
    if type_name is None or (type_name, type(value)) in (("BoolProperty", bool), ("StrProperty", str)):
        if isinstance(value, int) and not isinstance(value, bool):
            struct.pack("<i", value)
        return value
    if type_name in _NUMBERS and isinstance(value, (int, float)) and not isinstance(value, bool):
        return type_name, struct.pack(_NUMBERS[type_name], value)
    raise ValueError(f"a {type(value).__name__} doesn't fit a {type_name}")


class SaveBackend:
    """Writes specs into an AsaSave with arkparse's own generators: `dino_factory` for dinos,
    `basegen.emit` (template clones, links written in place) for structures and bases."""

    def __init__(self, save, server_name: Optional[str] = None, templates=None):
        """`templates`: a basegen TemplateStore (or anything with ``has(cls)`` and ``path(cls)``),
        needed only for structures and bases."""
        self.save = save
        self.server_name = server_name
        self.templates = templates
        self._template_objects: Dict[str, Any] = {}

    # -- what can't be done ----------------------------------------------------------

    @staticmethod
    def _left_out(item: ItemSpec) -> Optional[str]:
        """Why this item can't be made at all, None when it can."""
        from arkparse.enums.ark_item_archetype import ArkItemArchetype
        from arkparse.object_model.misc.item_factory import archetype_of
        if item.cryopod is not None:
            return None if class_path(item.blueprint) == _CRYOPOD else "cryopod (only the standard one)"
        return {ArkItemArchetype.FERTILIZED_EGG: "blueprint (fertilized egg)",
                ArkItemArchetype.CUSTOM_RECIPE: "blueprint (custom recipe)"}.get(archetype_of(item.blueprint))

    def _items_unsupported(self, items: Sequence[ItemSpec], on_dino: bool) -> List[str]:
        out = set()
        for item in items:
            why = self._left_out(item)
            if why is not None:
                out.add(why)
                continue
            if item.cryopod is not None:
                out.update(_prefixed("cryopod", self._dino_unsupported(item.cryopod)))
                if item.cryopod.inventory:
                    out.add("cryopod.inventory")
                out.update(f for f in ("stats", "raw_stats", "durability_pct", "custom_name", "quality_index",
                                       "rating", "is_blueprint") if _is_set(getattr(item, f)))
                if item.quantity != 1:
                    out.add("quantity")
            if item.quality:
                out.add("quality")
            if item.equipped and not (on_dino and self._is_worn(items, item)):
                out.add("equipped")
        return sorted(out)

    @staticmethod
    def _is_worn(items: Sequence[ItemSpec], item: ItemSpec) -> bool:
        """Only a saddle, and only the first one asked for."""
        def saddle(i: ItemSpec) -> bool:
            return i.equipped and not i.is_blueprint and i.cryopod is None and equipment_kind(i.blueprint) == "saddle"
        return next((i for i in items if saddle(i)), None) is item

    @staticmethod
    def _has_inventory(blueprint: str) -> bool:
        from arkparse.object_model.dinos.dino_factory import species_of
        species = species_of(class_path(blueprint)) or species_of(blueprint)
        return species is not None and species.inventory is not None

    def _dino_unsupported(self, spec: DinoSpec) -> List[str]:
        out = [f for f in ("boss", "passive") if getattr(spec, f)]
        if spec.inventory and not self._has_inventory(spec.blueprint):
            out.append("inventory (not known for this species)")
        elif spec.inventory:
            out += _prefixed("inventory", self._items_unsupported(spec.inventory, on_dino=True))
        return out

    def _template(self, blueprint: str):
        """The structure `blueprint` is cloned from, as an object."""
        from arkparse.basegen.palette import TEMPLATE_FILE
        from arkparse.object_model.ark_game_object import ArkGameObject
        from arkparse.utils.import_file import ImportFile
        if blueprint not in self._template_objects:
            folder = self.templates.path(blueprint)
            file = ImportFile(str(folder / f"str_{json.loads((folder / TEMPLATE_FILE).read_text())['uuid']}.bin"))
            self._template_objects[blueprint] = ArkGameObject(uuid=file.uuid, binary_reader=file.standalone_parser())
        return self._template_objects[blueprint]

    def _property(self, spec: StructureSpec, name: str) -> Any:
        """The value for property `name` of `spec`, in the type its template has it with."""
        value, prop = spec.properties[name], self._template(spec.blueprint).find_property(name)
        if prop is None:
            return _encoded(value, None)
        kind = prop.type if isinstance(prop.type, str) else getattr(prop.type, "value", str(prop.type))
        kind = {"Boolean": "BoolProperty", "String": "StrProperty"}.get(kind, kind)
        return _encoded(value, kind if kind.endswith("Property") else f"{kind}Property")

    def _structure_unsupported(self, spec: StructureSpec) -> List[str]:
        if self.templates is None:
            return ["blueprint (no template store)"]
        if not self.templates.has(spec.blueprint):
            return ["blueprint (no template)"]
        from arkparse.object_model.structures import Sign, structure_class
        from arkparse.object_model.structures.structure import _DOOR
        if not any(_is_set(getattr(spec, f)) or getattr(spec, f) is False
                   for f in ("items", "locked", "powered", "sign_text", "properties")):
            return []
        template = self._template(spec.blueprint)
        name = template.blueprint.rsplit(".", 1)[-1]
        inventory = template.get_property_value("MyInventoryComponent") is not None
        out = []
        if spec.items and not inventory:
            out.append("items (no inventory)")
        elif spec.items and "Dedicated" in name:
            out.append("items (dedicated storage)")
        elif spec.items:
            out += _prefixed("items", self._items_unsupported(spec.items, on_dino=False))
            fits = template.get_property_value("MaxItemCount", 1)
            if len(self._items_of(spec)) > fits:
                out.append(f"items (only {fits} fit)")
        if spec.locked is not None and not (inventory or template.has_property("bIsLocked") or _DOOR.search(name)):
            out.append("locked (no lock)")
        if spec.powered is not None and not (inventory or template.has_property("bContainerActivated")):
            out.append("powered (no switch)")
        if spec.sign_text is not None and not issubclass(structure_class(template), Sign):
            out.append("sign_text (not a sign)")
        for prop in spec.properties:
            try:
                self._property(spec, prop)
            except (ValueError, struct.error, OverflowError):
                out.append(f"properties.{prop}")
        return out

    def _items_of(self, spec: Union[DinoSpec, StructureSpec]) -> List[ItemSpec]:
        return [i for i in (spec.inventory if isinstance(spec, DinoSpec) else spec.items) if self._left_out(i) is None]

    def unsupported(self, spec: Spec) -> List[str]:
        if isinstance(spec, DinoSpec):
            return self._dino_unsupported(spec)
        if isinstance(spec, StructureSpec):
            return self._structure_unsupported(spec)
        if isinstance(spec, BaseSpec):
            extra = ["clear_foliage_radius"] if spec.clear_foliage_radius else []
            return _base_unsupported(spec, self._structure_unsupported, self._dino_unsupported, extra)
        raise TypeError(f"Can't place a {type(spec).__name__}")

    # -- items ------------------------------------------------------------------------

    def _make_item(self, spec: ItemSpec) -> UUID:
        """The item as the game makes a new one, with what the spec says about it."""
        from arkparse.object_model.misc.item_factory import generate
        from arkparse.parsing.object_properties import set_indexed_property
        item = generate(self.save, spec.blueprint, is_blueprint=spec.is_blueprint)
        equipment = equipment_kind(spec.blueprint) is not None
        props: Dict[str, Any] = {p.name: None for p in item.object.properties if p.name not in _ITEM_OWN}
        if spec.durability_pct is not None:
            props["SavedDurability"] = float(spec.durability_pct) / 100.0
        else:
            props["SavedDurability"] = 1.0 if equipment and item.object.has_property("SavedDurability") else None
        if spec.is_blueprint:
            props["bIsBlueprint"] = True
        if int(spec.quantity) != 1:                     # the game leaves out what is at its default
            props["ItemQuantity"] = int(spec.quantity)
        if spec.quality_index:
            props["ItemQualityIndex"] = ("ByteProperty", bytes([int(spec.quality_index)]))
        if spec.rating is not None:
            props["ItemRating"] = float(spec.rating)
        if spec.custom_name:
            props["CustomItemName"] = spec.custom_name
        item.set_properties(**props)
        raw = spec.raw()
        if raw:
            set_indexed_property(self.save, item.object.uuid, "ItemStatValues", "UInt16Property",
                                 {index: struct.pack("<H", value) for index, value in raw.items() if value})
        return item.object.uuid

    def _fill(self, holder, items: Sequence[ItemSpec], transform, owner: Optional[Owner]) -> None:
        """Put `items` in the inventory of a placed dino or structure, as far as they fit."""
        from arkparse.object_model.cryopods.cryopod import Cryopod
        from arkparse.object_model.dinos.tamed_dino import TamedDino
        for item in items:
            if item.cryopod is not None:
                inside = dataclasses.replace(item.cryopod, transform=transform, inventory=[])
                uuid = Cryopod.from_dino(self.place_dino(inside, owner=owner)).object.uuid
            else:
                uuid = self._make_item(item)
            if item.equipped and isinstance(holder, TamedDino) and self._is_worn(items, item):
                holder.inventory.equip_item(uuid)
            elif holder.add_item(uuid) is False:
                raise ValueError(f"{holder.object.blueprint} is full")

    def _check_items(self, items: Sequence[ItemSpec], owner: Optional[Owner]) -> None:
        """Raise for what can't be written, before anything is."""
        for item in items:
            if item.quantity < 1:
                raise ValueError(f"An item needs a quantity of at least 1, not {item.quantity}")
            if any(not 0 <= v <= 65535 for v in item.raw().values()):
                raise ValueError("Raw item stats go from 0 to 65535")
            if item.durability_pct is not None and not 0 <= item.durability_pct <= 100:
                raise ValueError("Durability is a percentage from 0 to 100")
            if item.quality_index is not None and not 0 <= item.quality_index <= 5:
                raise ValueError("The quality index goes from 0 (Primitive) to 5 (Ascendant)")
            if item.cryopod is not None:
                if (item.cryopod.owner or owner) is None:
                    raise ValueError("The dino in a cryopod needs an owner")
                self._check_dino(dataclasses.replace(item.cryopod, inventory=[]), owner)

    def _check_dino(self, spec: DinoSpec, owner: Optional[Owner]) -> None:
        from arkparse.object_model.dinos.dino import GeneTrait
        if spec.inventory and (spec.owner or owner) is None:
            raise ValueError("A dino with an inventory needs an owner (a tamed dino)")
        if any(not 0 <= p <= 255 for p in spec.mutated_points.values()):
            raise ValueError("Mutation points go from 0 to 255")
        for trait in spec.gene_traits:
            if GeneTrait(str(trait)).trait is None:
                raise ValueError(f"Unknown gene trait {trait!r}")
        self._check_items(self._items_of(spec), spec.owner or owner)

    # -- dinos ------------------------------------------------------------------------

    def place_dino(self, spec: DinoSpec, owner: Optional[Owner] = None):
        from arkparse.object_model.dinos.dino import GeneTrait
        from arkparse.object_model.dinos.dino_factory import generate
        from arkparse.object_model.misc.dino_owner import DinoOwner
        from .convert import to_actor_transform

        if spec.transform is None:
            raise ValueError("A dino placed in a save needs a transform")
        self._check_dino(spec, owner)
        spec_owner = spec.owner or owner
        dino_owner = None
        if spec_owner is not None:
            dino_owner = DinoOwner()
            dino_owner.set_tribe(spec_owner.team, spec_owner.tribe_name or spec_owner.player_name or "")
            if spec_owner.player_id is not None:
                dino_owner.set_player(spec_owner.player_id, spec_owner.player_name or "")
        dino = generate(self.save, spec.blueprint, to_actor_transform(spec.transform),
                        level=spec.level, stat_points=ark_stats(spec.base_points) if spec.base_points else None,
                        is_female=spec.is_female, colors=spec.colors or None, owner=dino_owner, name=spec.name,
                        server_name=self.server_name,
                        tamed_points=ark_stats(spec.tamed_points) if spec.tamed_points else None)
        if spec.baby_age is not None and spec.baby_age < 1:
            dino = dino.make_baby(spec.baby_age)
        if spec.neutered and hasattr(dino, "set_neutered"):
            dino.set_neutered(True)
        if spec.mutated_points:
            dino.stats.set_mutated_points(ark_stats(spec.mutated_points))
        if spec.mutations_male is not None or spec.mutations_female is not None:
            dino.set_mutation_counts(spec.mutations_male, spec.mutations_female)
        for trait in (GeneTrait(str(t)) for t in spec.gene_traits):
            dino.add_gene_trait(trait.trait, trait.level, self.save)
        if spec_owner is not None and (spec.imprint_pct is not None or spec.imprinter_name):
            dino.set_imprint(spec.imprint_pct or 0, spec.imprinter_name)
        if spec.inventory and self._has_inventory(spec.blueprint):
            dino.create_inventory()
            self._fill(dino, self._items_of(spec), spec.transform, spec_owner)
        return dino

    # -- structures and bases -----------------------------------------------------------

    @staticmethod
    def _object_owner(owner: Owner):
        from arkparse.object_model.misc.object_owner import ObjectOwner
        o = ObjectOwner()
        o.set_tribe(owner.team, owner.tribe_name or owner.player_name or "")
        o.set_player(owner.player_id or 0, owner.player_name or "")
        return o

    def place_base(self, base: BaseSpec):
        """Emit every structure of `base` with its links, give each its owner, health and pin,
        then add the base's dinos. Returns (Base, key -> uuid). Refuses (before writing
        anything) when a class has no template."""
        from arkparse.basegen.corpus import Edge, EdgeKind, Piece
        from arkparse.basegen.emit import emit
        from .convert import to_actor_transform

        if self.templates is None:
            raise ValueError("Structures in a save need a template store (SaveBackend(templates=...))")
        missing = sorted({s.blueprint for s in base.structures if not self.templates.has(s.blueprint)})
        if missing:
            raise ValueError(f"No template for {missing}")
        refused = {id(s): self._structure_unsupported(s) for s in base.structures}
        for s in base.structures:
            self._check_items(self._items_of(s), s.owner or base.owner)
        for d in base.dinos:
            self._check_dino(d, base.owner)

        uuids: Dict[str, UUID] = {s.key: uuid4() for s in base.structures}
        pieces = {uuids[s.key]: Piece(uuids[s.key], s.blueprint, to_actor_transform(s.transform))
                  for s in base.structures}
        edges = [Edge(EdgeKind(getattr(ln.kind, "value", ln.kind)), uuids[ln.source], uuids[ln.target], ln.channel)
                 for ln in base.links]
        report = emit(self.save, pieces, edges, self.templates,
                      owner=self._object_owner(base.owner) if base.owner is not None else None,
                      keystone=uuids.get(base.keystone) if base.keystone else None)
        built = report.base
        for s in base.structures:
            structure = built.structures[uuids[s.key]]
            if s.owner is not None:
                structure.owner.replace_self_with(self._object_owner(s.owner), structure.binary)
                structure.update_binary()
            if s.pin is not None:
                structure.set_pincode(int(s.pin))
            if s.max_health is not None:
                structure.set_max_health(float(s.max_health), heal=s.health_pct is None)
            if s.health_pct is not None:
                top = float(s.max_health if s.max_health is not None else structure.max_health)
                structure.set_properties(Health=top * float(s.health_pct) / 100.0)
                structure.current_health = top * float(s.health_pct) / 100.0
            self._finish(structure, s, refused[id(s)], s.owner or base.owner)
        for d in base.dinos:
            self.place_dino(d, owner=base.owner)
        return built, {k: u for k, u in uuids.items()}

    def _finish(self, structure, spec: StructureSpec, refused: List[str], owner: Optional[Owner]) -> None:
        """Lock, switch, sign text, raw properties and items of a structure that stands."""
        def takes(field_name: str) -> bool:
            return not any(r.startswith(f"{field_name} (") for r in refused)

        props = {name: self._property(spec, name) for name in spec.properties if f"properties.{name}" not in refused}
        if spec.locked is not None and takes("locked"):
            props["bIsLocked"] = bool(spec.locked)
        if spec.powered is not None and takes("powered"):
            props["bContainerActivated"] = bool(spec.powered)
        if spec.sign_text is not None and takes("sign_text"):
            props["SignText"] = spec.sign_text
        if props:
            structure.set_properties(**props)
        items = self._items_of(spec)
        if items and not {"items (no inventory)", "items (dedicated storage)"} & set(refused):
            self._fill(structure, items[:structure.max_item_count], spec.transform, owner)

    def place_structure(self, spec: StructureSpec):
        """One structure, unlinked. Returns the new Structure."""
        spec = dataclasses.replace(spec, key=spec.key or "piece")
        built, keys = self.place_base(BaseSpec([spec], keystone=spec.key))
        return built.structures[keys[spec.key]]


class LiveBackend:
    """Spawns specs on a running server through the ArkparseBridge mod."""

    def __init__(self, client):
        self.client = client

    @staticmethod
    def _dino_unsupported(spec: DinoSpec) -> List[str]:
        return spec.live_unsupported()

    def unsupported(self, spec: Spec) -> List[str]:
        """Fields the live mod can't set: item custom names and durability, a dino's
        boss and passive flags, structure pins, power state and raw properties."""
        if isinstance(spec, DinoSpec):
            return self._dino_unsupported(spec)
        if isinstance(spec, StructureSpec):
            return spec.p1_unsupported()
        if isinstance(spec, BaseSpec):
            return _base_unsupported(spec, StructureSpec.p1_unsupported, self._dino_unsupported)
        raise TypeError(f"Can't place a {type(spec).__name__}")

    def place_dino(self, spec: DinoSpec):
        return self.client.spawn_dino(spec)

    def place_structure(self, spec: StructureSpec):
        return self.client.spawn_structure(spec)

    def place_base(self, base: BaseSpec):
        refs = self.client.build(base)
        return refs, {k: r.id for k, r in refs.items()}


class Placer:
    def __init__(self, backend: Union[SaveBackend, LiveBackend], strict: bool = False):
        self.backend = backend
        self.strict = strict

    @staticmethod
    def _list(specs: Union[Spec, Sequence[Spec]]) -> List[Spec]:
        return [specs] if isinstance(specs, _SPECS) else list(specs)

    def check(self, specs: Union[Spec, Sequence[Spec]]) -> Dict[int, List[str]]:
        """Fields each spec has that this backend can't apply (empty: all fine)."""
        return {i: m for i, s in enumerate(self._list(specs)) if (m := self.backend.unsupported(s))}

    def place(self, specs: Union[Spec, Sequence[Spec]]) -> PlaceResult:
        specs = self._list(specs)
        result = PlaceResult(skipped=self.check(specs))
        if self.strict and result.skipped:
            raise ValueError(f"This backend can't apply: {result.skipped}")
        for i, s in enumerate(specs):
            if isinstance(s, DinoSpec):
                result.placed.append(self.backend.place_dino(s))
            elif isinstance(s, StructureSpec):
                result.placed.append(self.backend.place_structure(s))
            elif isinstance(s, BaseSpec):
                built, keys = self.backend.place_base(s)
                result.placed.append(built)
                result.keys[i] = keys
            else:
                raise TypeError(f"Can't place a {type(s).__name__}")
        return result
