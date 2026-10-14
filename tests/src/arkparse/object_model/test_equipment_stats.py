"""Equipment stats read from internal stat values, checked against what the game shows."""
import pytest

from arkparse.classes.equipment import Armor as ArmorBps, Weapons
from arkparse.enums import ArkEquipmentStat
from arkparse.object_model.equipment import Armor, Weapon


class _Item:
    """The parts of an ArkGameObject the equipment models read."""

    def __init__(self, blueprint: str, stats: dict):
        self.blueprint = blueprint
        self._stats = stats

    def get_property_value(self, name, default=None, position=None):
        if name == "ItemStatValues":
            return self._stats.get(position, default)
        return default


def _stats(**values):
    return {getattr(ArkEquipmentStat, name).value: value for name, value in values.items()}


@pytest.mark.parametrize("blueprint, stats, armor, durability", [
    # In-game values from a single-player Ragnarok save.
    (ArmorBps.cursed_tek.gloves, _stats(ARMOR=3947, DURABILITY=3947), 286.6, 462),
    (ArmorBps.tek.pants, _stats(ARMOR=2316, DURABILITY=2316), 242.5, 395),
])
def test_tek_armor(blueprint, stats, armor, durability):
    item = Armor.from_object(_Item(blueprint, stats))
    assert item.armor == armor
    assert int(item.durability) == durability


def test_tek_spear_scales_like_a_normal_weapon():
    item = Weapon.from_object(_Item(Weapons.advanced.tek_spear, _stats(DAMAGE=2267, DURABILITY=2266)))
    assert item.damage == 122.7
    assert int(item.durability) == 219


def test_tek_armor_shown_value_round_trips():
    # The armor is kept to one decimal, so the internal value only comes back
    # to within a few points; what the game shows comes back exactly.
    item = Armor.from_object(_Item(ArmorBps.tek.shirt, _stats(ARMOR=4605, DURABILITY=4605)))
    armor = item.get_actual_value(ArkEquipmentStat.ARMOR, item.get_internal_value(ArkEquipmentStat.ARMOR))
    durability = item.get_actual_value(ArkEquipmentStat.DURABILITY, item.get_internal_value(ArkEquipmentStat.DURABILITY))
    assert armor == item.armor
    assert int(durability) == int(item.durability)
