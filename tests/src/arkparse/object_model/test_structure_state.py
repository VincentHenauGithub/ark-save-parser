"""What structures are doing: locks, power, looks, ammo, fuel, crops, names (AP-208)."""
import shutil
from collections import Counter
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from arkparse import AsaSave, Classes
from arkparse.api import StructureApi
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.object_model.structures import (Bed, CropPlot, DeathBag, Generator, Sign, Structure, StructureWithInventory, Turret, TurretRange, TurretTargets,
                                                     structure_class)
from arkparse.parsing.ark_property import ArkProperty

TEST_DATA = Path(__file__).parents[3] / "test_data"


def _object(name: str, **properties) -> ArkGameObject:
    obj = ArkGameObject(uuid=uuid4(), blueprint=f"/Game/Mod/{name}.{name}_C")
    obj.properties = [ArkProperty(key, "", 0, 0, value) for key, value in properties.items()]
    return obj


def _structure(name: str, cls=Structure, **properties):
    structure = cls.__new__(cls)
    structure.object = _object(name, **properties)
    return structure


@pytest.fixture(scope="module")
def structures(temp_file_folder: Path):
    path = temp_file_folder / "structure_state" / "Ragnarok_WP.ark"
    path.parent.mkdir()
    shutil.copy(TEST_DATA / "set_1" / "Ragnarok_WP" / path.name, path)
    save = AsaSave(path)
    yield StructureApi(save).get_all()
    save.close()


@pytest.mark.parametrize("name, properties, locked", [
    ("StorageBox_Huge", {"MyInventoryComponent": 1}, False),
    ("StorageBox_Huge", {"MyInventoryComponent": 1, "bIsLocked": True}, True),
    ("Door_Stone", {}, True),
    ("Door_Stone", {"bIsLocked": False}, False),
    ("BP_GarageDoor_Medium_Tek", {}, True),
    ("SM_AdobeGateDoor_BP", {}, True),
    ("Doorframe_Stone", {}, None),
    ("Ceiling_Doorway_Metal", {}, None),
    ("GateFrame_Stone", {}, None),
    ("Wall_Stone", {}, None),
])
def test_a_lock_that_is_left_out_is_at_its_default(name, properties, locked):
    assert _structure(name, **properties).is_locked is locked


def test_state_that_is_left_out():
    wall = _structure("Wall_Stone")
    assert (wall.is_powered, wall.is_activated, wall.is_pin_locked) == (False, False, False)
    assert (wall.skin, wall.colors, wall.placed_at) == (None, {}, None)


def test_plain_state_of_a_real_save(structures):
    found = list(structures.values())
    assert sum(s.is_powered for s in found) == 707
    assert sum(s.is_activated for s in found) == 1921
    assert sum(s.is_pin_locked for s in found) == 19
    assert sum(s.skin is not None for s in found) == 22838
    assert all(s.skin.startswith("/") for s in found if s.skin is not None)
    assert sum(len(s.colors) for s in found) == 687
    assert {region for s in found for region in s.colors} <= set(range(6))
    placed = [s.placed_at for s in found if s.placed_at is not None]
    assert len(placed) == 54492 and min(placed) > datetime(2023, 10, 1)


def test_locks_of_a_real_save(structures):
    """The save stores a lock only where it isn't at the default of the class."""
    stored = Counter((s.is_locked, "Door" in s.object.blueprint or "Gate" in s.object.blueprint)
                     for s in structures.values() if s.object.has_property("bIsLocked"))
    assert stored[(True, True)] == 0
    assert stored[(True, False)] == 2226


def test_turrets_that_leave_things_out():
    empty = _structure("StructureTurretBaseBP_Heavy", Turret)
    assert (empty.bullets, empty.range, empty.targets) == (0, TurretRange.HIGH, TurretTargets.SURVIVORS_AND_TAMED)
    plant = _structure("StructureTurretPlant", Turret, AISetting=3)
    assert (plant.bullets, plant.targets) == (None, TurretTargets.WILD)
    other = _structure("MyTurret", Turret, RangeSetting=7)
    assert (other.bullets, other.range, other.targets, other.warning_setting) == (None, 7, None, None)


def test_a_turret_of_a_mod_is_known_by_its_properties():
    assert issubclass(structure_class(_object("Zapper", NumBullets=5)), Turret)
    with_inventory = structure_class(_object("Zapper", NumBullets=5, MyInventoryComponent=1))
    assert issubclass(with_inventory, Turret) and issubclass(with_inventory, StructureWithInventory)
    assert structure_class(_object("Wall_Stone")) is Structure
    assert structure_class(_object("StorageBox_Huge", MyInventoryComponent=1)) is StructureWithInventory


