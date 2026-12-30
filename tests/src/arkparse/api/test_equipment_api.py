import pytest
import random
from uuid import uuid4
from pathlib import Path
from arkparse.api import EquipmentApi
from arkparse.api.json_api import JsonApi
from arkparse.classes.equipment import Equipment
from arkparse import AsaSave
from arkparse.enums import ArkMap, ArkEquipmentStat
from arkparse.logging import ArkSaveLogger
from arkparse.object_model.equipment import Armor, Saddle, Weapon, Shield
from arkparse.object_model.misc.inventory_item import InventoryItem

def diff(v1, v2, delta_percentage):
    delta = abs(v1 * delta_percentage)
    return abs(v1 - v2) <= delta

def equipment_per_map():
    """ Fixture to provide the expected number of equipment for each map. """
    return {
        ArkMap.RAGNAROK: {
            "armor": 1906,
            "weapons": 1529,
            "saddles": 2181,
            "shields": 87
        },
        ArkMap.ABERRATION: {
            "armor": 1024,
            "weapons": 394,
            "saddles": 482,
            "shields": 27
        },
        ArkMap.EXTINCTION: {
            "armor": 4279,
            "weapons": 2669,
            "saddles": 3274,
            "shields": 80
        },
        ArkMap.ASTRAEOS: {
            "armor": 6120,
            "weapons": 3773,
            "saddles": 8151,
            "shields": 205
        },
        ArkMap.SCORCHED_EARTH: {
            "armor": 1594,
            "weapons": 818,
            "saddles": 1576,
            "shields": 33
        },
        ArkMap.THE_ISLAND: {
            "armor": 6143,
            "weapons": 3881,
            "saddles": 6687,
            "shields": 216
        },
        ArkMap.THE_CENTER: {
            "armor": 6480,
            "weapons": 3831,
            "saddles": 7526,
            "shields": 208
        },
        ArkMap.LOST_COLONY: {
            "armor": 2277,
            "weapons": 1675,
            "saddles": 1763,
            "shields": 68
        },
        ArkMap.VALGUERO: {
            "armor": 972,
            "weapons": 701,
            "saddles": 1398,
            "shields": 50
        },
        ArkMap.GENESIS: {
            "armor": 809,
            "weapons": 529,
            "saddles": 475,
            "shields": 34
        },
        ArkMap.DRAGONTOPIA: {  # the set_6 save; set_1 has 206 / 287 / 131 / 2
            "armor": 125,
            "weapons": 64,
            "saddles": 52,
            "shields": 0
        },
    }

@pytest.fixture(scope="session")
def eq_api(ragnarok_save):
    """
    Fixture to provide a EquipmentApi instance for the Ragnarok save.
    """
    resource = EquipmentApi(ragnarok_save)
    yield resource

def get_for_map(map_name: ArkMap, api: EquipmentApi):
    print(f"Testing equipment for map: {map_name}")

    # Maps without an explicit expectation fall back to "greater than zero"; an explicit
    # floor is used as given (a save may hold no shields at all).
    expected = equipment_per_map().get(map_name, {})
    floor = lambda kind: expected.get(kind, 1)

    armor = api.get_armor()
    print(f"Total Armor Items: {len(armor)}")
    assert len(armor) >= floor("armor"), "Unexpected number of armor items found"

    weapons = api.get_weapons()
    print(f"Total Weapon Items: {len(weapons)}")
    assert len(weapons) >= floor("weapons"), "Unexpected number of weapon items found."

    saddles = api.get_saddles()
    print(f"Total Saddle Items: {len(saddles)}")
    assert len(saddles) >= floor("saddles"), "Unexpected number of saddle items found."
    if len(saddles) > expected.get("saddles", 0):
        ArkSaveLogger.warning_log(f"Found more saddles than expected for map {map_name}. Expected: {expected.get('saddles', 0)}, Found: {len(saddles)}.")

    shields = api.get_shields()
    print(f"Total Shield Items: {len(shields)}")
    assert len(shields) >= floor("shields"), "Unexpected number of shield items found."

def test_parse_equipment(map_save):
    """
    Test to parse the current map's save file and check the equipment counts.
    """
    map_name, save = map_save
    get_for_map(map_name, EquipmentApi(save))

