from collections import OrderedDict
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from arkparse import AsaSave
from arkparse.api import BaseApi
from arkparse.basegen import EdgeKind, Piece, read_export
from arkparse.basegen.corpus import _uuids, _wireless, from_save
from arkparse.basegen.emit import emit, templates_from_exports
from arkparse.basegen.linker import derive_links, score_links
from arkparse.basegen.palette import TemplateStore, harvest_classes
from arkparse.enums import ArkMap
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.parsing.property_editor import PropertyEditor
from arkparse.utils import ImportFile

BASES = Path(__file__).parents[3] / "test_data" / "bases"
MIXED_6 = BASES / "mixed_6"


_contexts = {}


def _editor(path: Path):
    f = ImportFile(str(path))
    parser = f.standalone_parser()
    _contexts[f.uuid] = parser.save_context
    obj = ArkGameObject(uuid=f.uuid, binary_reader=parser)
    names = parser.save_context.names
    ids = {n: i for i, n in names.items()}

    def encode(name):
        # Like a save's name table: names the object didn't use yet are added.
        if name not in ids:
            ids[name] = max(names) + 1
            names[ids[name]] = name
        return ids[name]
    return f, obj, PropertyEditor(f.bytes, obj.properties[0].name_position, names.get, encode)


def test_property_spans_match_the_parser():
    for path in MIXED_6.glob("str_*.bin"):
        _, obj, ed = _editor(path)
        assert [s.name for s in ed.spans()] == [p.name for p in obj.properties]


def test_link_properties_rebuild_byte_for_byte():
    checked = 0
    for path in MIXED_6.glob("str_*.bin"):
        f, obj, ed = _editor(path)
        for s in ed.spans():
            original = f.bytes[s.start:s.end]
            if s.name in ("LinkedStructures", "StructuresPlacedOnFloor"):
                built = ed.object_array(s.name, _uuids(obj.get_array_property_value(s.name)))
            elif s.name == "PlacedOnFloorStructure":
                built = ed.object_property(s.name, _uuids(obj.get_property_value(s.name))[0])
            elif s.name == "WirelessExchangeRefs":
                channels = OrderedDict()
                for channel, direction, uuids in _wireless(obj):
                    channels.setdefault(channel, [[], []])[0 if direction == "WirelessSources" else 1] = uuids
                built = ed.wireless_refs({c: (v[0], v[1]) for c, v in channels.items()})
            else:
                continue
            assert built == original, s.name
            checked += 1
    assert checked > 100


def test_put_and_remove_keep_the_object_readable():
    from arkparse.saves.save_connection import object_parser
    path = next(p for p in MIXED_6.glob("str_*.bin") if _editor(p)[1].has_property("LinkedStructures"))
    f, obj, ed = _editor(path)
    a, b = uuid4(), uuid4()
    ed.put("LinkedStructures", ed.object_array("LinkedStructures", [a, b]))
    ed.put("PlacedOnFloorStructure", ed.object_property("PlacedOnFloorStructure", a))
    ed.put("WirelessExchangeRefs", ed.wireless_refs({"Power": ([b], [])}))
    # The editor's name table (with the names it added) reads the result.
    again = ArkGameObject(uuid=f.uuid, binary_reader=object_parser(ed.data, _contexts[f.uuid]))
    assert _uuids(again.get_array_property_value("LinkedStructures")) == [a, b]
    assert _uuids(again.get_property_value("PlacedOnFloorStructure")) == [a]
    assert [(c, d, u) for c, d, u in _wireless(again)] == [("Power", "WirelessSources", [b]), ("Power", "WirelessConsumers", [])]
    ed.put("LinkedStructures", None)
    assert ed.find("LinkedStructures") is None
    # The rest of the object is untouched.
    assert [s.name for s in ed.spans()] == [p.name for p in again.properties if p.name != "LinkedStructures"]