def test_turrets_of_a_real_save(structures):
    turrets = [s for s in structures.values() if isinstance(s, Turret)]
    counted = [t for t in turrets if t.bullets is not None]
    assert len(counted) == 16
    for turret in counted:      # the number the turret keeps is what is in it
        assert turret.bullets == sum(item.quantity for item in turret.inventory.items.values())
    assert sorted(t.bullets for t in counted if t.bullets < 100) == [0, 16, 19, 51]
    plants = [t for t in turrets if "TurretPlant" in t.object.blueprint]
    assert len(plants) == 58 and all(t.bullets is None for t in plants)


GASOLINE = Classes.resources.Crafted.gasoline
ELEMENT = Classes.resources.Basic.element


def _generator(items=(), now=1000.0, **properties):
    generator = _structure("ElectricGenerator", Generator, **properties)
    generator.save = SimpleNamespace(save_context=SimpleNamespace(game_time=now))
    generator._inventory = SimpleNamespace(items={
        n: SimpleNamespace(object=SimpleNamespace(blueprint=blueprint), quantity=quantity)
        for n, (blueprint, quantity) in enumerate(items)})
    return generator


def test_how_long_a_generator_runs():
    running = {"bContainerActivated": True, "CurrentFuelTimeCache": 500.0, "LastCheckedFuelTime": 900.0}
    assert _generator([(GASOLINE, 2)], **running).seconds_left() == 500 + 7200 - 100
    assert _generator([(GASOLINE, 2)], **running).seconds_left(interval_multiplier=2) == 500 + 14400 - 100
    assert _generator([(ELEMENT, 1)], **running).seconds_left() == 500 + 64800 - 100
    assert _generator(**running).seconds_left() == 400                  # the last piece
    assert _generator(now=9000.0, **running).seconds_left() == 0        # out since the game last looked
    assert _generator([(GASOLINE, 1)], LastCheckedFuelTime=0.0).seconds_left() == 3600      # off: nothing burns
    assert _generator().seconds_left() == 0


def test_fuel_that_is_not_known():
    generator = _generator([("/Mod/Fuel.Fuel_C", 2)])
    assert generator.seconds_left() is None
    assert generator.seconds_left(burn_seconds={"/Mod/Fuel.Fuel_C": 60}) == 120


def test_generators_of_a_real_save(structures):
    generators = [s for s in structures.values() if isinstance(s, Generator)]
    assert Counter(g.get_short_name() for g in generators) == {"ElectricGenerator": 34, "StorageBox_TekGenerator": 13}
    assert sum(g.has_fuel for g in generators) == 35
    left = [g.seconds_left() for g in generators if g.is_activated]
    assert len([s for s in left if s is not None and s > 0]) > 25
    for generator in generators:
        if generator.burning_seconds:       # one piece at most, so the burn times hold
            assert generator.burning_seconds <= (64800 if "Tek" in generator.get_short_name() else 3600)


def test_crop_plots():
    empty = _structure("CropPlotLarge_SM", CropPlot, WaterAmount=600.0)
    assert (empty.crop, empty.phase, empty.water) == (None, None, 600.0)
    assert (empty.is_fertilized, empty.is_watered, empty.has_fruit, empty.greenhouse_pieces) == (False, False, False, 0)
    seed = SimpleNamespace(value="BlueprintGeneratedClass /Game/Seed.Seed_C")
    planted = _structure("CropPlotLarge_SM", CropPlot, PlantedCrop=seed)
    assert (planted.crop, planted.phase, planted.water) == ("/Game/Seed.Seed_C", "Seedling", None)


def test_crop_plots_of_a_real_save(structures):
    plots = [s for s in structures.values() if isinstance(s, CropPlot)]
    planted = [p for p in plots if p.crop is not None]
    assert (len(plots), len(planted)) == (278, 256)
    assert all("Seed" in p.crop for p in planted)
    phases = Counter(p.phase for p in planted)
    assert set(phases) <= {"Seedling", "Midling", "Growthling", "Fruiting"} and phases["Fruiting"] > 200
    assert all(p.water is not None for p in plots)
    assert sum(p.is_fertilized for p in plots) == 250


def test_signs_beds_and_death_bags_of_a_real_save(structures):
    found = list(structures.values())
    signs = [s for s in found if isinstance(s, Sign)]
    assert sum(s.text is not None for s in signs) == 30 and any(s.text is None for s in signs)

    beds = [s for s in found if isinstance(s, Bed)]
    assert len(beds) == 206     # 222 with a BedID, 16 of them teleporters
    assert not any("Teleporter" in b.object.blueprint for b in beds)
    assert sum(b.name is not None for b in beds) == 39
    assert {b.get_short_name() for b in beds if b.player_id is not None} == {"SleepingBag"}
    assert any(isinstance(b, StructureWithInventory) for b in beds)     # Tek beds
    assert any(not isinstance(b, StructureWithInventory) for b in beds)

    bags = [s for s in found if isinstance(s, DeathBag)]
    of_players = [b for b in bags if b.player_id is not None]
    assert len(of_players) == 16
    assert all(b.created_at < b.save.save_context.game_time for b in of_players)