# Of the first save of each map: weapons that are also tools with the Tek railgun, saddles of the Mek and the Armadoggo.
_TOOL_WEAPONS_AND_GEAR_SADDLES = {
    ArkMap.RAGNAROK: (83, 7),
    ArkMap.ABERRATION: (93, 0),
    ArkMap.EXTINCTION: (246, 146),
    ArkMap.SCORCHED_EARTH: (61, 4),
    ArkMap.THE_CENTER: (313, 70),
    ArkMap.THE_ISLAND: (313, 38),
    ArkMap.ASTRAEOS: (322, 58),
    ArkMap.LOST_COLONY: (126, 3),
    ArkMap.VALGUERO: (49, 3),
    ArkMap.GENESIS: (23, 0),
    ArkMap.DEIMOS_MAP: (1, 2),
}

def test_tool_weapons_and_gear_saddles_are_given(map_save):
    map_name, save = map_save
    if map_name not in _TOOL_WEAPONS_AND_GEAR_SADDLES:
        pytest.skip(f"No counts for {map_name}")
    weapons = {Equipment.weapons.advanced.tek_sniper, *Equipment.misc.weapons}
    saddles = {Equipment.mek.shield, Equipment.mek.cannon, *Equipment.mek.extras, Equipment.arma_doggo_gear.armor}
    api = EquipmentApi(save)

    found = ([w for w in api.get_all(EquipmentApi.Classes.WEAPON).values() if w.object.blueprint in weapons],
             [s for s in api.get_all(EquipmentApi.Classes.SADDLE).values() if s.object.blueprint in saddles])

    assert (len(found[0]), len(found[1])) == _TOOL_WEAPONS_AND_GEAR_SADDLES[map_name]
    assert all(w.durability >= Weapon.get_default_dura(w.object.blueprint) and w.damage >= 100 for w in found[0])
    assert all(s.durability >= Saddle.get_default_dura(s.object.blueprint) for s in found[1])

# Of the first save of each map: what Armadoggos wear next to the saddle, and parts of BattleRigs.
_COMPANION_GEAR_AND_VEHICLE_PARTS = {
    ArkMap.RAGNAROK: (0, 26),
    ArkMap.ABERRATION: (1, 0),
    ArkMap.EXTINCTION: (160, 458),
    ArkMap.THE_CENTER: (40, 84),
    ArkMap.THE_ISLAND: (17, 12),
    ArkMap.ASTRAEOS: (21, 265),
    ArkMap.LOST_COLONY: (1, 0),
    ArkMap.VALGUERO: (2, 18),
}

def test_companion_gear_and_vehicle_parts_are_given(map_save):
    map_name, save = map_save
    if map_name not in _COMPANION_GEAR_AND_VEHICLE_PARTS:
        pytest.skip(f"No counts for {map_name}")
    api = EquipmentApi(save)

    gear, parts = api.get_companion_gear(), api.get_vehicle_parts()

    assert (len(gear), len(parts)) == _COMPANION_GEAR_AND_VEHICLE_PARTS[map_name]
    assert all(g.durability >= 40 for g in gear.values())
    assert all(100 <= p.durability <= 800 for p in parts.values() if p.durability is not None)
    turrets = api.get_vehicle_parts(minimum_damage=100)
    assert all("_Turret_" in p.object.blueprint and p.damage <= 500 for p in turrets.values())
    assert len(turrets) == sum("_Turret_" in p.object.blueprint for p in parts.values())
    for item in [*gear.values(), *parts.values()]:
        assert item.get_short_name() in str(item) and item.to_json_str()
        if item.object.has_property("ItemStatValues"):
            exported = JsonApi.primal_item_to_json_obj(item.object)
            stats = {"Armor", "Durability", "Damage", "HypothermalResistance", "RawGenericQuality", "RawArmor"} & exported.keys()
            assert {key: exported[key] for key in stats} == item.json_stats(item.object)

def test_an_inventory_item_can_be_read_as_equipment(ragnarok_save):
    api = EquipmentApi(ragnarok_save)
    for kind in (Weapon, Armor, Saddle, Shield):
        item = next(iter(api.get_all(kind).values()))
        again = kind.from_inventory_item(InventoryItem(item.object.uuid, ragnarok_save), ragnarok_save)
        assert type(again) is kind and again.to_json_str() == item.to_json_str()

