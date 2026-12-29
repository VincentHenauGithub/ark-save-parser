"""Reparsing an updated save with `AsaSave(path, previous_save=...)`.

Every test checks the reparse against a fresh parse of the same file, down to
property positions and raw bytes (see reparse_compare.py), and checks through
`reuse_stats` / object identity that the work was actually taken over.
"""
import shutil
import struct
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from uuid import UUID, uuid4

import pytest

from arkparse import AsaSave
from arkparse.enums import ArkMap
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.parsing import GameObjectReaderConfiguration
from arkparse.parsing.ark_property import ArkProperty
from arkparse.parsing.property_reuse import PROPERTY_GUARD_BYTES
from arkparse.parsing.struct import ActorTransform, ArkVector

from reparse_compare import canonical, differing, digests, object_digest

BASE_SAVE = Path(__file__).parents[3] / "test_data" / "set_2" / "Ragnarok_WP" / "Ragnarok_WP.ark"
OTHER_MAP_SAVE = Path(__file__).parents[3] / "test_data" / "set_1" / "DeimosMap_WP" / "DeimosMap_WP.ark"
BACKUP_DIR = Path(__file__).parents[3] / "test_data" / "set_4" / "astraeos_wp"

_NUMERIC_FORMATS = {"Double": "<d", "Float": "<f", "Int": "<i", "UInt32": "<I"}


def _fresh_digests(path: Path, config: Optional[GameObjectReaderConfiguration] = None) -> Dict[UUID, bytes]:
    save = AsaSave(path)
    try:
        objects = save.get_game_objects(config) if config is not None else save.get_game_objects()
        return digests(objects)
    finally:
        save.close()


def _assert_same(expected: Dict[UUID, bytes], actual: Dict[UUID, bytes]):
    problems = differing(expected, actual)
    assert not problems, f"{len(problems)} objects differ from a fresh parse, e.g. {problems[:5]}"


@pytest.fixture(scope="module")
def previous() -> AsaSave:
    """The base save, fully parsed: the 'previous save' of every reparse here."""
    save = AsaSave(BASE_SAVE)
    save.get_game_objects()
    yield save
    save.close()


# --------------------------------------------------------------------------- #
# The edited save
# --------------------------------------------------------------------------- #
class Edits:
    def __init__(self):
        self.path: Path = None
        self.same_length: Tuple[UUID, int, int] = None      # uuid, changed start, changed end
        self.grown_string: Tuple[UUID, int] = None           # uuid, first changed byte
        self.last_property: UUID = None
        self.trailer: UUID = None
        self.added: UUID = None
        self.removed: UUID = None
        self.moved: UUID = None
        self.moved_to: ActorTransform = None

    @property
    def changed(self) -> List[UUID]:
        return [self.same_length[0], self.grown_string[0], self.last_property, self.trailer]


def _in_table(objects) -> int:
    """How many of the objects come from the game table (hibernated objects are
    read from the hibernation store again, never adopted)."""
    return sum(1 for o in objects.values() if not o.is_hibernated)


def _hibernated_transforms(save: AsaSave) -> int:
    return len(save.get_hibernation_store().all_objects())


def _candidates(objects: Dict[UUID, ArkGameObject], exclude: set) -> List[ArkGameObject]:
    return [objects[k] for k in sorted(objects, key=lambda u: u.int) if k not in exclude]


def _patch_numeric(save: AsaSave, obj: ArkGameObject, prop: ArkProperty) -> Tuple[int, int]:
    fmt = _NUMERIC_FORMATS[prop.type]
    binary = bytearray(save.get_parser_for_game_object(obj.uuid).byte_buffer)
    start, end = prop.value_position, prop.value_position + struct.calcsize(fmt)
    delta = 1234.5 if prop.type in ("Double", "Float") else 7
    struct.pack_into(fmt, binary, start, struct.unpack_from(fmt, binary, start)[0] + delta)
    save.modify_game_obj(obj.uuid, bytes(binary))
    return start, end


