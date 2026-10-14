"""Putting dinos into cryopods, and exporting and importing them as cryopods.

The tests that write go against a copy of the Ragnarok save (taken with
``store_db``), which has tamed dinos both in the world and in cryopods.
"""
import os
import random
from pathlib import Path
from typing import List

import pytest

from arkparse import AsaSave
from arkparse.api.dino_api import DinoApi
from arkparse.object_model.cryopods import embedded_writer
from arkparse.object_model.cryopods.cryopod import Cryopod
from arkparse.object_model.dinos.tamed_dino import TamedDino
from arkparse.object_model.misc.inventory import Inventory
from arkparse.parsing import ArkBinaryParser


DINO_ID = frozenset({"DinoID1", "DinoID2"})


def _comparable(properties, left_out=frozenset()):
    # Object references are rewritten (by index inside a cryopod) and an array's
    # position holds its item type's name id, which differs between name tables.
    return [(p.name, p.position, str(p.value)) for p in properties
            if p.name not in left_out and p.name not in embedded_writer.UTC_TIMERS
            and p.type not in ("Object", "Array")]


def _associated_id(cryopod: Cryopod):
    return (cryopod.object.get_property_value("AssociatedDinoID1"),
            cryopod.object.get_property_value("AssociatedDinoID2"))


def test_wildcard_compression_round_trips():
    rng = random.Random(7)
    data = bytes(rng.choice([0, 0, 0, 1, 0x7F, 0xEF, 0xF0, 0xF1, 0xF5, 0xFE, 0xFF]) for _ in range(5000))
    data += bytes(40) + b"\xf0\xff"
    packed = ArkBinaryParser._wildcard_compress(data)
    assert ArkBinaryParser._wildcard_decompress_python(packed) == data
    assert ArkBinaryParser._wildcard_decompress(packed) == data
    assert ArkBinaryParser._wildcard_compress(bytes(40)) == b"\xfe\xfe\xfc", "runs of zeros should be packed"


def test_custom_item_data_writes_back_as_read(ragnarok_save: AsaSave):
    """Every cryopod's CustomItemData serializes to the exact bytes it was read from."""
    writer = embedded_writer.save_name_writer(ragnarok_save)
    checked = 0
    for uuid, obj in ragnarok_save.get_game_objects(DinoApi._cryopod_reader_config()).items():
        prop = obj.find_property("CustomItemDatas")
        if prop is None:
            continue
        raw = ragnarok_save.get_parser_for_game_object(uuid).byte_buffer
        element = raw[prop.name_position + 65:prop.name_position + len(prop.bytes)]
        if len(prop.value) != 1:
            continue
        assert prop.value[0].to_bytes(writer) == element, f"CustomItemData of {uuid} written back differently"
        checked += 1
    assert checked > 1000


@pytest.fixture(scope="module")
def writable_save(ragnarok_save: AsaSave, temp_file_folder: Path) -> AsaSave:
    copy = temp_file_folder / "cryopod_creation.db"
    ragnarok_save.store_db(copy)
    return AsaSave(path=copy)


@pytest.fixture(scope="module")
def api(writable_save: AsaSave) -> DinoApi:
    return DinoApi(writable_save)


def _world_dinos(api: DinoApi, with_items: bool = False) -> List[TamedDino]:
    return [d for d in api.get_all_tamed(include_cryopodded=False).values()
            if d.cryopod is None and (d.inventory is not None and len(d.inventory.items) > 0) == with_items]


@pytest.fixture(scope="module")
def container(api: DinoApi) -> Inventory:
    """An inventory that already holds cryopods (a vault, say)."""
    cryo = next(d for d in api.get_all_in_cryopod().values() if d.cryopod.owner_inv_uuid is not None)
    return Inventory(cryo.cryopod.owner_inv_uuid, api.save)


def test_world_dino_goes_into_a_cryopod(api: DinoApi, writable_save: AsaSave, container: Inventory, temp_file_folder: Path):
    dino = _world_dinos(api)[0]
    expected = _comparable(dino.object.properties, embedded_writer.DINO_PROPERTIES_LEFT_OUT)
    expected_status = _comparable(dino.stats.object.properties, embedded_writer.STATUS_PROPERTIES_LEFT_OUT)
    world_uuids = [dino.uuid, dino.stats.uuid]
    items_before = len(container.items)

    cryopod = api.cryopod_dino(dino, inventory=container)

    stored = temp_file_folder / "cryopod_created.db"
    writable_save.store_db(stored)
    reread = AsaSave(path=stored)
    pod = Cryopod(cryopod.uuid, reread)
    assert pod.dino is not None, "the dino should come back out of the cryopod"
    assert _comparable(pod.dino.object.properties) == expected
    assert _comparable(pod.dino.stats.object.properties) == expected_status
    assert pod.dino.stats.current_level == dino.stats.current_level
    assert pod.dino.id_ == dino.id_
    assert _associated_id(pod) == (dino.id_.id1, dino.id_.id2)
    status_ref = pod.dino.object.get_property_value("MyCharacterStatusComponent")
    assert status_ref is not None and status_ref.value == 1, "the dino refers to its status by index in the cryopod"

    assert not any(reread.is_in_db(u) for u in world_uuids), "the dino should have left the world"
    inventory = Inventory(container.uuid, reread)
    assert len(inventory.items) == items_before + 1 and cryopod.uuid in inventory.items
    assert pod.owner_inv_uuid == container.uuid
    assert reread.get_parser_for_game_object(cryopod.uuid).byte_buffer[-16:] == cryopod.uuid.bytes, \
        "a generated cryopod must end with its own UUID, not the template's"

    found = DinoApi(reread).get_all_in_cryopod()
    assert any(d.cryopod.uuid == cryopod.uuid for d in found.values())