def test_armor_generation_boundaries(eq_api: EquipmentApi):
    """
    Test the generation of armor items across different quality boundaries.
    """
    
    quality_boundaries = [0, 60]
    nr_of_tries = 50

    for _ in range(nr_of_tries):
        blueprint = random.choice(Equipment.armor.all_bps)
        item: Armor = eq_api.generate_equipment(EquipmentApi.Classes.ARMOR, blueprint, ArkEquipmentStat.ARMOR, min_value=quality_boundaries[0], max_value=quality_boundaries[1], from_rating=True, bp_chance=0.15)
        default_armor = Armor.get_default_armor(blueprint)
        default_dura = Armor.get_default_dura(blueprint)

        print(f"Generated Armor (bp:{'Yes' if item.is_bp else ' No'}): Quality: {item.quality}, Dura: {item.durability:.2f} ({Armor.get_internal_value(item, ArkEquipmentStat.DURABILITY)}), Armor: {item.armor:.2f} ({Armor.get_internal_value(item, ArkEquipmentStat.ARMOR)}) ({item.get_short_name()})")
        assert item.quality >= quality_boundaries[0] and item.quality <= quality_boundaries[1], "Generated armor quality is out of bounds."
        assert item.durability >= default_dura, "Generated armor durability is below the default value."
        assert item.armor >= default_armor, "Generated armor value is below the default value."

        # reparse item to ensure it is valid
        new_uuid = uuid4()
        eq_api.save.add_obj_to_db(new_uuid, item.binary.byte_buffer)
        item.reidentify(new_uuid)
        new_armor = Armor(new_uuid, eq_api.save)

        print(f"Reidentified Armor (bp:{'Yes' if item.is_bp else ' No'}): Quality: {new_armor.quality:.2f}, Dura: {new_armor.durability:.2f} ({Armor.get_internal_value(new_armor, ArkEquipmentStat.DURABILITY)}), Armor: {new_armor.armor:.2f} ({Armor.get_internal_value(new_armor, ArkEquipmentStat.ARMOR)}) ({new_armor.get_short_name()})")
        assert diff(new_armor.quality, item.quality, 0.1), "Reidentified armor quality does not match."
        assert diff(new_armor.durability, item.durability, 0.1), "Reidentified armor durability does not match."
        assert diff(new_armor.armor, item.armor, 0.1), "Reidentified armor value does not match."

    
def test_weapon_generation_boundaries(eq_api: EquipmentApi):
    """
    Test the generation of weapon items across different quality boundaries.
    """
    
    quality_boundaries = [0, 60]
    nr_of_tries = 50

    for _ in range(nr_of_tries):
        blueprint = random.choice(Equipment.weapons.all_bps)
        item: Weapon = eq_api.generate_equipment(EquipmentApi.Classes.WEAPON, blueprint, ArkEquipmentStat.DAMAGE, min_value=quality_boundaries[0], max_value=quality_boundaries[1], from_rating=True, bp_chance=0.15)
        default_damage = 100
        default_dura = Weapon.get_default_dura(blueprint)

        print(f"Generated Weapon (bp:{'Yes' if item.is_bp else ' No'}): Quality: {item.quality}, Dura: {item.durability:.2f} ({Weapon.get_internal_value(item, ArkEquipmentStat.DURABILITY)}), Damage: {item.damage:.2f} ({Weapon.get_internal_value(item, ArkEquipmentStat.DAMAGE)}) ({item.get_short_name()})")
        assert item.quality >= quality_boundaries[0] and item.quality <= quality_boundaries[1], "Generated weapon quality is out of bounds."
        assert item.durability >= default_dura, "Generated weapon durability is below the default value."
        assert item.damage >= default_damage, "Generated weapon damage is below the default value."

        # reparse item to ensure it is valid
        new_uuid = uuid4()
        eq_api.save.add_obj_to_db(new_uuid, item.binary.byte_buffer)
        item.reidentify(new_uuid)
        new_weapon = Weapon(new_uuid, eq_api.save)

        print(f"Reidentified Weapon (bp:{'Yes' if item.is_bp else ' No'}): Quality: {new_weapon.quality:.2f}, Dura: {new_weapon.durability:.2f} ({Weapon.get_internal_value(new_weapon, ArkEquipmentStat.DURABILITY)}), Damage: {new_weapon.damage:.2f} ({Weapon.get_internal_value(new_weapon, ArkEquipmentStat.DAMAGE)}) ({new_weapon.get_short_name()})")
        assert diff(new_weapon.quality, item.quality, 0.1), "Reidentified weapon quality does not match."
        assert diff(new_weapon.durability, item.durability, 0.1), "Reidentified weapon durability does not match."
        assert diff(new_weapon.damage, item.damage, 0.1), "Reidentified weapon damage does not match."