@pytest.fixture(scope="module")
def edits(temp_file_folder: Path) -> Edits:
    editor = AsaSave(BASE_SAVE)
    # Objects of the game table only: the hibernation store is read only.
    objects = {k: v for k, v in editor.get_game_objects().items() if not v.is_hibernated}
    result = Edits()
    used = set()

    # 1. Same-length change of a value in the middle of a large object.
    for obj in _candidates(objects, used):
        props = obj.properties
        if len(props) < 12:
            continue
        middle = [p for p in props[3:-3] if p.type in ("Double", "Int")]
        if middle:
            start, end = _patch_numeric(editor, obj, middle[0])
            result.same_length = (obj.uuid, start, end)
            used.add(obj.uuid)
            break

    # 2. A string that grows: everything after it shifts.
    for obj in _candidates(objects, used):
        if len(obj.properties) < 6:
            continue
        strings = [p for p in obj.properties[2:] if p.type == "String" and isinstance(p.value, str)]
        if not strings:
            continue
        parser = editor.get_parser_for_game_object(obj.uuid)
        try:
            parser.replace_string(strings[0], strings[0].value + "_reparse_test")
        except (ValueError, IndexError):
            continue
        editor.modify_game_obj(obj.uuid, parser.byte_buffer)
        result.grown_string = (obj.uuid, strings[0].value_position - 5)
        used.add(obj.uuid)
        break

    # 3. The last property, right before the None terminator and trailer.
    for obj in _candidates(objects, used):
        if len(obj.properties) >= 3 and obj.properties[-1].type in _NUMERIC_FORMATS:
            _patch_numeric(editor, obj, obj.properties[-1])
            result.last_property = obj.uuid
            used.add(obj.uuid)
            break

    # 4. The trailing bytes after the properties (uuid2).
    for obj in _candidates(objects, used):
        if len(obj.properties) >= 6:
            binary = bytearray(editor.get_parser_for_game_object(obj.uuid).byte_buffer)
            binary[-1] ^= 0xFF
            editor.modify_game_obj(obj.uuid, bytes(binary))
            result.trailer = obj.uuid
            used.add(obj.uuid)
            break

    # 5. A new object (a copy under a new uuid) and a removed one.
    source = _candidates(objects, used)[0]
    result.added = uuid4()
    editor.add_obj_to_db(result.added, editor.get_parser_for_game_object(source.uuid).byte_buffer)
    used.add(source.uuid)
    result.removed = _candidates(objects, used)[0].uuid
    editor.remove_obj_from_db(result.removed)
    used.add(result.removed)

    # 6. An unchanged object whose actor moved.
    for obj in _candidates(objects, used):
        if obj.location is not None:
            result.moved = obj.uuid
            result.moved_to = ActorTransform(vector=ArkVector(x=obj.location.x + 5000, y=obj.location.y - 3000, z=obj.location.z))
            editor.modify_actor_transform(obj.uuid, result.moved_to.to_bytes())
            break

    assert None not in (result.same_length, result.grown_string, result.last_property,
                        result.trailer, result.moved), "test save lacks a suitable edit target"

    result.path = temp_file_folder / "reparse_edited" / "Ragnarok_WP.ark"
    editor.store_db(result.path)
    editor.close()
    return result


@pytest.fixture(scope="module")
def edited_fresh(edits: Edits) -> Dict[UUID, bytes]:
    return _fresh_digests(edits.path)


@pytest.fixture(scope="module")
def edited_reparse(previous: AsaSave, edits: Edits):
    save = AsaSave(edits.path, previous_save=previous)
    objects = save.get_game_objects()
    yield save, objects
    save.close()


