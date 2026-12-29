"""Equipment stats read from internal stat values, checked against what the game shows."""
import pytest

from arkparse.classes.equipment import Armor as ArmorBps, Saddles as SaddleBps, Weapons
from arkparse.enums import ArkEquipmentStat
from arkparse.object_model.equipment import Armor, Saddle, Weapon
from arkparse.object_model.equipment.__equipment_with_armor import EquipmentWithArmor
from arkparse.object_model.equipment.__equipment_with_durability import EquipmentWithDurability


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


def test_a_tek_railgun_scales_like_a_tek_rifle():
    # Base and scale from the game's files; the raw values are of an item in the Valguero test save.
    item = Weapon.from_object(_Item(Weapons.advanced.tek_sniper, _stats(DAMAGE=18289, DURABILITY=26271)))
    assert item.damage == 154.9
    assert int(item.durability) == 605


@pytest.mark.parametrize("blueprint, armor, durability", [
    (SaddleBps.mek_shield, 20, 5000),
    (SaddleBps.mek_transformer, 25, 100),
    (SaddleBps.doggo, 25, 100),
])
def test_plain_gear_saddles_show_the_defaults_of_their_class(blueprint, armor, durability):
    item = Saddle.from_object(_Item(blueprint, {}))
    assert (item.armor, item.durability) == (armor, durability)


def test_tek_armor_shown_value_round_trips():
    # The armor is kept to one decimal, so the internal value only comes back
    # to within a few points; what the game shows comes back exactly.
    item = Armor.from_object(_Item(ArmorBps.tek.shirt, _stats(ARMOR=4605, DURABILITY=4605)))
    armor = item.get_actual_value(ArkEquipmentStat.ARMOR, item.get_internal_value(ArkEquipmentStat.ARMOR))
    durability = item.get_actual_value(ArkEquipmentStat.DURABILITY, item.get_internal_value(ArkEquipmentStat.DURABILITY))
    assert armor == item.armor
    assert int(durability) == int(item.durability)


@pytest.mark.parametrize("blueprint, armor, durability, cold, heat", [
    # A plain item (every raw stat 0) shows its class's own values, as read from the game (DevKit, 2026-12-22).
    (ArmorBps.fur.helmet, 40, 120, 52, -25),
    (ArmorBps.flak.shirt, 100, 120, 15, -7),
])
def test_a_plain_item_shows_the_defaults_of_its_class(blueprint, armor, durability, cold, heat):
    item = Armor.from_object(_Item(blueprint, {}))
    assert (item.armor, item.durability) == (armor, durability)
    assert (item.hypothermal_insulation, item.hyperthermal_insulation) == (cold, heat)
    assert all(item.get_internal_value(stat) == 0 for stat in item.get_implemented_stats())


def test_a_wide_saddle_gains_armor_at_half_the_rate():
    half = Saddle.from_object(_Item(SaddleBps.stego, _stats(ARMOR=5000)))
    full = Saddle.from_object(_Item(SaddleBps.rex, _stats(ARMOR=5000)))
    assert (half.armor, full.armor) == (37.5, 50)


def test_every_known_class_reads_the_games_own_base():
    from arkparse.object_model.equipment.__game_stats import _table
    for blueprint, row in _table().items():
        if row.get("1", [0])[0]:
            assert EquipmentWithArmor.get_default_armor(blueprint) == row["1"][0], blueprint
        if row.get("2", [0])[0]:
            assert EquipmentWithDurability.get_default_dura(blueprint) == row["2"][0], blueprint
