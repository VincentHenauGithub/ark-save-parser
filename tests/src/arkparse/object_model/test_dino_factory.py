"""Generating dinos from their blueprint class.

The tests write to a copy of the small Ragnarok save (taken with ``store_db``);
the round trip through the save file is checked on a stored copy of that.
"""
import random
from pathlib import Path
from typing import Dict
from uuid import UUID

import pytest

from arkparse import AsaSave
from arkparse.api.dino_api import DinoApi
from arkparse.classes import Classes
from arkparse.enums import ArkStat
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.object_model.dinos.dino import Dino
from arkparse.object_model.dinos.dino_factory import (
    FULL_STATS, WILD_LEVELED_STATS, DinoFactory, DinoSpecies, build_wild_dino)
from arkparse.object_model.dinos.tamed_dino import TamedDino
from arkparse.object_model.misc.dino_owner import DinoOwner
from arkparse.parsing import ArkBinaryParser
from arkparse.parsing.struct.actor_transform import ActorTransform
from arkparse.parsing.struct.ark_vector import ArkVector

RAPTOR = Classes.dinos.raptor
LOCATION = ActorTransform(vector=ArkVector(x=1000.0, y=-2000.0, z=300.0))


def _owner() -> DinoOwner:
    owner = DinoOwner()
    owner.set_tribe(1234567890, "Test Tribe")
    return owner


@pytest.fixture(scope="module")
def api(rag_limited: AsaSave, temp_file_folder: Path) -> DinoApi:
    copy = temp_file_folder / "dino_generation.db"
    rag_limited.store_db(copy)
    return DinoApi(AsaSave(path=copy))


@pytest.fixture(scope="module")
def wild(api: DinoApi) -> Dict[UUID, Dino]:
    return api.get_all_wild()


def _reloaded(api: DinoApi, temp_file_folder: Path, name: str) -> DinoApi:
    path = temp_file_folder / name
    api.save.store_db(path)
    return DinoApi(AsaSave(path=path))


def test_species_table_matches_the_save(wild: Dict[UUID, Dino]):
    """The status component, wild team and taming affinity the table gives each
    species are the ones its wild dinos have."""
    checked = 0
    for dino in wild.values():
        species = DinoFactory.species_of(dino.object.blueprint)
        if species is None:
            continue
        assert (species.status_component, species.status_component_name) == \
            (dino.stats.object.blueprint, dino.stats.object.names[0]), dino.object.blueprint
        required = dino.object.get_property_value("RequiredTameAffinity")
        # Some wild dinos have none: those spawned untameable (bForceDisablingTaming),
        # and the hibernated ants, Meganeura and salmon of set_2.
        if species.tame_affinity is not None and required is not None \
                and not dino.object.get_property_value("bIsBaby", False):
            assert species.required_tame_affinity(dino.stats.base_level) == pytest.approx(required, abs=0.01)
        checked += 1
    assert checked > 100


def test_properties_are_written_as_the_game_writes_them(api: DinoApi, wild: Dict[UUID, Dino]):
    """Rebuilding a real wild dino gives the same bytes for every property both have."""
    save = api.save
    # Timers are written as the current game time, the rest as the dino has them.
    timers = {"LastTameConsumedFoodTime", "LastEggSpawnChanceTime",
              "LastTimeUpdatedCharacterStatusComponent", "OriginalCreationTime"}
    compared = 0
    for dino in list(wild.values())[:200]:
        if dino.object.get_property_value("bIsBaby", False):
            continue
        species = DinoSpecies.of(dino)
        points = {stat: dino.stats.base_stat_points.get_stat(stat) for stat in ArkStat}
        location = save.get_actor_transform(dino.object.uuid)
        status_uuid = UUID(dino.object.get_property_value("MyCharacterStatusComponent").value)
        dino_binary, status_binary = build_wild_dino(
            save, dino.object.blueprint, species, dino.object.uuid, status_uuid, location, points,
            dino.is_female, dino.get_color_set_indices(), dino.id_)

        for original, binary in ((dino.object, dino_binary), (dino.stats.object, status_binary)):
            obj = ArkGameObject(uuid=original.uuid, blueprint=original.blueprint,
                                binary_reader=ArkBinaryParser(binary, save.save_context))
            real = save.get_parser_for_game_object(original.uuid).byte_buffer
            real_props = {(p.name, p.position): real[p.name_position:p.name_position + len(p.bytes)]
                          for p in original.properties}
            for prop in obj.properties:
                key = (prop.name, prop.position)
                if prop.name in timers or prop.name == "CurrentStatusValues" or key not in real_props:
                    continue
                assert binary[prop.name_position:prop.name_position + len(prop.bytes)] == real_props[key], \
                    f"{prop.name}[{prop.position}] of {original.blueprint} written differently"
                compared += 1
    assert compared > 1000