# --------------------------------------------------------------------------- #
# Tests
# --------------------------------------------------------------------------- #
def test_identical_save_adopts_every_object(previous: AsaSave):
    previous_objects = previous.get_game_objects()
    save = AsaSave(BASE_SAVE, previous_save=previous)
    objects = save.get_game_objects()

    stats = save.reuse_stats
    # Hibernated objects are read from the store again, not adopted.
    in_table = [o for o in objects.values() if not o.is_hibernated]
    assert stats.adopted_objects == len(in_table) == len([o for o in previous_objects.values() if not o.is_hibernated])
    assert len(objects) == len(previous_objects)
    assert stats.changed_objects == stats.fresh_objects == stats.parsed_actor_transforms == 0
    assert stats.reused_actor_transforms == len(previous.save_context.actor_transforms) - _hibernated_transforms(previous)
    _assert_same(digests(previous_objects), digests(objects))
    # Adopted objects are copies that share the parsed properties.
    key = next(iter(objects))
    assert objects[key] is not previous_objects[key]
    assert objects[key].properties is previous_objects[key].properties
    save.close()


def test_edited_save_matches_fresh_parse(edits: Edits, edited_fresh, edited_reparse):
    save, objects = edited_reparse
    _assert_same(edited_fresh, digests(objects))
    assert edits.added in objects and edits.removed not in objects


def test_edited_save_reuse_stats(edits: Edits, edited_reparse):
    save, objects = edited_reparse
    stats = save.reuse_stats
    assert stats.changed_objects == len(edits.changed)
    assert stats.fresh_objects == 1  # the added object
    assert stats.adopted_objects == _in_table(objects) - len(edits.changed) - 1
    assert stats.reused_properties > 0
    assert stats.parsed_actor_transforms == 1  # the moved actor
    assert stats.reused_actor_transforms == len(save.save_context.actor_transforms) - _hibernated_transforms(save) - 1


def _reused_names(old: ArkGameObject, new: ArkGameObject) -> List[str]:
    old_ids = {id(p) for p in old.properties}
    return [p.name for p in new.properties if id(p) in old_ids]


def _expected_reuse(old: ArkGameObject, first_changed: int, last_changed: Optional[int] = None) -> List[str]:
    """Names of properties the reuse rule allows: unchanged bytes at the same
    offset, with an unchanged guard window after them that lies within the
    previous parse's properties (so its old bytes are known)."""
    last = old.properties[-1]
    properties_end = last.name_position + len(last.bytes)
    names = []
    for prop in old.properties:
        start, end = prop.name_position, prop.name_position + len(prop.bytes)
        if end + PROPERTY_GUARD_BYTES > properties_end:
            continue
        before = end + PROPERTY_GUARD_BYTES <= first_changed
        after = last_changed is not None and start >= last_changed
        if before or after:
            names.append(prop.name)
    return names


def test_same_length_change_reuses_the_other_properties(previous: AsaSave, edits: Edits, edited_reparse):
    save, objects = edited_reparse
    obj_uuid, start, end = edits.same_length
    old, new = previous.get_game_objects()[obj_uuid], objects[obj_uuid]

    reused = _reused_names(old, new)
    assert reused == _expected_reuse(old, start, end)
    # Most of the object came from the previous parse...
    assert len(reused) >= len(old.properties) - 5
    # ...but not the changed value.
    changed = [p for p in new.properties if p.value_position == start]
    assert changed and all(id(p) not in {id(q) for q in old.properties} for p in changed)


def test_grown_string_only_reuses_properties_before_it(previous: AsaSave, edits: Edits, edited_reparse):
    save, objects = edited_reparse
    obj_uuid, first_changed = edits.grown_string
    old, new = previous.get_game_objects()[obj_uuid], objects[obj_uuid]

    # Properties after the string moved, so their stored positions must be new.
    assert _reused_names(old, new) == _expected_reuse(old, first_changed)


def test_moved_actor_updates_adopted_object(edits: Edits, edited_reparse, previous: AsaSave):
    save, objects = edited_reparse
    moved = objects[edits.moved]
    assert moved.properties is previous.get_game_objects()[edits.moved].properties  # adopted
    assert moved.location is not previous.get_game_objects()[edits.moved].location
    assert moved.location.get_distance_to(edits.moved_to) < 1


def test_property_reuse_can_be_disabled(previous: AsaSave, edits: Edits, edited_fresh):
    save = AsaSave(edits.path, previous_save=previous, reuse_properties=False)
    objects = save.get_game_objects()
    assert save.reuse_stats.reused_properties == 0
    assert save.reuse_stats.adopted_objects == _in_table(objects) - len(edits.changed) - 1
    _assert_same(edited_fresh, digests(objects))
    save.close()


