"""The hibernation store (arkparse.saves.hibernation): building pieces the game took
out of the world are read from GameModeCustomBytes, show up through the regular
APIs next to the game table objects, and are refused by everything that edits.

Runs on the two Dragontopia saves: set_6 (2026-12-13) holds a large store with
painted signs, set_1 (2026-12-11) a small one with pieces whose tribe changed
while they were hibernated. The Ragnarok save of set_2 (2025-07) holds a version
10 store of wild dinos."""
import struct
from pathlib import Path
from uuid import UUID

import pytest

from arkparse import AsaSave
from arkparse.api.player_api import PlayerApi
from arkparse.enums import ArkMap
from arkparse.api.structure_api import StructureApi
from arkparse.object_model.bases.base import Base
from arkparse.object_model.structures.structure import Structure
from arkparse.parsing import GameObjectReaderConfiguration
from arkparse.player.mission_leaderboard import MissionLeaderboards
from arkparse.saves.hibernation import HIBERNATION_MAGIC, HibernationStore

TEST_DATA = Path(__file__).resolve().parents[4] / "tests" / "test_data"
LATEST = TEST_DATA / "set_6" / "Dragontopia_WP" / "Dragontopia_WP.ark"
EARLIER = TEST_DATA / "set_1" / "Dragontopia_WP" / "Dragontopia_WP.ark"
NO_STORE = TEST_DATA / "set_1" / "Ragnarok_WP" / "Ragnarok_WP.ark"
VERSION_10 = TEST_DATA / "set_2" / "Ragnarok_WP" / "Ragnarok_WP.ark"


def _open(path: Path) -> AsaSave:
    if not path.exists():
        pytest.skip(f"{path} is not in test_data")
    return AsaSave(path)


@pytest.fixture(scope="module")
def latest() -> AsaSave:
    return _open(LATEST)


@pytest.fixture(scope="module")
def earlier() -> AsaSave:
    return _open(EARLIER)


@pytest.fixture(scope="module")
def latest_structures(latest):
    return StructureApi(latest).get_all()


@pytest.fixture(scope="module")
def hibernated_structures(latest, latest_structures):
    return {u: s for u, s in latest_structures.items() if s.is_hibernated}


# --------------------------------------------------------------------------- #
# Reading the store                                                            #
# --------------------------------------------------------------------------- #
def test_latest_store_is_read_entirely(latest):
    store = latest.get_hibernation_store(strict=True)
    assert store.found and store.is_complete, store.error_summary()
    assert store.version == 15
    assert store.expected_count == len(store) == 2885
    assert store.read_error is None and not store.object_errors and not store.property_errors


def test_painted_signs_keep_their_painting(latest):
    """A painted sign is followed by its painting component in the same record."""
    painted = [h for h in latest.get_hibernation_store().objects.values() if h.subobjects]
    assert len(painted) == 16
    for hibernated in painted:
        assert "Sign_" in hibernated.blueprint
        assert len(hibernated.subobjects) == 1
        painting = hibernated.subobjects[0]
        assert painting.uuid != hibernated.uuid
        assert {p.name for p in painting.properties} == {"PaintingRevisionMap", "UniquePaintingIdMap"}
        assert hibernated.object.has_property("PaintingComponent")


def test_painting_components_are_objects_of_their_own(latest):
    store = latest.get_hibernation_store()
    painted = [h for h in store.objects.values() if h.subobjects]
    for hibernated in painted:
        assert hibernated.components == [hibernated.subobjects[0].uuid]
        component = store.components[hibernated.components[0]]
        assert component.owner == hibernated.uuid
        assert latest.get_game_object_by_id(component.uuid) is component.object
        assert hibernated.object.get_property_value("PaintingComponent").value == str(component.uuid)


# --------------------------------------------------------------------------- #
# A version 10 store (wild dinos)                                              #
# --------------------------------------------------------------------------- #
@pytest.fixture(scope="module")
def version_10() -> AsaSave:
    return _open(VERSION_10)