def test_generated_wild_dino(api: DinoApi, temp_file_folder: Path):
    dino = api.generate_dino(RAPTOR, LOCATION, level=30, is_female=True, colors=[1, 2, 0, 4, 5, 6])

    assert type(dino) is Dino
    assert dino.uuid in api.get_all_wild()

    read = _reloaded(api, temp_file_folder, "generated_wild.db").get_all_wild()[dino.uuid]
    assert read.object.blueprint == RAPTOR
    assert read.stats.object.blueprint == DinoFactory.species_of(RAPTOR).status_component
    assert read.stats.base_level == read.stats.current_level == 30
    assert sum(read.stats.base_stat_points.get_stat(s) for s in WILD_LEVELED_STATS) == 29
    assert read.is_female
    assert read.get_color_set_indices() == [1, 2, 0, 4, 5, 6]
    assert read.id_ == dino.id_
    assert (read.location.x, read.location.y, read.location.z) == (1000.0, -2000.0, 300.0)
    assert read.object.names[0] == read.stats.object.names[1], "the status component names its dino"
    for stat in FULL_STATS:
        assert read.stats.object.get_property_value("CurrentStatusValues", position=stat.value) > 1e20


def test_generated_tamed_dino(api: DinoApi, temp_file_folder: Path):
    points = {ArkStat.HEALTH: 10, ArkStat.MELEE_DAMAGE: 20, ArkStat.MOVEMENT_SPEED: 5}
    dino = api.generate_dino(Classes.dinos.rex, LOCATION, owner=_owner(), name="Generated",
                             stat_points=points, is_female=False)

    assert type(dino) is TamedDino
    assert dino.uuid in api.get_all_tamed(include_cryopodded=False)

    read = _reloaded(api, temp_file_folder, "generated_tamed.db").get_all_tamed(include_cryopodded=False)[dino.uuid]
    assert read.tamed_name == "Generated"
    assert read.owner.target_team == 1234567890
    assert read.stats.base_level == 36
    assert {stat: read.stats.base_stat_points.get_stat(stat) for stat in points} == points
    assert not read.is_female


def test_generated_tamed_dino_with_tamed_points(api: DinoApi, temp_file_folder: Path):
    tamed = {ArkStat.HEALTH: 255, ArkStat.FOOD: 40}
    dino = api.generate_dino(Classes.dinos.rex, LOCATION, owner=_owner(), name="Guard",
                             stat_points={ArkStat.HEALTH: 9}, tamed_points=tamed)

    read = _reloaded(api, temp_file_folder, "generated_tamed_points.db").get_all_tamed(include_cryopodded=False)[dino.uuid]
    assert read.stats.base_level == 10
    assert {stat: read.stats.added_stat_points.get_stat(stat) for stat in tamed} == tamed
    assert read.stats.object.get_property_value("ExtraCharacterLevel") == 295


def test_tamed_points_need_an_owner(api: DinoApi):
    with pytest.raises(ValueError, match="Only a tamed dino"):
        api.generate_dino(RAPTOR, LOCATION, level=5, tamed_points={ArkStat.HEALTH: 3})


def test_generated_dino_can_be_cryopodded(api: DinoApi):
    dino = api.generate_dino(RAPTOR, LOCATION, level=10, owner=_owner())
    cryopod = api.cryopod_dino(dino)
    assert cryopod.dino is not None and cryopod.dino.object.blueprint == RAPTOR


def test_wild_levels_are_spread_over_the_wild_stats():
    points = DinoFactory.wild_stat_points(151, random.Random(1))
    assert sum(points.values()) == 150
    assert set(points) == set(WILD_LEVELED_STATS)


@pytest.mark.parametrize("kwargs, message", [
    ({"level": 10, "stat_points": {ArkStat.HEALTH: 3}}, "doesn't match"),
    ({"name": "Wild"}, "Only a tamed dino"),
    ({"colors": [1] * 7}, "six color ids"),
    ({"level": 0}, "at least 1"),
])
def test_invalid_requests_are_refused(api: DinoApi, kwargs, message):
    with pytest.raises(ValueError, match=message):
        DinoFactory.generate(api.save, RAPTOR, LOCATION, **kwargs)


def test_unknown_species_needs_its_species_data(api: DinoApi, wild: Dict[UUID, Dino]):
    unknown = "/Game/Mods/Nowhere/Nothing_Character_BP.Nothing_Character_BP_C"
    with pytest.raises(ValueError, match="DinoSpecies.of"):
        DinoFactory.generate(api.save, unknown, LOCATION)

    template = next(iter(wild.values()))
    dino = DinoFactory.generate(api.save, unknown, LOCATION, species=DinoSpecies.of(template))
    assert dino.stats.object.blueprint == template.stats.object.blueprint