def test_get_game_object_by_id_reuses(previous: AsaSave, edits: Edits, edited_fresh):
    save = AsaSave(edits.path, previous_save=previous)
    unchanged = next(k for k in edited_fresh if k not in edits.changed and k != edits.added)
    targets = [unchanged, edits.added, *edits.changed]
    for obj_uuid in targets:
        assert object_digest(save.get_game_object_by_id(obj_uuid)) == edited_fresh[obj_uuid]

    stats = save.reuse_stats
    assert stats.adopted_objects >= 1
    assert stats.changed_objects == len(edits.changed)
    assert stats.fresh_objects == 1
    assert stats.reused_properties > 0
    save.close()


def test_reparse_flag_bypasses_reuse(previous: AsaSave, edits: Edits, edited_fresh):
    save = AsaSave(edits.path, previous_save=previous)
    before = save.reuse_stats.adopted_objects
    unchanged = next(k for k in edited_fresh if k not in edits.changed and k != edits.added)
    obj = save.get_game_object_by_id(unchanged, reparse=True)
    assert obj.properties is not previous.get_game_objects()[unchanged].properties
    assert save.reuse_stats.adopted_objects == before
    assert object_digest(obj) == edited_fresh[unchanged]
    save.close()


DINO_PROPS = ["bIsFemale", "TamedName", "DinoID1", "DinoID2", "MyCharacterStatusComponent"]


def test_partial_previous_parse(edits: Edits, edited_fresh):
    """A previous parse limited to a few properties can't stand in for a full
    parse. Its properties aren't reused either: with the skipped properties
    missing in between, the bytes behind each kept property are unknown."""
    partial = AsaSave(BASE_SAVE)
    config = GameObjectReaderConfiguration(selected_property_names=DINO_PROPS)
    partial.get_game_objects(config)

    # Opening a save fully parses its day-cycle object; only such objects qualify.
    fully_parsed = [o for o in partial.save_connection.parsed_objects.values()
                    if o._selected_property_names is None]

    save = AsaSave(edits.path, previous_save=partial)
    objects = save.get_game_objects()
    assert save.reuse_stats.adopted_objects == len(fully_parsed)
    _assert_same(edited_fresh, digests(objects))
    save.close()
    partial.close()


def test_selected_parse_with_full_previous(previous: AsaSave, edits: Edits):
    config = GameObjectReaderConfiguration(
        property_names=["bIsFemale"], selected_property_names=DINO_PROPS
    )
    fresh = AsaSave(edits.path)
    expected = fresh.get_game_objects(config)
    save = AsaSave(edits.path, previous_save=previous)
    objects = save.get_game_objects(config)

    assert objects.keys() == expected.keys()
    assert save.reuse_stats.adopted_objects > 0
    for key, obj in objects.items():
        for name in DINO_PROPS:
            assert canonical(obj.get_property_value(name)) == canonical(expected[key].get_property_value(name))
    # A filtered parse keeps the previous save attached for later lookups.
    assert save._reuse is not None
    save.close()
    fresh.close()


def test_name_conflict_forces_reparse(previous: AsaSave, temp_file_folder: Path):
    """A name id that means something else in the new save must not be trusted."""
    path = temp_file_folder / "reparse_conflict" / "Ragnarok_WP.ark"
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(BASE_SAVE, path)
    editor = AsaSave(path)
    header = editor.get_custom_value("SaveHeader").byte_buffer
    old_name = b"\x0a\x00\x00\x00bIsFemale\x00"
    assert header.count(old_name) == 1
    with editor.save_connection.connection as conn:
        conn.execute("UPDATE custom SET value = ? WHERE key = 'SaveHeader'",
                     (header.replace(old_name, b"\x0a\x00\x00\x00bIsFemalX\x00"),))
    editor.store_db(path)
    editor.close()

    save = AsaSave(path, previous_save=previous)
    objects = save.get_game_objects()
    with_renamed = [o for o in objects.values() if o.has_property("bIsFemalX")]
    assert with_renamed and not any(o.has_property("bIsFemale") for o in objects.values())
    assert save.reuse_stats.adopted_objects <= _in_table(objects) - len([o for o in with_renamed if not o.is_hibernated])
    _assert_same(_fresh_digests(path), digests(objects))
    save.close()


