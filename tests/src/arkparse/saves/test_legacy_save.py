"""Saves from before ARK's UE5.5 update (save version 13).

Their header is 8 bytes shorter, their game objects use the older property
format (the `_legacy_parsing` reader) with a 1-byte field after the section,
and a new world leaves the day number out entirely.
"""
import copy
from collections import defaultdict
from pathlib import Path
from typing import Dict
from uuid import UUID, uuid4

import pytest

from arkparse import AsaSave
from arkparse.api import BaseApi, StructureApi
from arkparse.api.dino_api import DinoApi
from arkparse.classes import Classes
from arkparse.enums import ArkMap
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.object_model.misc.inventory_item import InventoryItem
from arkparse.object_model.misc.item_factory import ItemFactory
from arkparse.parsing import ArkBinaryParser
from arkparse.parsing._legacy_parsing.ark_property import ArkProperty as LegacyArkProperty
from arkparse.parsing._legacy_parsing.object_converter import convert_legacy_object
from arkparse.utils.import_file import ImportFile

LEGACY_SAVE = Path(__file__).parents[3] / "test_data" / "set_5" / "Aberration_WP" / "Aberration_WP.ark"

pytestmark = pytest.mark.skipif(not LEGACY_SAVE.exists(), reason=f"{LEGACY_SAVE} not available")


@pytest.fixture(scope="module")
def legacy_save() -> AsaSave:
    save = AsaSave(LEGACY_SAVE, map=ArkMap.ABERRATION)
    yield save
    save.close()


def test_header(legacy_save: AsaSave):
    ctx = legacy_save.save_context
    assert ctx.save_version == 13
    assert ctx.uses_legacy_object_format()
    assert ctx.map_name == "Aberration_WP"
    assert ctx.sections and ctx.names and ctx.actor_transforms


def test_every_object_parses(legacy_save: AsaSave):
    objects = legacy_save.get_game_objects()
    assert len(objects) == 6428
    assert legacy_save.faulty_objects == 0
    assert all(obj.parser_type is LegacyArkProperty for obj in objects.values())


def test_game_time_of_a_first_day(legacy_save: AsaSave):
    ctx = legacy_save.save_context
    assert ctx.current_day == 0
    assert 0 < ctx.current_time < 86400


def test_parsed_values_are_plausible(legacy_save: AsaSave):
    wild = DinoApi(legacy_save).get_all_wild()
    assert len(wild) == 648
    levels = [d.stats.current_level for d in wild.values()]
    assert 1 <= min(levels) and max(levels) <= 300
    for dino in list(wild.values())[:50]:
        coords = dino.location.as_map_coords(ArkMap.ABERRATION)
        assert 0 <= coords.lat <= 100 and 0 <= coords.long <= 100


def test_generating_from_templates_is_refused(legacy_save: AsaSave):
    with pytest.raises(NotImplementedError):
        ItemFactory.generate(legacy_save, Classes.resources.Basic.metal)


# Exporting objects from a version-13 save and importing them into a newer one

GLOVES = UUID("db146779-eb11-a74b-8c45-aaf1a6f8d890")  # a skin with CustomItemDatas


@pytest.fixture(scope="module")
def newer_save(rag_limited: AsaSave, temp_file_folder: Path) -> AsaSave:
    copy = temp_file_folder / "legacy_import_target.db"
    rag_limited.store_db(copy)
    save = AsaSave(path=copy)
    assert not save.save_context.uses_legacy_object_format()
    return save


def _simple_values(obj) -> Dict[str, list]:
    values = defaultdict(list)
    for prop in obj.properties:
        if isinstance(prop.value, (bool, int, float, str)):
            values[prop.name].append(prop.value)
    return values


def _export_gloves(legacy_save: AsaSave, path: Path) -> ImportFile:
    InventoryItem(uuid=GLOVES, save=legacy_save).store_binary(path, prefix="itm_")
    return ImportFile(str(path / f"itm_{GLOVES}.bin"))


def _import_item(file: ImportFile, save: AsaSave) -> InventoryItem:
    parser = file.parser_for(save)
    new_uuid = uuid4()
    parser.byte_buffer = parser.byte_buffer.replace(file.uuid.bytes, new_uuid.bytes)
    save.add_obj_to_db(new_uuid, parser.byte_buffer)
    return InventoryItem(uuid=new_uuid, save=save)