def test_cryopod_keeps_the_mating_timer_in_utc(api: DinoApi):
    dino = _world_dinos(api)[0]
    game_time = api.save.save_context.game_time
    in_game = dino.object.get_property_value("NextAllowedMatingTime", 0.0)

    cryopod = Cryopod.from_dino(dino, remove_from_world=False)
    data = cryopod.object.get_property_value("CustomItemDatas")[0]
    utc_offset = data.doubles[6] - data.doubles[0]
    assert data.doubles[0] == pytest.approx(game_time)
    assert cryopod.dino.object.get_property_value("NextAllowedMatingTime") == pytest.approx(in_game + utc_offset)
    assert data.doubles[2] == pytest.approx(in_game + utc_offset)
    api.save.remove_obj_from_db(cryopod.uuid)


def test_dino_carrying_items_is_refused(api: DinoApi):
    dino = _world_dinos(api, with_items=True)[0]
    with pytest.raises(ValueError, match="cannot hold"):
        Cryopod.from_dino(dino)
    assert api.save.is_in_db(dino.uuid)


def test_cryopod_exports_and_imports(api: DinoApi, container: Inventory, temp_file_folder: Path):
    source = next(iter(api.get_all_in_cryopod().values()))
    path = temp_file_folder / "cryopod_export"
    api.export_as_cryopod(source, path)
    assert sorted(os.listdir(path)) == [f"cryo_{source.cryopod.uuid}.bin", f"cryo_{source.cryopod.uuid}_info.json",
                                        f"cryo_{source.cryopod.uuid}_n.json"]

    imported = api.import_cryopod(path, inventory=container, new_dino_id=False)
    assert imported.uuid != source.cryopod.uuid
    assert str(imported.object.get_property_value("ItemID")) != str(source.cryopod.object.get_property_value("ItemID"))
    assert imported.uuid in Inventory(container.uuid, api.save).items
    assert _comparable(imported.dino.object.properties) == _comparable(source.object.properties)
    assert imported.dino.id_ == source.id_


def test_imported_cryopod_dino_gets_a_new_identity(api: DinoApi, temp_file_folder: Path):
    """Like import_dino: importing twice must not give two dinos one identity."""
    dino = _world_dinos(api)[0]
    path = temp_file_folder / "world_dino_as_cryopod"
    api.export_as_cryopod(dino, path)
    assert api.save.is_in_db(dino.uuid), "exporting must leave the dino in the world"

    first, second = api.import_cryopod(path), api.import_cryopod(path)
    ids = {dino.id_, first.dino.id_, second.dino.id_}
    assert len(ids) == 3
    assert len({dino.uuid, first.dino.uuid, second.dino.uuid}) == 3
    assert _associated_id(first) == (first.dino.id_.id1, first.dino.id_.id2)
    assert _comparable(first.dino.object.properties, DINO_ID) == \
        _comparable(dino.object.properties, embedded_writer.DINO_PROPERTIES_LEFT_OUT | DINO_ID)
    assert _comparable(first.dino.stats.object.properties) == \
        _comparable(dino.stats.object.properties, embedded_writer.STATUS_PROPERTIES_LEFT_OUT)


def test_exported_world_dino_imports_into_a_cryopod(api: DinoApi, container: Inventory, temp_file_folder: Path):
    dino = _world_dinos(api)[0]
    expected = _comparable(dino.object.properties, embedded_writer.DINO_PROPERTIES_LEFT_OUT | DINO_ID)
    path = temp_file_folder / "world_dino_export"
    dino.store_binary(path)

    cryopod = api.import_dino_as_cryopod(path, inventory=container)
    assert cryopod.uuid in Inventory(container.uuid, api.save).items
    # import_dino gives the dino a new DinoID; the cryopod follows it.
    assert _comparable(cryopod.dino.object.properties, DINO_ID) == expected
    assert _associated_id(cryopod) == (cryopod.dino.id_.id1, cryopod.dino.id_.id2)
