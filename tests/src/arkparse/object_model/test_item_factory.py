"""Generating inventory items from the per-archetype templates.

Every test here writes to a save, so they run against a copy taken with
``store_db`` rather than against the shared fixture.
"""
from pathlib import Path

import pytest

from arkparse import AsaSave
from arkparse.classes import Classes
from arkparse.enums import ArkItemArchetype
from arkparse.object_model.misc.inventory import Inventory
from arkparse.object_model.misc.inventory_item import InventoryItem
from arkparse.object_model.misc.item_factory import ItemFactory

STORAGE_BOX = ("/Game/PrimalEarth/CoreBlueprints/Inventories/PrimalInventoryBP_StorageBox."
               "PrimalInventoryBP_StorageBox_C")
CRYOPOD = ("/Game/Extinction/CoreBlueprints/Weapons/PrimalItem_WeaponEmptyCryopod."
           "PrimalItem_WeaponEmptyCryopod_C")


@pytest.fixture(scope="session")
def writable_save(rag_limited: AsaSave, temp_file_folder: Path) -> AsaSave:
    """A copy of the small Ragnarok save, safe to generate objects into."""
    copy = temp_file_folder / "item_generation.db"
    rag_limited.store_db(copy)
    assert copy.exists(), "Database copy should be created"
    return AsaSave(path=copy)


# The archetype has to be decided from the class alone, since that is all a
# caller passes to ItemFactory.generate.
@pytest.mark.parametrize("blueprint, expected", [
    (Classes.dyes.red.gore, ArkItemArchetype.SIMPLE),
    (Classes.trophies.skeletons.all_bps[0], ArkItemArchetype.SIMPLE),
    (Classes.resources.Basic.metal, ArkItemArchetype.STACKABLE),
    (Classes.consumables.berries.mejoberry, ArkItemArchetype.STACKABLE_SPOILING),
    (Classes.consumables.fertilized_eggs.all_bps[0], ArkItemArchetype.FERTILIZED_EGG),
    (Classes.skins.chibis.all_bps[0], ArkItemArchetype.SKIN),
    (CRYOPOD, ArkItemArchetype.CRYOPOD),
    (Classes.equipment.weapons.advanced.longneck, ArkItemArchetype.WEAPON),
    (Classes.equipment.saddles.rex, ArkItemArchetype.SADDLE),
    (Classes.equipment.armor.flak.helmet, ArkItemArchetype.ARMOR),
])
def test_archetype_is_derived_from_the_class(blueprint: str, expected: ArkItemArchetype):
    assert ItemFactory.archetype_of(blueprint) is expected


def test_engram_uses_the_blueprint_template():
    """An engram shares its class with the item but needs the _bp template."""
    item = ItemFactory.archetype_of(Classes.equipment.weapons.advanced.longneck)
    engram = ItemFactory.archetype_of(Classes.equipment.weapons.advanced.longneck,
                                      is_blueprint=True)
    assert not item.is_blueprint
    assert engram is ArkItemArchetype.WEAPON_BP and engram.is_blueprint


# A generated item must come back out of the save as the class that was asked
# for, not as the class of the template it was stamped from.
@pytest.mark.parametrize("blueprint", [
    Classes.dyes.red.gore,
    Classes.resources.Basic.metal,
    Classes.consumables.berries.mejoberry,
    Classes.consumables.fertilized_eggs.all_bps[0],
    Classes.skins.chibis.all_bps[0],
    CRYOPOD,
    Classes.equipment.weapons.advanced.longneck,
    Classes.equipment.saddles.rex,
])
def test_generated_item_round_trips(writable_save: AsaSave, blueprint: str):
    item = ItemFactory.generate(writable_save, blueprint)

    reread = InventoryItem(item.object.uuid, writable_save)
    assert reread.object is not None, "generated item is not readable back from the save"
    assert reread.object.blueprint == blueprint


