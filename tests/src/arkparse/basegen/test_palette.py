from pathlib import Path

import pytest

from arkparse import AsaSave
from arkparse.api import BaseApi
from arkparse.basegen import Category
from arkparse.basegen.palette import TemplateStore, find_signs, harvest, sign_text
from arkparse.basegen.sockets import class_key
from arkparse.enums import ArkMap
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.utils import ImportFile

BASES = Path(__file__).parents[3] / "test_data" / "bases"
MIXED_6 = BASES / "mixed_6"
LOOTHOUSE = BASES / "loothouse"


def test_harvest_one_template_per_class(rag_limited: AsaSave, temp_file_folder: Path):
    rag_limited.store_db(temp_file_folder / "palette.db")
    save = AsaSave(path=temp_file_folder / "palette.db")
    base = BaseApi(save, ArkMap.RAGNAROK).import_base(MIXED_6)

    # The imported base stands in for a palette spot, its keystone for the sign.
    out = temp_file_folder / "templates"
    report = harvest(save, out, radius=6000, marker=base.keystone)

    expected = {class_key(s.object.blueprint) for u, s in base.structures.items() if u != base.keystone.object.uuid}
    assert expected <= set(report.templates)
    assert report.marker == base.keystone.object.uuid

    store = TemplateStore(out)
    assert set(store.classes()) == set(report.templates)
    assert store.missing(expected) == []
    assert store.missing(["Wall_Wood_C"]) == ["Wall_Wood"]

    # A turret template carries its inventory and reads back without the save.
    turret = next(c for c in store.classes() if store.info(c)["category"] == Category.TURRET.value)
    info = store.info(turret)
    folder = store.path(turret)
    assert info["inventory"] and (folder / f"inv_{info['inventory']}.bin").exists()
    obj = ArkGameObject(uuid=None, binary_reader=ImportFile(str(folder / f"str_{info['uuid']}.bin")).standalone_parser())
    assert class_key(obj.blueprint) == turret
    assert info["seen"] >= 1


def test_harvest_without_a_sign_says_so(rag_limited: AsaSave):
    with pytest.raises(ValueError, match="No sign"):
        harvest(rag_limited, Path("unused"), text="definitely-not-on-any-sign")


def test_harvest_finds_the_sign_by_its_text(rag_limited: AsaSave, temp_file_folder: Path):
    rag_limited.store_db(temp_file_folder / "palette_sign.db")
    save = AsaSave(path=temp_file_folder / "palette_sign.db")
    BaseApi(save, ArkMap.RAGNAROK).import_base(LOOTHOUSE)

    signs = find_signs(save, "NOW GO away")
    assert [sign_text(s) for s in signs] == ["now go away"]
    # Many signs say "no ..."; harvesting by an ambiguous text refuses to guess.
    with pytest.raises(ValueError, match="signs with"):
        harvest(save, temp_file_folder / "unused", text="no ")

    report = harvest(save, temp_file_folder / "loot_templates", radius=2000, text="now go away")
    assert report.marker == signs[0].object.uuid
    # The other signs are pieces like any other: one template for the class.
    assert "Sign_Wall_Metal" in report.templates and report.seen["Sign_Wall_Metal"] >= 10


def test_from_save_matches_the_export(rag_limited: AsaSave, temp_file_folder: Path):
    from arkparse.basegen import EdgeKind, read_export
    from arkparse.basegen.corpus import from_save
    rag_limited.store_db(temp_file_folder / "from_save.db")
    save = AsaSave(path=temp_file_folder / "from_save.db")
    before = {u for b in from_save(save) for u in b.pieces}
    imported = BaseApi(save, ArkMap.RAGNAROK).import_base(MIXED_6)

    found = [b for b in from_save(save) if imported.keystone.object.uuid in b.pieces]
    assert len(found) == 1
    base = found[0]
    export = read_export(MIXED_6)
    # The imported structures, and nothing that was already in the save.
    assert set(base.pieces) == set(imported.structures)
    assert not set(base.pieces) & before
    for kind in (EdgeKind.LINKED, EdgeKind.SUPPORT, EdgeKind.POWER):
        assert len(base.edges_of(kind)) == len(export.edges_of(kind)), kind


def test_template_chain_takes_the_first_store_that_has_a_class(tmp_path):
    import json
    from arkparse.basegen.palette import TemplateChain, TEMPLATE_FILE
    for store, classes in (("palette", ["Wall_Metal"]), ("exports", ["Wall_Metal", "Floor_Tek"])):
        for cls in classes:
            (tmp_path / store / cls).mkdir(parents=True)
            (tmp_path / store / cls / TEMPLATE_FILE).write_text(json.dumps({"class": cls, "from": store}))
    chain = TemplateChain([TemplateStore(tmp_path / "palette"), TemplateStore(tmp_path / "exports")])
    assert chain.info("Wall_Metal_C")["from"] == "palette"
    assert chain.info("Floor_Tek_C")["from"] == "exports"
    assert chain.missing(["Floor_Tek_C", "Ceiling_Tek_C"]) == ["Ceiling_Tek"]
    assert chain.classes() == ["Floor_Tek", "Wall_Metal"]