def test_previous_save_is_released(previous: AsaSave, edits: Edits):
    middle = AsaSave(edits.path, previous_save=previous)
    assert middle._reuse is not None
    latest = AsaSave(BASE_SAVE, previous_save=middle)
    # Attaching drops the middle save's own predecessor: no chains.
    assert middle._reuse is None and latest._reuse is not None
    latest.get_game_objects()
    # A full parse has taken all it can.
    assert latest._reuse is None
    latest.close()
    middle.close()


def test_closed_previous_save_is_still_used(edits: Edits, edited_fresh):
    """Reuse works from the parsed objects alone; the previous save's database
    isn't needed."""
    closed = AsaSave(BASE_SAVE)
    closed.get_game_objects()
    closed.close()
    save = AsaSave(edits.path, previous_save=closed)
    objects = save.get_game_objects()
    assert save.reuse_stats.adopted_objects == _in_table(objects) - len(edits.changed) - 1
    _assert_same(edited_fresh, digests(objects))
    save.close()


def test_adopted_objects_are_independent(previous: AsaSave):
    save = AsaSave(BASE_SAVE, previous_save=previous)
    objects = save.get_game_objects()
    key = next(k for k, o in objects.items() if o.name_metadata)
    adopted, original = objects[key], previous.get_game_objects()[key]
    original_digest = object_digest(original)

    adopted.uuid = uuid4()
    adopted.blueprint = "Changed"
    adopted.name_metadata[0].name = "Changed"
    assert object_digest(original) == original_digest
    save.close()


def test_unrelated_previous_save(previous: AsaSave):
    if not OTHER_MAP_SAVE.exists():
        pytest.skip(f"{OTHER_MAP_SAVE} not available")
    save = AsaSave(OTHER_MAP_SAVE, previous_save=previous)
    objects = save.get_game_objects()
    assert save.reuse_stats.adopted_objects == 0
    _assert_same(_fresh_digests(OTHER_MAP_SAVE), digests(objects))
    save.close()


def test_reparse_is_faster_than_fresh_parse(previous: AsaSave, edits: Edits):
    def timed(**kwargs) -> float:
        start = time.perf_counter()
        save = AsaSave(edits.path, **kwargs)
        # The game table only: the hibernation store is read again either way.
        save.get_game_objects(GameObjectReaderConfiguration(include_hibernated=False))
        elapsed = time.perf_counter() - start
        save.close()
        return elapsed

    fresh = min(timed() for _ in range(2))
    reparse = min(timed(previous_save=previous) for _ in range(2))
    print(f"fresh {fresh:.3f}s, reparse {reparse:.3f}s ({fresh / reparse:.1f}x)")
    assert reparse < fresh / 2


def test_consecutive_backups(profile):
    """Two real autosaves of a running server, 2h20m apart (full profile only:
    three parses of a 300 MB save)."""
    if profile != "full":
        pytest.skip("run with --profile full")
    older = BACKUP_DIR / "Astraeos_WP_07.10.2026_16.54.11.ark"
    newer = BACKUP_DIR / "Astraeos_WP_07.10.2026_19.14.11.ark"
    if not (older.exists() and newer.exists()):
        pytest.skip("backup series not available")

    previous_save = AsaSave(older, map=ArkMap.ASTRAEOS)
    previous_save.get_game_objects()
    save = AsaSave(newer, previous_save=previous_save)
    reparsed = digests(save.get_game_objects())
    stats = save.reuse_stats
    save.close()
    previous_save.close()
    del save, previous_save

    _assert_same(_fresh_digests(newer), reparsed)
    assert stats.adopted_objects > 0.8 * len(reparsed)
    assert stats.reused_properties > 0
