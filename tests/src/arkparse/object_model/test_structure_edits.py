from pathlib import Path

import pytest

from arkparse import AsaSave
from arkparse.api.structure_api import StructureApi
from arkparse.parsing.object_properties import property_editor, set_properties


@pytest.fixture(scope="module")
def save(rag_limited: AsaSave, temp_file_folder: Path) -> AsaSave:
    rag_limited.store_db(temp_file_folder / "structure_edits.db")
    return AsaSave(path=temp_file_folder / "structure_edits.db")


def test_set_max_health_adds_it_when_missing(save: AsaSave):
    uuid = next(iter(StructureApi(save).get_all()))
    editor = property_editor(save, save.get_parser_for_game_object(uuid).byte_buffer)
    editor.put("MaxHealth", None)
    editor.put("Health", None)
    save.modify_game_obj(uuid, editor.data)
    structure = StructureApi(save).get_by_id(uuid)
    assert structure.object.find_property("MaxHealth") is None
    structure.set_max_health(5_000_000)
    assert structure.max_health == 5_000_000

    read = StructureApi(save).get_by_id(uuid)
    assert read.max_health == 5_000_000
    assert read.current_health == 5_000_000


def test_set_properties_replaces_and_adds(save: AsaSave):
    structure = next(iter(StructureApi(save).get_all().values()))
    uuid = structure.object.uuid
    set_properties(save, uuid, BoxName="Vault 01", CurrentPinCode=1234, bContainerActivated=True, MaxHealth=10.0)
    set_properties(save, uuid, BoxName="Vault 02")

    obj = save.get_game_object_by_id(uuid)
    assert obj.get_property_value("BoxName") == "Vault 02"
    assert obj.get_property_value("CurrentPinCode") == 1234
    assert obj.get_property_value("bContainerActivated") is True
    assert obj.get_property_value("MaxHealth") == 10.0


def test_reidentify_gives_beds_a_new_bed_id(save: AsaSave):
    beds = [s for s in StructureApi(save).get_all().values() if s.object.get_property_value("BedID") is not None]
    if not beds:
        pytest.skip("no bed, sleeping bag or teleporter in this save")
    bed = beds[0]
    before = bed.object.get_property_value("BedID")
    bed.reidentify()
    bed.update_object()
    assert bed.object.get_property_value("BedID") != before