def test_version_10_store_is_read_entirely(version_10):
    store = version_10.get_hibernation_store(strict=True)
    assert store.version == 10 and store.is_complete, store.error_summary()
    assert store.class_flags == []  # version 10 has no per-class flags
    assert len(store) == 6150 and len(store.compact) == 10457
    assert len(store) + len(store.compact) == store.expected_count == 16607
    assert all(h.summary is None for h in store.objects.values())


def test_version_10_dinos_have_their_status_component(version_10):
    store = version_10.get_hibernation_store()
    for hibernated in store.objects.values():
        assert "/Dinos/" in hibernated.blueprint
        status = hibernated.object.get_property_value("MyCharacterStatusComponent")
        assert status.value in {str(u) for u in hibernated.components}
        assert store.components[UUID(status.value)].owner == hibernated.uuid


def test_version_10_compact_records_are_dinos_with_a_location(version_10):
    store = version_10.get_hibernation_store()
    for record in store.compact:
        assert "/Dinos/" in record.blueprint
        assert record.location.x != 0 and record.location.y != 0
        assert len(record.raw) in (51, 76)


def test_version_10_dinos_through_the_dino_api(version_10):
    from arkparse.api.dino_api import DinoApi
    dinos = [d for d in DinoApi(version_10).get_all_wild().values() if d.is_hibernated]
    assert len(dinos) == 6150
    assert all(d.stats.current_level >= 1 for d in dinos)


def test_hibernated_objects_are_not_in_the_game_table(latest):
    store = latest.get_hibernation_store()
    assert not [u for u in store.objects if latest.is_in_db(u)]


def test_hibernated_objects_match_their_summary(latest):
    for hibernated in latest.get_hibernation_store().objects.values():
        obj, summary = hibernated.object, hibernated.summary
        assert obj.is_hibernated and obj.uuid == hibernated.uuid
        assert obj.blueprint == hibernated.blueprint
        assert obj.get_property_value("StructureID", summary.structure_id) == summary.structure_id
        assert obj.get_property_value("TargetingTeam", summary.targeting_team) == summary.targeting_team
        assert hibernated.location is not None and obj.location is hibernated.location


def test_earlier_store_reports_the_pieces_whose_tribe_changed(earlier):
    """17 pieces still carry their old TargetingTeam (a tribe the save no longer
    has); the summary has the tribe they belong to now. They are kept and reported."""
    store = earlier.get_hibernation_store()
    assert store.found and len(store) == store.expected_count == 107
    assert not store.object_errors and store.read_error is None
    assert len(store.property_errors) == 17
    assert all(len(e) == 1 and e[0].startswith("TargetingTeam") for e in store.property_errors.values())
    tribes = {t.tribe_id for t in PlayerApi(earlier).tribes}
    changed = [h for h in store.objects.values()
               if h.object.get_property_value("TargetingTeam") not in (None, h.summary.targeting_team)]
    assert len(changed) == 17
    for hibernated in changed:
        assert hibernated.summary.targeting_team in tribes
        assert hibernated.object.get_property_value("TargetingTeam") not in tribes
    unowned = [h for h in store.objects.values() if not h.object.has_property("TargetingTeam")]
    assert unowned and all(h.summary.targeting_team == 0 for h in unowned)


def test_strict_raises_on_an_incomplete_store(earlier):
    from arkparse.saves.hibernation import HibernationFormatError
    with pytest.raises(HibernationFormatError):
        earlier.get_hibernation_store(strict=True)


def test_a_save_without_store():
    save = _open(NO_STORE)
    store = save.get_hibernation_store(strict=True)
    assert not store.found and store.is_complete and len(store) == 0
    assert save.get_hibernated_objects() == {}


def test_find_ignores_a_magic_number_that_is_not_a_store():
    magic = struct.pack("<I", HIBERNATION_MAGIC)
    assert HibernationStore.find(b"\x00" * 16 + magic + struct.pack("<ii", 3, 2000) + b"xx") is None
    data = b"\x00" * 12 + struct.pack("<i", 15) + magic + struct.pack("<ii", 1, 6) + b"/Game"
    assert HibernationStore.find(data) == 16