# A template is only useful if it carries the properties its archetype is
# defined by: those can be written later, but never added.
@pytest.mark.parametrize("blueprint, required", [
    (CRYOPOD, ["AssociatedDinoID1", "AssociatedDinoID2", "CustomItemDatas"]),
    (Classes.consumables.fertilized_eggs.all_bps[0],
     ["EggNumberOfLevelUpPointsApplied", "EggDinoAncestors", "EggColorSetIndices"]),
    (Classes.skins.chibis.all_bps[0], ["ItemColorID"]),
    (Classes.consumables.berries.mejoberry, ["ItemQuantity", "NextSpoilingTime"]),
    (Classes.equipment.weapons.advanced.longneck,
     ["SavedDurability", "ItemRating", "ItemQualityIndex", "ItemStatValues"]),
])
def test_template_carries_its_defining_properties(writable_save: AsaSave, blueprint: str,
                                                  required: list):
    item = ItemFactory.generate(writable_save, blueprint)
    present = {p.name for p in item.object.properties}
    missing = [name for name in required if name not in present]
    assert not missing, f"{blueprint} generated without {missing}"


def test_generated_inventory_starts_empty(writable_save: AsaSave):
    inventory = Inventory.generate_from_template(writable_save, STORAGE_BOX)
    assert inventory.object.blueprint == STORAGE_BOX
    assert inventory.number_of_items == 0


def test_items_can_be_added_to_an_empty_inventory(writable_save: AsaSave):
    """The first item inserts the InventoryItems array; the rest replace it."""
    inventory = Inventory.generate_from_template(writable_save, STORAGE_BOX)
    assert inventory.number_of_items == 0

    added = []
    for _ in range(3):
        item = ItemFactory.generate(writable_save, Classes.resources.Basic.metal,
                                    owner_inventory_uuid=inventory.object.uuid)
        inventory.add_item(item.object.uuid)
        added.append(item.object.uuid)

    # Re-read from the save rather than trusting the in-memory object.
    reread = Inventory(inventory.object.uuid, writable_save)
    assert reread.number_of_items == 3
    assert set(reread.item_classes) == set(added)
    for item_class in reread.item_classes.values():
        assert item_class == Classes.resources.Basic.metal


def test_item_added_to_inventory_points_back_at_it(writable_save: AsaSave):
    inventory = Inventory.generate_from_template(writable_save, STORAGE_BOX)
    item = ItemFactory.generate(writable_save, Classes.resources.Basic.metal,
                                owner_inventory_uuid=inventory.object.uuid)
    inventory.add_item(item.object.uuid)

    reread = InventoryItem(item.object.uuid, writable_save)
    assert reread.owner_inv_uuid == inventory.object.uuid


def _own_uuid(save: AsaSave, uuid) -> bytes:
    """The UUID an object's binary carries after its closing None and a 1."""
    binary = save.get_parser_for_game_object(uuid).byte_buffer
    obj = save.get_game_object_by_id(uuid)
    last = obj.properties[-1]
    position = last.name_position + len(last.bytes) + 8 + 4
    return binary[position:position + 16]


# Each object repeats its own UUID after its properties; stamped from a template
# it must not keep the one of the object the template was taken from.
@pytest.mark.parametrize("blueprint", [
    Classes.resources.Basic.metal,
    CRYOPOD,
    Classes.equipment.weapons.advanced.longneck,
])
def test_generated_item_carries_its_own_uuid(writable_save: AsaSave, blueprint: str):
    first = ItemFactory.generate(writable_save, blueprint).object.uuid
    second = ItemFactory.generate(writable_save, blueprint).object.uuid
    assert _own_uuid(writable_save, first) == first.bytes
    assert _own_uuid(writable_save, second) == second.bytes


def test_generated_inventory_carries_its_own_uuid(writable_save: AsaSave):
    inventory = Inventory.generate_from_template(writable_save, STORAGE_BOX)
    assert _own_uuid(writable_save, inventory.object.uuid) == inventory.object.uuid.bytes