@pytest.fixture(scope="module")
def rebuilt(rag_limited: AsaSave, temp_file_folder: Path):
    """mixed_6 rebuilt from its pieces' classes and places only, emitted into a copy of
    the test save and exported again."""
    rag_limited.store_db(temp_file_folder / "emit.db")
    save = AsaSave(path=temp_file_folder / "emit.db")
    store = templates_from_exports(BASES, temp_file_folder / "emit_templates")
    original = read_export(MIXED_6)
    new = {u: uuid4() for u in original.pieces}
    pieces = {new[u]: Piece(new[u], p.blueprint, p.transform) for u, p in original.pieces.items()}
    edges = derive_links(pieces)
    report = emit(save, pieces, edges, store, keystone=new[original.keystone])
    out = temp_file_folder / "emit_rebuilt"
    report.base.store_binary(out)
    return original, new, pieces, edges, report, out


def test_emit_creates_every_piece_without_outside_references(rebuilt):
    original, new, pieces, edges, report, _ = rebuilt
    assert report.missing_templates == []
    assert report.dangling == {}
    assert set(report.base.structures) == set(pieces)
    assert report.base.keystone.object.uuid == new[original.keystone]
    for uuid, structure in report.base.structures.items():
        assert structure.location.x == pytest.approx(pieces[uuid].transform.x)
        assert structure.location.yaw == pytest.approx(pieces[uuid].transform.yaw)


def test_emitted_links_are_exactly_the_derived_ones(rebuilt):
    _, _, pieces, edges, _, out = rebuilt
    back = read_export(out)
    for kind in (EdgeKind.LINKED, EdgeKind.SUPPORT, EdgeKind.POWER):
        score = score_links(back.pieces, back.edges, edges, kind)
        assert score.false_positive == 0 and score.false_negative == 0, score
    assert all(e.both_ends for e in back.edges)


def test_emitted_base_imports_like_any_export(rebuilt, rag_limited: AsaSave, temp_file_folder: Path):
    _, _, pieces, edges, _, out = rebuilt
    rag_limited.store_db(temp_file_folder / "emit_import.db")
    save = AsaSave(path=temp_file_folder / "emit_import.db")
    imported = BaseApi(save, ArkMap.RAGNAROK).import_base(out)
    assert len(imported.structures) == len(pieces)
    found = next(b for b in from_save(save) if imported.keystone.object.uuid in b.pieces)
    assert len(found.edges_of(EdgeKind.LINKED)) == len([e for e in edges if e.kind is EdgeKind.LINKED])
    assert len(found.edges_of(EdgeKind.POWER)) == len([e for e in edges if e.kind is EdgeKind.POWER])


def test_empty_inventories_get_ammo_and_fuel(rag_limited: AsaSave, temp_file_folder: Path):
    from arkparse.object_model.structures import StructureWithInventory
    rag_limited.store_db(temp_file_folder / "emit_fill.db")
    save = AsaSave(path=temp_file_folder / "emit_fill.db")
    store = templates_from_exports(BASES, temp_file_folder / "emit_fill_templates")
    original = read_export(MIXED_6)
    new = {u: uuid4() for u in original.pieces}
    pieces = {new[u]: Piece(new[u], p.blueprint, p.transform) for u, p in original.pieces.items()}
    base = emit(save, pieces, derive_links(pieces), store, keystone=new[original.keystone]).base
    holders = [s for s in base.structures.values() if isinstance(s, StructureWithInventory) and s.inventory is not None
               and ("Turret" in s.object.blueprint or "Generator" in s.object.blueprint)]
    assert holders and all(len(s.inventory.items) == 0 for s in holders)  # templates' contents aren't cloned

    assert base.set_turret_ammo(save, bullets_in_auto=300, bullets_in_heavy=300, shards_in_tek=300) > 0
    assert base.set_fuel_in_generators(save, nr_of_element=5, nr_of_gasoline=50) > 0
    for s in holders:
        assert len(s.inventory.items) > 0, s.object.blueprint
        for item in s.inventory.items.values():
            owner = item.object.get_property_value("OwnerInventory")
            assert UUID(str(owner.value)) == s.inventory.object.uuid

    # Whatever state the templates were in, the base works when the save loads.
    now = save.save_context.game_time
    assert base.switch_on(save) >= len(holders)
    for s in holders:
        get = save.get_game_object_by_id(s.object.uuid).get_property_value
        assert get("bContainerActivated") is True, s.object.blueprint
        assert all((get(k) or 0) <= now for k in ("LastFireTime", "LastLongReloadStartTime", "LastCheckedFuelTime"))
        if "Turret" in s.object.blueprint:
            assert get("NumBullets") == 300 and get("AISetting") is None and get("RangeSetting") is None
        else:
            assert get("bHasFuel") is True


