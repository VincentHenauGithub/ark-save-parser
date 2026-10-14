"""Taming wild dinos.

The tests write to a copy of the Ragnarok save (taken with ``store_db``) and
check the result as read back from a stored copy of that.
"""
from pathlib import Path
from typing import Dict
from uuid import UUID

import pytest

from arkparse import AsaSave
from arkparse.api.dino_api import DinoApi
from arkparse.object_model.dinos.dino import Dino, WILD_ONLY_PROPERTIES
from arkparse.object_model.dinos.tamed_baby import TamedBaby
from arkparse.object_model.dinos.tamed_dino import TamedDino
from arkparse.object_model.misc.dino_owner import DinoOwner


TRIBE_ID = 1234567890
TRIBE_NAME = "Test Tribe"


def _owner() -> DinoOwner:
    owner = DinoOwner()
    owner.set_tribe(TRIBE_ID, TRIBE_NAME)
    return owner


@pytest.fixture(scope="module")
def api(ragnarok_save: AsaSave, temp_file_folder: Path) -> DinoApi:
    copy = temp_file_folder / "taming.db"
    ragnarok_save.store_db(copy)
    return DinoApi(AsaSave(path=copy))


@pytest.fixture(scope="module")
def wild(api: DinoApi) -> Dict[UUID, Dino]:
    return api.get_all_wild()


def _reloaded(api: DinoApi, temp_file_folder: Path, name: str) -> DinoApi:
    path = temp_file_folder / name
    api.save.store_db(path)
    return DinoApi(AsaSave(path=path))


def test_tame_wild_dino(api: DinoApi, wild: Dict[UUID, Dino], temp_file_folder: Path):
    dino = next(d for d in wild.values() if not d.object.get_property_value("bIsBaby", False))
    level, colors, id_ = dino.stats.current_level, dino.get_color_set_indices(), dino.id_

    tamed = api.tame(dino, _owner(), name="Tamed", server_name="Test Server")
    assert type(tamed) is TamedDino
    assert tamed.uuid in api.get_all_tamed(include_cryopodded=False)
    assert tamed.uuid not in api.get_all_wild()

    reloaded = _reloaded(api, temp_file_folder, "taming_adult.db")
    assert dino.uuid not in reloaded.get_all_wild()
    read = reloaded.get_all_tamed(include_cryopodded=False)[dino.uuid]
    assert type(read) is TamedDino
    assert read.tamed_name == "Tamed"
    assert read.owning_team == TRIBE_ID
    assert read.owner.tamer_tribe_id == TRIBE_ID
    assert read.owner.tribe == TRIBE_NAME and read.owner.tamer_string == TRIBE_NAME
    assert read.object.get_property_value("TamedOnServerName") == "Test Server"
    assert read.object.get_property_value("TamedAggressionLevel") == 0
    assert read.id_ == id_ and read.stats.current_level == level and read.get_color_set_indices() == colors
    assert read.stats.object.get_property_value("bAllowLevelUps") is True
    assert read.stats.object.get_property_value("bReplicateGlobalStatusValues") is True


def test_tame_wild_baby_drops_its_herd(api: DinoApi, wild: Dict[UUID, Dino], temp_file_folder: Path):
    baby = next(d for d in wild.values()
                if d.object.get_property_value("bIsBaby", False) and d.object.has_property("WildFollowingParentRef"))

    tamed = api.tame(baby, _owner())
    assert type(tamed) is TamedBaby

    read = _reloaded(api, temp_file_folder, "taming_baby.db").get_all_tamed(include_cryopodded=False)[baby.uuid]
    assert type(read) is TamedBaby
    assert read.owning_team == TRIBE_ID
    assert not {p.name for p in read.object.properties} & WILD_ONLY_PROPERTIES
    assert not read.object.has_property("TamedOnServerName"), "an empty server name is left out, as the game does"


def test_tame_refuses_tamed_dino(api: DinoApi):
    tamed = next(iter(api.get_all_tamed(include_cryopodded=False).values()))
    with pytest.raises(ValueError, match="already tamed"):
        api.tame(tamed, _owner())