def test_saddle_generation_boundaries(eq_api: EquipmentApi):
    """
    Test the generation of saddle items across different quality boundaries.
    """
    
    quality_boundaries = [0, 60]
    nr_of_tries = 50

    for _ in range(nr_of_tries):
        blueprint = random.choice(Equipment.saddles.all_bps)
        item: Saddle = eq_api.generate_equipment(EquipmentApi.Classes.SADDLE, blueprint, ArkEquipmentStat.ARMOR, min_value=quality_boundaries[0], max_value=quality_boundaries[1], from_rating=True, bp_chance=0.15)
        default_armor = Saddle.get_default_armor(blueprint)
        default_dura = Saddle.get_default_dura(blueprint)

        print(f"Generated Saddle (bp:{'Yes' if item.is_bp else ' No'}): Quality: {item.quality}, Dura: {item.durability:.2f} ({Saddle.get_internal_value(item, ArkEquipmentStat.DURABILITY)}), Armor: {item.armor:.2f} ({Saddle.get_internal_value(item, ArkEquipmentStat.ARMOR)}) ({item.get_short_name()})")
        assert item.quality >= quality_boundaries[0] and item.quality <= quality_boundaries[1], "Generated saddle quality is out of bounds."
        assert item.durability >= default_dura, "Generated saddle durability is below the default value."
        assert item.armor >= default_armor, "Generated saddle armor is below the default value."

        # reparse item to ensure it is valid
        new_uuid = uuid4()
        eq_api.save.add_obj_to_db(new_uuid, item.binary.byte_buffer)
        item.reidentify(new_uuid)
        new_saddle = Saddle(new_uuid, eq_api.save)

        print(f"Reidentified Saddle (bp:{'Yes' if item.is_bp else ' No'}): Quality: {new_saddle.quality:.2f}, Dura: {new_saddle.durability:.2f} ({Saddle.get_internal_value(new_saddle, ArkEquipmentStat.DURABILITY)}), Armor: {new_saddle.armor:.2f} ({Saddle.get_internal_value(new_saddle, ArkEquipmentStat.ARMOR)}) ({new_saddle.get_short_name()})")
        assert diff(new_saddle.quality, item.quality, 0.1), "Reidentified saddle quality does not match."
        assert diff(new_saddle.durability, item.durability, 0.1), "Reidentified saddle durability does not match."
        assert diff(new_saddle.armor, item.armor, 0.1), "Reidentified saddle armor does not match."


def test_shield_generation_boundaries(eq_api: EquipmentApi):
    """
    Test the generation of shield items across different quality boundaries.
    """
    
    quality_boundaries = [0, 60]
    nr_of_tries = 50

    for _ in range(nr_of_tries):
        blueprint = random.choice(Equipment.shield.all_bps)
        item: Shield = eq_api.generate_equipment(EquipmentApi.Classes.SHIELD, blueprint, ArkEquipmentStat.DURABILITY, min_value=quality_boundaries[0], max_value=quality_boundaries[1], from_rating=True, bp_chance=0.15)
        default_dura = Shield.get_default_dura(blueprint)

        print(f"Generated Shield (bp:{'Yes' if item.is_bp else ' No'}): Quality: {item.quality}, Dura: {item.durability:.2f} ({Shield.get_internal_value(item, ArkEquipmentStat.DURABILITY)}) ({item.get_short_name()})")
        assert item.quality >= quality_boundaries[0] and item.quality <= quality_boundaries[1], "Generated shield quality is out of bounds."
        assert item.durability >= default_dura, "Generated shield durability is below the default value."

        # reparse item to ensure it is valid
        new_uuid = uuid4()
        eq_api.save.add_obj_to_db(new_uuid, item.binary.byte_buffer)
        item.reidentify(new_uuid)
        new_shield = Shield(new_uuid, eq_api.save)

        print(f"Reidentified Shield (bp:{'Yes' if item.is_bp else ' No'}): Quality: {new_shield.quality:.2f}, Dura: {new_shield.durability:.2f} ({Shield.get_internal_value(new_shield, ArkEquipmentStat.DURABILITY)}) ({new_shield.get_short_name()})")
        assert diff(new_shield.quality, item.quality, 0.1), "Reidentified shield quality does not match."
        assert diff(new_shield.durability, item.durability, 0.1), "Reidentified shield durability does not match."