def test_a_copy_of_a_filled_storage_box_is_empty(temp_file_folder: Path):
    """What a dedicated storage box holds is on the box itself, so it would come along with the template."""
    import shutil
    from arkparse.api import StructureApi
    from arkparse.basegen.emit import BOX_CONTENT_PROPERTIES
    from arkparse.basegen.sockets import class_key
    from arkparse.object_model.stackables import DedicatedStorageStack
    source = Path(__file__).parents[3] / "test_data" / "set_1" / "DeimosMap_WP" / "DeimosMap_WP.ark"
    if not source.is_file():
        pytest.skip("the save with dedicated storage boxes is not available")
    path = temp_file_folder / "emit_boxes.ark"
    shutil.copy2(source, path)
    save = AsaSave(path=path)
    filled = [s for s in StructureApi(save).get_all().values() if DedicatedStorageStack.held_amount(s.object) > 0
              and DedicatedStorageStack.held_class(s.object)]
    kinds = {s.object.blueprint: s for s in filled}
    assert kinds
    # A store of the filled boxes only, whichever box the harvest would have picked.
    others = {s.object.uuid for s in filled}
    folder = temp_file_folder / "emit_box_templates"
    harvest_classes(save, folder, [class_key(b) for b in kinds], keep=lambda s: s.object.uuid in others)
    store = TemplateStore(folder)
    pieces = {}
    for blueprint, box in kinds.items():
        uuid = uuid4()
        pieces[uuid] = Piece(uuid, blueprint, box.location)
        data = next(store.path(blueprint).glob("str_*.bin"))
        assert ArkGameObject(uuid=uuid, binary_reader=ImportFile(str(data)).standalone_parser()).has_property("ResourceCount")
    report = emit(save, pieces, [], store)
    assert report.missing_templates == [] and set(report.base.structures) == set(pieces)
    for uuid in pieces:
        made = save.get_game_object_by_id(uuid)
        assert not any(made.has_property(name) for name in BOX_CONTENT_PROPERTIES)
        assert made.has_property("MyInventoryComponent")


def test_import_turned_to_a_heading(rag_limited: AsaSave, temp_file_folder: Path):
    import math
    from arkparse.basegen import Quat
    from arkparse.parsing.struct.actor_transform import ActorTransform
    rag_limited.store_db(temp_file_folder / "turn.db")
    save = AsaSave(path=temp_file_folder / "turn.db")
    original = read_export(MIXED_6)
    target = ActorTransform()
    target.x, target.y, target.z = 1000.0, 2000.0, 300.0
    base = BaseApi(save, ArkMap.RAGNAROK).import_base(MIXED_6, target, yaw=37.0)

    keystone = base.keystone.location
    assert (keystone.x, keystone.y, keystone.z) == pytest.approx((1000.0, 2000.0, 300.0))
    assert Quat.of(keystone).yaw == pytest.approx(37.0, abs=1e-4)
    # The shape is kept: every piece sits where it did relative to the keystone, turned the same.
    from arkparse.basegen.sockets import Relation

    def relative(pos, rot, k_pos, k_rot):
        r = Relation.between(k_pos, k_rot, pos, rot)
        return tuple(round(c, 1) for c in r.offset) + (round(r.rotation.yaw, 1), round(r.rotation.tilt, 1))

    k0 = original.pieces[original.keystone]
    before = sorted((p.class_name,) + relative(p.position, p.rotation, k0.position, k0.rotation)
                    for p in original.pieces.values())
    k_pos, k_rot = (keystone.x, keystone.y, keystone.z), Quat.of(keystone)
    after = sorted((s.object.blueprint.rsplit(".", 1)[-1],) + relative((s.location.x, s.location.y, s.location.z),
                                                                       Quat.of(s.location), k_pos, k_rot)
                   for s in base.structures.values())
    assert after == before
