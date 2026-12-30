"""Uploaded items are read as the same thing in a save would be. The cluster files of the test data hold no equipment, so items of a save stand in."""
from types import SimpleNamespace

import pytest

from arkparse.api import EquipmentApi
from arkparse.classes.equipment import Equipment
from arkparse.classes.items import VehicleParts
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.object_model.cluster_data.cluster_data_item import ClusterDataItem, ClusterDataItemType
from arkparse.object_model.equipment import Armor, CompanionGear, Saddle, Shield, VehiclePart, Weapon
from arkparse.parsing.ark_property import ArkProperty


def _uploaded(blueprint: str, properties=(), stats=None) -> ClusterDataItem:
    data = ArkGameObject()
    data.properties = [p for p in properties if p.name != "ItemArchetype"]
    data.properties += [ArkProperty("ItemStatValues", "UInt16", index, 0, value) for index, value in (stats or {}).items()]
    data.properties += [ArkProperty(name, "", 0, 0, value) for name, value in
                        {"Version": 7, "UploadTime": 1.0, "ItemArchetype": SimpleNamespace(value=f"BlueprintGeneratedClass {blueprint}")}.items()]
    return ClusterDataItem(data, 0)


@pytest.mark.parametrize("blueprint, kind, shown", [
    (Equipment.weapons.advanced.longneck, Weapon, {"durability": 140, "damage": 110}),
    (Equipment.armor.flak.shirt, Armor, {"durability": 240, "armor": 120}),
    (Equipment.saddles.rex, Saddle, {"durability": 200, "armor": 30}),
    (Equipment.shield.metal, Shield, {"durability": 2500}),
    (Equipment.arma_doggo_gear.extra_armor, CompanionGear, {"durability": 80, "armor": 30}),
    (VehicleParts.car_turret_minigun, VehiclePart, {"durability": 180, "damage": 102}),
])
def test_uploaded_equipment_has_the_stats_of_its_class(blueprint, kind, shown):
    uploaded = _uploaded(blueprint, stats={1: 1000, 2: 4000, 3: 1000})
    assert uploaded.item_type is ClusterDataItemType.EQUIPMENT and type(uploaded.item) is kind
    assert {field: round(getattr(uploaded.item, field), 1) for field in shown} == shown
    assert uploaded.to_json_obj()["Blueprint"] == blueprint and uploaded.to_json_str()


@pytest.mark.parametrize("blueprint", [
    "/Game/LostColony/CoreBlueprints/Items/PrimalItemArmor_Glider_Thrall.PrimalItemArmor_Glider_Thrall_C",
    "/Game/Packs/Wasteland/CoreBlueprints/ItemTraits/Items/PrimalItem_ItemTrait_Armor_Mobile.PrimalItem_ItemTrait_Armor_Mobile_C",
    "/SomeMod/PrimalItemArmor_SomeSaddle.PrimalItemArmor_SomeSaddle_C",
])
def test_an_uploaded_item_of_no_known_kind_is_an_other_item(blueprint):
    uploaded = _uploaded(blueprint)
    assert uploaded.item_type is ClusterDataItemType.OTHER and uploaded.item.blueprint == blueprint
    assert uploaded.to_json_str()


def test_uploaded_equipment_shows_the_same_as_in_the_save(ragnarok_save):
    for kind in (Weapon, Armor, Saddle, Shield):
        item = max(EquipmentApi(ragnarok_save).get_all(kind).values(), key=lambda i: i.durability)
        assert _uploaded(item.object.blueprint, item.object.properties).item.durability == item.durability > 0
