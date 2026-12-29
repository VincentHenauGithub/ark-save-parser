"""Regression tests for editing paths that left the save, or the parsed view of
it, inconsistent: moving dinos and bases, filling empty structures, removing
structures, tribe-only owners, listing object uuids, naming tames, forced
blueprints and item counts.

Every test that writes opens its own copy of the save and, where it matters,
stores it and reads it back to check what actually ended up in the file.
"""
import copy
from pathlib import Path

import pytest

from arkparse import AsaSave
from arkparse.api.dino_api import DinoApi
from arkparse.api.equipment_api import EquipmentApi
from arkparse.api.player_api import PlayerApi
from arkparse.api.structure_api import StructureApi
from arkparse.classes import Classes
from arkparse.enums import ArkEquipmentStat, ArkMap
from arkparse.object_model.bases.base import Base
from arkparse.object_model.misc.inventory import Inventory
from arkparse.object_model.misc.item_factory import ItemFactory
from arkparse.object_model.structures import StructureWithInventory
from arkparse.parsing import GameObjectReaderConfiguration
from arkparse.parsing.struct import ActorTransform, ArkVector

TEST_DATA = Path(__file__).parents[3] / "test_data"
SMALL_SAVE = TEST_DATA / "set_2" / "Ragnarok_WP" / "Ragnarok_WP.ark"
LARGE_SAVE = TEST_DATA / "set_1" / "Ragnarok_WP" / "Ragnarok_WP.ark"

TURRETS_AND_GENERATORS = {
    Classes.structures.placed.turrets.auto,
    Classes.structures.placed.turrets.heavy,
    Classes.structures.placed.turrets.tek,
    Classes.structures.placed.tek.generator,
    Classes.structures.placed.metal.generator,
}
AMMO = Classes.equipment.ammo.advanced_rifle_bullet


def _same_position(a: ActorTransform, b: ActorTransform) -> bool:
    return abs(a.x - b.x) < 1e-6 and abs(a.y - b.y) < 1e-6 and abs(a.z - b.z) < 1e-6


def _reopen(save: AsaSave, folder: Path, name: str) -> AsaSave:
    path = folder / name / "Ragnarok_WP.ark"
    save.store_db(path)
    return AsaSave(path)


def test_get_obj_uuids_lists_every_object():
    save = AsaSave(SMALL_SAVE)
    uuids = save.get_obj_uuids()
    assert set(uuids) == {k for k, v in save.get_game_objects().items() if not v.is_hibernated}
    save.close()


@pytest.mark.parametrize("owner_type", [PlayerApi.OwnerType.OBJECT, PlayerApi.OwnerType.DINO])
def test_get_as_owner_for_a_tribe_without_player(owner_type):
    save = AsaSave(LARGE_SAVE)
    player_api = PlayerApi(save)
    tribe = player_api.tribes[0]

    owner = player_api.get_as_owner(owner_type, tribe_id=tribe.tribe_id)

    if owner_type == PlayerApi.OwnerType.OBJECT:
        assert owner.tribe_id == tribe.tribe_id and owner.tribe_name == tribe.name
        assert owner.id_ is None and owner.player_name is None
    else:
        assert owner.target_team == tribe.tribe_id and owner.tribe == tribe.name
        assert owner.id_ is None and owner.player is None
    save.close()


def test_moving_a_dino_updates_its_position_in_memory(temp_file_folder: Path):
    save = AsaSave(LARGE_SAVE)
    dino = next(d for d in DinoApi(save).get_all_tamed().values()
                if d.object.has_property("SavedBaseWorldLocation")
                and save.get_actor_transform(d.object.uuid) is not None)
    old = save.get_actor_transform(dino.object.uuid)
    target = ActorTransform(vector=ArkVector(x=old.x + 1000, y=old.y - 2000, z=old.z + 300))

    dino.set_location(target)

    assert _same_position(save.get_actor_transform(dino.object.uuid), target)
    assert _same_position(save.get_game_object_by_id(dino.object.uuid).location, target)
    dino.rotation  # used to reload the stale transform over the new location
    assert _same_position(dino.location, target)

    reopened = _reopen(save, temp_file_folder, "moved_dino")
    assert _same_position(reopened.get_actor_transform(dino.object.uuid), target)
    reopened.close()
    save.close()


