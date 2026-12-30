"""Taming effectiveness, transfers, structures on dinos, skins and crafting skill of items."""
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from arkparse import AsaSave
from arkparse.api import DinoApi, EquipmentApi, StructureApi
from arkparse.enums import ArkStat
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.object_model.dinos import TamedDino
from arkparse.object_model.equipment import Weapon
from arkparse.object_model.structures import Structure
from arkparse.parsing.ark_property import ArkProperty
from arkparse.parsing.struct.object_reference import ObjectReference

RAGNAROK = Path(__file__).parents[3] / "test_data" / "set_1" / "Ragnarok_WP" / "Ragnarok_WP.ark"


def _made_up(kind, **properties):
    thing = kind.__new__(kind)
    thing.object = ArkGameObject(uuid=uuid4(), blueprint="/Game/Thing.Thing_C")
    thing.object.properties = [ArkProperty(name, "", 0, 0, value) for name, value in properties.items()]
    return thing


def _reference(kind, value):
    reference = ObjectReference()
    reference.type, reference.value = kind, value
    return reference


@pytest.fixture(scope="module")
def ragnarok():
    if not RAGNAROK.is_file():
        pytest.skip("Ragnarok_WP.ark is not available")
    save = AsaSave(RAGNAROK, read_only=True)
    yield save
    save.close()


@pytest.fixture(scope="module")
def dinos(ragnarok):
    return DinoApi(ragnarok).get_all_tamed()


@pytest.mark.parametrize("status, effectiveness", [({}, 1), ({"TamedIneffectivenessModifier": 0.25}, 0.8)])
def test_taming_effectiveness(status, effectiveness):
    dino = _made_up(TamedDino)
    dino.stats = SimpleNamespace(object=_made_up(TamedDino, **status).object)
    assert dino.taming_effectiveness == effectiveness


def test_no_status_no_effectiveness():
    dino = _made_up(TamedDino)
    dino.stats = None
    assert dino.taming_effectiveness is None


def test_nothing_saved():
    assert _made_up(TamedDino).downloaded_at is None
    assert _made_up(Structure).saddle_dino_uuid is None
    assert _made_up(Weapon).skin is None and _made_up(Weapon).crafted_skill_bonus == 0


def test_only_a_reference_to_an_object_is_a_dino():
    dino = uuid4()
    assert _made_up(Structure, SaddleDino=_reference(ObjectReference.TYPE_UUID, str(dino))).saddle_dino_uuid == dino
    assert _made_up(Structure, SaddleDino=_reference(ObjectReference.TYPE_PATH, "Bronto_C_1")).saddle_dino_uuid is None


def test_effectiveness_explains_the_melee_of_tames(dinos):
    """Most species: 5 % per point, +7 % for the tame, then up to x1.176 by effectiveness."""
    fits = 0
    for dino in dinos.values():
        status = dino.stats.object if dino.stats is not None else None
        melee = status.get_property_value("CurrentStatusValues", position=ArkStat.MELEE_DAMAGE.value) if status is not None else None
        loss = status.get_property_value("TamedIneffectivenessModifier", 0.0) if status is not None else 0.0
        if melee is None or loss < 0.01 or dino.percentage_imprinted:
            continue
        points = dino.stats.get(ArkStat.MELEE_DAMAGE, mutated=True)      # the base points with the mutated ones
        fits += abs((1 + melee) / (1.07 + points * 0.05) - (1 + 0.176 * dino.taming_effectiveness)) < 2e-4
    assert fits > 50


def test_dinos_from_other_servers(ragnarok, dinos):
    arrived = [d for d in dinos.values() if d.downloaded_at is not None]
    assert arrived and all(d.get_uploaded_from_server_name() is not None for d in arrived)      # some servers have no name
    assert all(d.downloaded_at <= ragnarok.save_context.game_time for d in arrived if not d.is_cryopodded)


def test_structures_on_dinos(ragnarok, dinos):
    built = [s for s in StructureApi(ragnarok).get_all().values() if s.saddle_dino_uuid is not None]
    assert built
    assert all(isinstance(s.saddle_dino_uuid, UUID) and s.saddle_dino_uuid in dinos for s in built)
    assert all(s.owner.tribe_id == dinos[s.saddle_dino_uuid].owner.target_team for s in built)


def test_items(ragnarok):
    api = EquipmentApi(ragnarok)
    items = [i for kind in (api.Classes.WEAPON, api.Classes.SADDLE, api.Classes.ARMOR) for i in api.get_all(kind).values()]
    skins = {i.skin for i in items} - {None}
    assert skins and all(skin.startswith("/") and skin.endswith("_C") for skin in skins)
    made = [i for i in items if i.crafted_skill_bonus]
    assert made and all(0 < i.crafted_skill_bonus <= 1 and i.is_crafted() for i in made)