# --------------------------------------------------------------------------- #
# The objects through the regular APIs                                         #
# --------------------------------------------------------------------------- #
def test_get_game_objects_includes_them_unless_asked_not_to(latest):
    store = latest.get_hibernation_store()
    blueprints = {h.blueprint for h in store.objects.values()}
    config = GameObjectReaderConfiguration(blueprint_name_filter=lambda bp: bp in blueprints)
    with_hibernated = latest.get_game_objects(config)
    assert set(store.objects) <= set(with_hibernated)

    config = GameObjectReaderConfiguration(blueprint_name_filter=lambda bp: bp in blueprints)
    config.include_hibernated = False
    without = latest.get_game_objects(config)
    assert not set(store.objects) & set(without)
    assert len(with_hibernated) - len(without) == len(store)


def test_lookup_by_uuid(latest):
    obj_uuid, hibernated = next(iter(latest.get_hibernation_store().objects.items()))
    assert latest.is_hibernated(obj_uuid)
    assert latest.get_game_object_by_id(obj_uuid) is hibernated.object
    assert latest.save_context.get_actor_transform(obj_uuid) is hibernated.location
    assert not latest.is_hibernated(UUID(int=1))


def test_structure_api_returns_every_hibernated_piece(latest, latest_structures, hibernated_structures):
    store = latest.get_hibernation_store()
    assert set(hibernated_structures) == set(store.objects)
    assert len(latest_structures) - len(hibernated_structures) > 1000  # the game table pieces are still there
    for structure in hibernated_structures.values():
        assert isinstance(structure, Structure)
        assert structure.location is not None
        assert structure.id_ == store.objects[structure.object.uuid].summary.structure_id


def test_hibernated_pieces_have_their_owner(latest, hibernated_structures):
    by_tribe = {}
    for structure in hibernated_structures.values():
        by_tribe.setdefault(structure.owner.tribe_id, []).append(structure)
    biggest = max(by_tribe, key=lambda t: len(by_tribe[t]))
    assert biggest == 1598493306 and len(by_tribe[biggest]) == 1370
    owned = StructureApi(latest).get_owned_by(owner_tribe_id=biggest)
    assert {u for u, s in owned.items() if s.is_hibernated} == {s.object.uuid for s in by_tribe[biggest]}


def test_linked_structures_resolve_to_uuids(latest, hibernated_structures, latest_structures):
    """Links between hibernated pieces are UUIDs of the store; references to pieces
    that are no longer in the save (by name) are dropped, not returned as None."""
    store = latest.get_hibernation_store()
    linked = 0
    for structure in hibernated_structures.values():
        for obj_uuid in structure.linked_structure_uuids:
            assert isinstance(obj_uuid, UUID)
            assert obj_uuid in latest_structures or latest.is_in_db(obj_uuid)
            linked += 1
    assert linked > 1000
    some = next(s for s in hibernated_structures.values() if s.linked_structure_uuids)
    target = some.linked_structure_uuids[0]
    if latest.is_hibernated(target):
        assert some.object.uuid in store.links_to(target)


def test_json_export_marks_them(hibernated_structures, latest_structures):
    structure = next(iter(hibernated_structures.values()))
    assert structure.to_json_obj()["bIsHibernated"] is True
    awake = next(s for s in latest_structures.values() if not s.is_hibernated)
    assert "bIsHibernated" not in awake.to_json_obj()


def test_reusing_a_previous_parse_reads_the_new_store(latest, earlier):
    """The store is read from the new save, not taken over from the previous one."""
    if not LATEST.exists():
        pytest.skip(f"{LATEST} is not in test_data")
    save = AsaSave(LATEST, previous_save=earlier)
    try:
        store = save.get_hibernation_store()
        assert len(store) == 2885 and store.is_complete
        assert set(store.objects) == set(latest.get_hibernation_store().objects)
    finally:
        save.close()


# --------------------------------------------------------------------------- #
# Editing is refused                                                           #
# --------------------------------------------------------------------------- #
def test_binary_is_refused(hibernated_structures):
    structure = next(iter(hibernated_structures.values()))
    with pytest.raises(ValueError, match="hibernation store"):
        structure.binary
    with pytest.raises(ValueError, match="hibernation store"):
        structure.set_max_health(1000)