def test_moving_a_base_updates_positions_in_memory(temp_file_folder: Path):
    save = AsaSave(LARGE_SAVE)
    config = GameObjectReaderConfiguration(blueprint_name_filter=lambda n: n in TURRETS_AND_GENERATORS)
    structures = {k: s for k, s in StructureApi(save).get_all(config).items() if s.location is not None}
    structures = dict(list(structures.items())[:5])
    before = {k: copy.copy(save.get_actor_transform(k)) for k in structures}
    old_transforms = {k: save.get_actor_transform(k) for k in structures}

    base = Base(keystone=None, structures=structures)
    target = ActorTransform(vector=ArkVector(x=base.location.x + 5000, y=base.location.y, z=base.location.z - 100))
    offset = (target.x - base.location.x, target.y - base.location.y, target.z - base.location.z)
    base.move_to(target, save)

    assert _same_position(base.location, target)
    for key in structures:
        expected = ActorTransform(vector=ArkVector(x=before[key].x + offset[0], y=before[key].y + offset[1],
                                                   z=before[key].z + offset[2]))
        assert _same_position(save.get_actor_transform(key), expected)
        assert _same_position(save.get_game_object_by_id(key).location, expected)
        # The transforms parsed from the save are replaced, not edited in place.
        assert _same_position(old_transforms[key], before[key])

    reopened = _reopen(save, temp_file_folder, "moved_base")
    for key in structures:
        assert _same_position(reopened.get_actor_transform(key), save.get_actor_transform(key))
    reopened.close()
    save.close()


def test_items_can_be_added_to_an_empty_turret_or_generator(temp_file_folder: Path):
    save = AsaSave(LARGE_SAVE)
    config = GameObjectReaderConfiguration(blueprint_name_filter=lambda n: n in TURRETS_AND_GENERATORS)
    structure: StructureWithInventory = next(
        s for s in StructureApi(save).get_all(config, bypass_inventory=False).values()
        if not s.object.has_property("CurrentItemCount") and s.inventory is not None)
    assert structure.item_count == 0

    added = []
    for _ in range(2):  # the first insert creates the count, the second replaces it
        item = ItemFactory.generate(save, AMMO, owner_inventory_uuid=structure.inventory.object.uuid)
        assert structure.add_item(item.object.uuid)
        added.append(item.object.uuid)

    reopened = _reopen(save, temp_file_folder, "filled_turret")
    reread = StructureWithInventory(structure.object.uuid, reopened)
    assert reread.object.get_property_value("CurrentItemCount") == 2
    assert reread.item_count == 2
    assert set(Inventory(reread.inventory_uuid, reopened).item_classes) == set(added)
    reopened.close()
    save.close()


def test_remove_at_location_removes_inventories_and_items():
    save = AsaSave(SMALL_SAVE)
    structure_api = StructureApi(save)
    container: StructureWithInventory = next(
        s for s in structure_api.get_all(bypass_inventory=False).values()
        if isinstance(s, StructureWithInventory) and s.item_count > 0 and s.location is not None)
    coords = container.location.as_map_coords(ArkMap.RAGNAROK)

    nearby = structure_api.get_at_location(ArkMap.RAGNAROK, coords, radius=0.01)
    contents = {}
    for key, structure in nearby.items():
        if isinstance(structure, StructureWithInventory) and structure.inventory is not None:
            contents[key] = [structure.inventory.object.uuid, *structure.inventory.item_classes]
    assert contents.get(container.object.uuid), "the container should hold items"

    removed = structure_api.remove_at_location(ArkMap.RAGNAROK, coords, radius=0.01)

    assert container.object.uuid in removed
    for key in removed:
        assert not save.is_in_db(key)
        for leftover in contents.get(key, []):
            assert not save.is_in_db(leftover), f"{leftover} of removed structure {key} is still in the save"
    save.close()