def test_every_object_converts_to_the_newer_format(legacy_save: AsaSave):
    """Each object, rewritten in the version-14 format, reads back with the same properties."""
    target = copy.copy(legacy_save.save_context)
    target.names = dict(legacy_save.save_context.names)
    target.save_version = 14
    ids = {name: name_id for name_id, name in target.names.items()}

    def encode(name: str) -> int:
        if name not in ids:
            ids[name] = max(target.names) + 1
            target.names[ids[name]] = name
        return ids[name]

    converted = 0
    for uuid, obj in legacy_save.get_game_objects().items():
        if "AnimSequence" in obj.blueprint:
            continue
        binary = legacy_save.get_parser_for_game_object(uuid).byte_buffer
        new_binary = convert_legacy_object(binary, legacy_save.save_context.names, encode)
        new_obj = ArkGameObject(uuid=uuid, blueprint=obj.blueprint, binary_reader=ArkBinaryParser(new_binary, target))
        assert [p.name for p in new_obj.properties] == [p.name for p in obj.properties] \
            or "CustomItemDatas" in {p.name for p in obj.properties}, f"{obj.blueprint} ({uuid})"
        assert _simple_values(new_obj) == _simple_values(obj), f"{obj.blueprint} ({uuid})"
        converted += 1
    assert converted > 6000


def test_export_records_the_save_version(legacy_save: AsaSave, temp_file_folder: Path):
    file = _export_gloves(legacy_save, temp_file_folder / "legacy_export_version")
    assert file.save_version == 13
    assert file.uses_legacy_object_format()


def test_legacy_item_imports_into_a_newer_save(legacy_save: AsaSave, newer_save: AsaSave, temp_file_folder: Path):
    file = _export_gloves(legacy_save, temp_file_folder / "legacy_export_item")
    item = _import_item(file, newer_save)
    source = InventoryItem(uuid=GLOVES, save=legacy_save)
    assert item.object.blueprint == source.object.blueprint
    assert _simple_values(item.object) == _simple_values(source.object)
    assert item.object.get_property_value("CustomItemDatas") is not None


def test_legacy_export_without_a_recorded_version_still_imports(legacy_save: AsaSave, newer_save: AsaSave,
                                                                 temp_file_folder: Path):
    """Exports made before the version was recorded: the format is told from the header."""
    path = temp_file_folder / "legacy_export_unversioned"
    _export_gloves(legacy_save, path)
    (path / f"itm_{GLOVES}_info.json").unlink()
    file = ImportFile(str(path / f"itm_{GLOVES}.bin"))
    assert file.save_version is None
    assert file.uses_legacy_object_format()
    assert _import_item(file, newer_save).object.blueprint == InventoryItem(uuid=GLOVES, save=legacy_save).object.blueprint


def test_newer_object_into_a_legacy_save_is_refused(legacy_save: AsaSave, newer_save: AsaSave, temp_file_folder: Path):
    path = temp_file_folder / "newer_export_item"
    item = ItemFactory.generate(newer_save, Classes.resources.Basic.metal)
    item.store_binary(path, prefix="itm_")
    file = ImportFile(str(path / f"itm_{item.uuid}.bin"))
    assert not file.uses_legacy_object_format()
    with pytest.raises(ValueError, match="can't be imported"):
        file.parser_for(legacy_save)


def test_legacy_base_imports_into_a_newer_save(legacy_save: AsaSave, newer_save: AsaSave, temp_file_folder: Path):
    owned = next(s for s in StructureApi(legacy_save).get_all().values()
                 if s.owner is not None and s.owner.tribe_id)
    base = BaseApi(legacy_save, ArkMap.ABERRATION).get_base_at(owned.location.as_map_coords(ArkMap.ABERRATION), radius=0.5)
    path = temp_file_folder / "legacy_export_base"
    base.store_binary(path)

    imported = BaseApi(newer_save, ArkMap.RAGNAROK).import_base(path)
    assert len(imported.structures) == len(base.structures)
    blueprints = sorted(s.object.blueprint for s in imported.structures.values())
    assert blueprints == sorted(s.object.blueprint for s in base.structures.values())