def test_remove_from_save_is_refused(latest, hibernated_structures, monkeypatch):
    removed = []
    monkeypatch.setattr(latest, "remove_obj_from_db", removed.append)
    for structure in list(hibernated_structures.values())[:20]:
        with pytest.raises(ValueError, match="hibernation store"):
            structure.remove_from_save(latest)
    assert removed == []


def test_remove_at_location_keeps_hibernated_pieces(latest, latest_structures, hibernated_structures, monkeypatch):
    hibernated = next(iter(hibernated_structures.values()))
    awake = next(s for s in latest_structures.values() if not s.is_hibernated and type(s) is Structure)
    api = StructureApi(latest)
    monkeypatch.setattr(api, "get_at_location", lambda *a, **k: {hibernated.object.uuid: hibernated, awake.object.uuid: awake})
    removed = []
    monkeypatch.setattr(latest, "remove_obj_from_db", removed.append)
    assert api.remove_at_location(ArkMap.DRAGONTOPIA, None) == [awake.object.uuid]
    assert removed == [awake.object.uuid]


def test_modify_structures_changes_nothing_when_one_is_hibernated(latest, latest_structures, hibernated_structures, monkeypatch):
    hibernated = next(iter(hibernated_structures.values()))
    awake = next(s for s in latest_structures.values() if not s.is_hibernated and not s.linked_structure_uuids)
    calls = []
    monkeypatch.setattr(awake, "set_max_health", calls.append)
    monkeypatch.setattr(awake, "update_binary", lambda: calls.append("update"))
    with pytest.raises(ValueError, match="hibernation store"):
        StructureApi(latest).modify_structures({awake.object.uuid: awake, hibernated.object.uuid: hibernated},
                                               new_max_health=1000)
    assert calls == []


def test_base_edits_are_refused(latest, hibernated_structures, tmp_path, monkeypatch):
    pieces = dict(list(hibernated_structures.items())[:5])
    keystone = next(iter(pieces))
    base = Base(keystone, pieces)
    transforms = []
    monkeypatch.setattr(latest, "modify_actor_transform", lambda *a: transforms.append(a))
    with pytest.raises(ValueError, match="hibernation store"):
        base.move_to(base.location, save=latest)
    with pytest.raises(ValueError, match="hibernation store"):
        base.set_owner(base.owner)
    with pytest.raises(ValueError, match="hibernation store"):
        base.store_binary(tmp_path / "base")
    assert transforms == [] and not (tmp_path / "base").exists()


# --------------------------------------------------------------------------- #
# The other readers of GameModeCustomBytes                                     #
# --------------------------------------------------------------------------- #
def test_custom_bytes_with_a_store_are_no_leaderboards(earlier):
    """set_1 holds an archive store starting with 0 (and the hibernation store
    after it): not mission leaderboards."""
    data = bytes(earlier.get_custom_value("GameModeCustomBytes").byte_buffer)
    assert data[0] == 0
    assert not MissionLeaderboards.is_leaderboard_blob(data)
    assert MissionLeaderboards.from_save(earlier) is None


def test_leaderboards_followed_by_a_hibernation_store():
    section = struct.pack("<Qi", 0x1234, 1) + struct.pack("<Q", 0x1234)
    section += struct.pack("<i", 4) + b"abc\x00" + struct.pack("<idfiQ", 7, 1.5, 2.0, 3, 0) + struct.pack("<i", 0)
    leaderboards = b"\x00" * 20 + struct.pack("<i", 1) + section
    store = struct.pack("<i", 15) + struct.pack("<I", HIBERNATION_MAGIC) + struct.pack("<ii", 1, 6) + b"/Game\x00" + b"\x00" * 40
    boards = MissionLeaderboards.from_bytes(leaderboards + store)
    assert boards is not None and len(boards) == 1
    assert boards.total_entries == 1


def test_player_store_reads_with_the_store_after_it(latest):
    """set_6 keeps its player/tribe store in GameModeCustomBytes, the hibernation store after it."""
    data = bytes(latest.get_custom_value("GameModeCustomBytes").byte_buffer)
    assert data[0] == 1 and HibernationStore.find(data) is not None
    api = PlayerApi(latest)
    assert len(api.tribes) > 0 and len(api.players) > 0