@pytest.mark.parametrize("force_bp", [True, False])
def test_generate_equipment_honours_force_bp(force_bp):
    save = AsaSave(SMALL_SAVE)
    equipment_api = EquipmentApi(save)
    for _ in range(5):
        item = equipment_api.generate_equipment(EquipmentApi.Classes.ARMOR, Classes.equipment.armor.flak.helmet,
                                                ArkEquipmentStat.ARMOR, 50, 100, force_bp=force_bp)
        assert item.is_bp == force_bp
    save.close()


def _unnamed_and_named_tames(save: AsaSave):
    tamed = list(DinoApi(save).get_all_tamed().values())
    unnamed = next(d for d in tamed if not d.object.has_property("TamedName"))
    named = next(d for d in tamed if d.object.has_property("TamedName"))
    return unnamed, named


@pytest.mark.parametrize("name", ["Rex Prime", "Ñandú über Zürich"])
def test_set_name_on_tames(name, temp_file_folder: Path):
    """Unnamed tames get a TamedName; named ones have theirs rewritten, also
    when the length changes or the name needs UTF-16."""
    save = AsaSave(LARGE_SAVE)
    unnamed, named = _unnamed_and_named_tames(save)
    other_props = {d.object.uuid: [p.name for p in d.object.properties if p.name != "TamedName"]
                   for d in (unnamed, named)}

    for dino in (unnamed, named):
        dino.set_name(name)
        assert dino.tamed_name == name

    reopened = _reopen(save, temp_file_folder, f"named_{abs(hash(name))}")
    for dino in (unnamed, named):
        obj = reopened.get_game_object_by_id(dino.object.uuid)
        assert obj.get_property_value("TamedName") == name
        assert [p.name for p in obj.properties if p.name != "TamedName"] == other_props[dino.object.uuid]
    reopened.close()
    save.close()


def test_item_count_is_recomputed_from_the_inventory(temp_file_folder: Path):
    """A drifted (here: negative) CurrentItemCount is set from the inventory's
    contents when items are added or removed, not adjusted by one."""
    save = AsaSave(LARGE_SAVE)
    anvils = GameObjectReaderConfiguration(
        blueprint_name_filter=lambda n: n is not None and "AnvilBench" in n)
    structure: StructureWithInventory = next(
        s for s in StructureApi(save).get_all(anvils, bypass_inventory=False).values()
        if isinstance(s, StructureWithInventory) and s.item_count < 0)
    visible = structure.count_items()
    assert visible >= 0

    item = ItemFactory.generate(save, AMMO, owner_inventory_uuid=structure.inventory.object.uuid)
    assert structure.add_item(item.object.uuid)
    assert structure.item_count == visible + 1

    reopened = _reopen(save, temp_file_folder, "recounted")
    reread = StructureWithInventory(structure.object.uuid, reopened)
    assert reread.object.get_property_value("CurrentItemCount") == visible + 1
    assert reread.count_items() == visible + 1

    reread.remove_item(item.object.uuid)
    assert reread.item_count == visible
    assert not reopened.is_in_db(item.object.uuid)
    reopened.close()
    save.close()


def test_count_items_matches_consistent_stored_counts():
    save = AsaSave(SMALL_SAVE)
    structures = [s for s in StructureApi(save).get_all(bypass_inventory=False).values()
                  if isinstance(s, StructureWithInventory) and s.inventory is not None]
    matching = sum(1 for s in structures if s.count_items() == s.item_count)
    # The stored counter drifts in a few structures; the definition must fit the rest.
    assert matching >= 0.9 * len(structures)
    save.close()
