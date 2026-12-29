"""Gene scanners holding gene traits, generated into a save (AP-60: loot for raid-base chests).

A gene scanner keeps its traits as one CustomItemData named ``StoredTraits`` (read from real saves, and as the bridge
mod writes it live, v0.20):

* ``CustomDataNames``: the traits, ``Name[tier]`` with tier 0 shown as +1 (``InheritHealthMutable[0]``);
* ``CustomDataClasses``: for every trait, the species' dino *entry* class
  (``/Game/ScorchedEarth/CoreBlueprints/DinoEntries/DinoEntry_Wyvern.DinoEntry_Wyvern_C``);
* ``CustomDataFloats``: an id per trait (0, 1, 2, ... in the scanners seen).

The species' entry class comes from the game: ``assets/dino_entries.json`` (433 species, read in the DevKit by
DinoNameTag the way ``PrimalGameData.GetDinoEntry`` matches, 2026-12-23; variants share their base species' entry).
Species without one (mods outside the DevKit, the Crystal Wyvern, a few end-game and Astral creatures) are refused.

    scanner = generate_gene_scanner(save, ["InheritHealthRobust[2]", "Angry[0]"], species=Classes.dinos.raptor,
                                    owner_inventory_uuid=box.inventory.object.uuid)
    box.inventory.add_item(scanner.object.uuid)
"""
from __future__ import annotations

import copy
import json
import os
import re
from functools import lru_cache
from importlib.resources import files
from typing import Dict, List, Optional, Sequence
from uuid import UUID

from arkparse.object_model.misc.__parsed_object_base import ParsedObjectBase
from arkparse.object_model.misc.inventory_item import InventoryItem

GENE_SCANNER = "/Game/Packs/Steampunk/Weapons/GeneScanner/PrimalItem_WeaponGeneScanner.PrimalItem_WeaponGeneScanner_C"
MAX_TRAITS = 10
_TRAIT = re.compile(r"^[A-Za-z]+\[\d\]$")


@lru_cache(maxsize=1)
def _entries() -> Dict[str, str]:
    path = files("arkparse.assets") / "dino_entries.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError):
        return {}


def dino_entry(species: str) -> Optional[str]:
    """The dino entry class of a species (its blueprint class path), as the game gives it; None when unknown."""
    return _entries().get(species)


def stored_traits(item) -> List[str]:
    """The traits a gene scanner (an InventoryItem or ArkGameObject) holds."""
    obj = getattr(item, "object", item)
    for data in obj.get_property_value("CustomItemDatas", None) or []:
        if data.custom_data_name == "StoredTraits":
            return list(data.names or [])
    return []


def generate_gene_scanner(save, traits: Sequence[str], species: Optional[str] = None,
                          entry: Optional[str] = None, owner_inventory_uuid: Optional[UUID] = None) -> InventoryItem:
    """A gene scanner in `save` holding `traits` (1 to 10, ``Name[tier]``) of one species: give the species' dino
    class (`species`, looked up with `dino_entry`) or its dino entry class (`entry`). With `owner_inventory_uuid` it
    points at that inventory; adding it to the inventory's list is ``Inventory.add_item``."""
    from arkparse.object_model.cryopods import embedded_writer as writer

    traits = list(traits)
    if not 1 <= len(traits) <= MAX_TRAITS:
        raise ValueError(f"A gene scanner holds 1 to {MAX_TRAITS} traits, not {len(traits)}")
    bad = [t for t in traits if not _TRAIT.match(t)]
    if bad:
        raise ValueError(f"Traits are written Name[tier], e.g. InheritHealthRobust[0]: {bad}")
    if entry is None:
        if species is None:
            raise ValueError("Give the species or its dino entry class")
        entry = dino_entry(species)
        if entry is None:
            raise ValueError(f"No dino entry known for {species}: pass entry=")

    uuid, _ = ParsedObjectBase._generate(save, os.path.join("templates", "item", "gene_scanner"))
    item = InventoryItem(uuid, save)
    if owner_inventory_uuid is not None:
        item.replace_uuid(owner_inventory_uuid, item.owner_inv_uuid)
    item.reidentify(uuid, update=False)

    prop = item.object.find_property("CustomItemDatas")
    data = copy.deepcopy(prop.value[0])
    cls = data.classes[0]
    data.names = traits
    data.classes = []
    for _ in traits:
        ref = copy.copy(cls)
        ref.value = f"BlueprintGeneratedClass {entry}"
        data.classes.append(ref)
    data.floats = [float(i) for i in range(len(traits))]
    binary = writer.replace_custom_item_data(bytearray(item.binary.byte_buffer), prop,
                                             data.to_bytes(writer.save_name_writer(save)))
    item.binary.byte_buffer = bytes(binary)
    item.update_object()
    decay = item.object.find_property("LastAutoDurabilityDecreaseTime")
    if decay is not None:
        item.binary.replace_double(decay, save.save_context.game_time)
    item.update_binary()
    return item
