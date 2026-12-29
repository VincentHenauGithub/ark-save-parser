import shutil
import sqlite3
import sys
import uuid
from uuid import UUID, SafeUUID
from pathlib import Path
from typing import TYPE_CHECKING, Collection, Optional, Dict, List, Tuple
from concurrent.futures import ThreadPoolExecutor
import threading

from arkparse.logging import ArkSaveLogger
from arkparse.logging.ark_save_logger import mark_as_worker_thread
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.parsing import ArkBinaryParser, GameObjectReaderConfiguration
from arkparse.parsing._legacy_parsing.ark_binary_parser import ArkBinaryParser as LegacyArkBinaryParser
from arkparse.parsing.property_reuse import PropertyReuse
from arkparse.saves.header_location import HeaderLocation
from arkparse.saves.save_context import SaveContext
from arkparse.saves.save_reuse import binary_digest
from arkparse.utils import TEMP_FILES_DIR
from arkparse.utils.gc_pause import gc_paused

if TYPE_CHECKING:
    from arkparse.saves.save_reuse import SaveReuse


def _fast_uuid_from_bytes(b: bytes) -> UUID:
    """Create UUID from bytes, bypassing __init__ validation for speed."""
    u = object.__new__(UUID)
    object.__setattr__(u, 'int', int.from_bytes(b, 'big'))
    object.__setattr__(u, 'is_safe', SafeUUID.unknown)
    return u


# Detect if GIL is disabled (free-threaded Python)
def _is_parallel_enabled() -> bool:
    """Check if parallel parsing should be enabled (GIL is disabled)."""
    if hasattr(sys, '_is_gil_enabled'):
        return not sys._is_gil_enabled()
    return False


_PARALLEL_ENABLED = _is_parallel_enabled()


def _cache_satisfies(cached_obj, requested_selected: Optional[frozenset]) -> bool:
    """Whether a cached object can serve a request for `requested_selected` properties.

    A fully parsed object (no selection) satisfies anything. A partially parsed one
    only satisfies a request whose property set it already covers; otherwise it must
    be reparsed, or the caller would see unparsed properties as absent.
    """
    cached_selected = getattr(cached_obj, "_selected_property_names", None)
    if cached_selected is None:
        return True
    if requested_selected is None:
        return False
    return requested_selected.issubset(cached_selected)


def object_parser(binary: bytes, save_context: SaveContext) -> ArkBinaryParser:
    """A parser for a game object binary of this save, in the save's object format."""
    if save_context.uses_legacy_object_format():
        return LegacyArkBinaryParser(binary, save_context)
    return ArkBinaryParser(binary, save_context)


def _parse_single_object(obj_uuid: UUID, class_name: str, binary_data: bytes, save_context: SaveContext,
                         selected_property_names: Optional[Collection[str]] = None,
                         property_reuse: Optional[PropertyReuse] = None,
                         failed_parses: Optional[Dict[str, int]] = None) -> Optional[ArkGameObject]:
    """Parse a single game object. Thread-safe for use in parallel parsing."""
    byte_buffer = object_parser(binary_data, save_context)
    return SaveConnection.parse_as_predefined_object(obj_uuid, class_name, byte_buffer,
                                                     selected_property_names=selected_property_names,
                                                     property_reuse=property_reuse,
                                                     failed_parses=failed_parses)


# An object starts with the id of its class name and a number that belongs to it.
_CLASS_START = 8
# SQLite takes 32766 parameters; the rest is for the property names.
_MAX_CLASS_PARAMS = 32000


class EmptySaveError(ValueError):
    """The .ark file is an empty database: the server never saved this world."""


class SaveConnection:

    name_offset = 0
    name_count = 0
    last_name_end = 0

    nr_parsed = 0
    faulty_objects = 0

    def __init__(self, save_context: SaveContext, path: Path = None, contents: bytes = None, read_only: bool = False):
        # Thread lock for database operations
        self._db_lock = threading.Lock()
        self._max_workers = 3  # Default max workers for parallel parsing

        # create temp copy of file
        temp_save_path = TEMP_FILES_DIR / (str(uuid.uuid4()) + ".ark")
        self.parsed_objects: Dict[uuid.UUID, ArkGameObject] = {}
        self._class_cache: Dict[uuid.UUID, str] = {}
        # Failures per class in this save: a class that keeps failing is skipped.
        self.failed_parses: Dict[str, int] = {}
        # The first bytes of the objects (their class), and the state of the database they were read at.
        self._class_starts: List[bytes] = []
        self._class_starts_at: Optional[int] = None
        # Previous parse of this save to take unchanged objects from (see AsaSave(previous_save=...))
        self.reuse: Optional["SaveReuse"] = None

        if contents is None:
            if path is None:
                raise ValueError("Either path or contents must be provided")
            shutil.copyfile(path, temp_save_path)
        else:
            with open(temp_save_path, 'wb') as temp_file:
                temp_file.write(contents)

        self.save_dir = path.parent if path is not None else None
        self.sqlite_db = temp_save_path

        self.save_context = save_context

        conn_str = f"file:{temp_save_path}?mode={'ro' if read_only else 'rw'}"
        # check_same_thread=False allows connection to be used from multiple threads
        # This is safe for read operations in parallel parsing
        self.connection = sqlite3.connect(conn_str, uri=True, check_same_thread=False)
        # Nobody else opens this copy, so it stays locked. Otherwise SQLite locks it and looks for
        # a journal at every query, which takes ten times as long as finding the object.
        self.connection.execute("PRAGMA locking_mode=EXCLUSIVE")

        self.list_all_items_in_db()
        self.read_header()

    def set_max_workers(self, max_workers: int):
        """Set maximum workers for parallel parsing. Only applicable if GIL is disabled."""
        if not _PARALLEL_ENABLED:
            ArkSaveLogger.warning_log("Parallel parsing is not enabled (GIL is active), set_max_workers has no effect.")
            return
        self._max_workers = max_workers

    def __del__(self):
        self.close()

        # clean up temp file
        sqlite_db = getattr(self, "sqlite_db", None)
        if sqlite_db is not None and sqlite_db.exists():
            try:
                sqlite_db.unlink()
            except PermissionError:
                pass  # File still locked by SQLite, will be cleaned up later

    def get_bytes(self) -> Optional[bytes]:
        if self.sqlite_db is not None and self.sqlite_db.exists():
            with open(self.sqlite_db, 'rb') as file:
                return file.read()
        return None

    def read_table(self, header_data: 'ArkBinaryParser') -> Dict[int, str]:
        count = header_data.read_int()
        self.name_count = count
        ArkSaveLogger.set_file(header_data, "name_table.bin")

        result = {}
        try:
            for _ in range(count):
                key = header_data.read_uint32()
                result[key] = header_data.read_string()
            self.last_name_end = header_data.position
        except Exception as e:
            ArkSaveLogger.error_log(f"Error reading name table: {e}")
            ArkSaveLogger.open_hex_view(True)
            raise e
        return result

    def read_header(self):
        header_data = self.get_custom_value("SaveHeader")
        if header_data is None:
            raise EmptySaveError(
                "The save has no SaveHeader: the server has not written this world yet "
                "(a new map, or a server that never finished starting).")
        ArkSaveLogger.set_file(header_data, "header.bin")

        self.save_context.save_version = header_data.read_short()
        ArkSaveLogger.save_log(f"Save version: {self.save_context.save_version}")

        if self.save_context.save_version >= 14:
            ArkSaveLogger.save_log(f"V14 unknown value 1: {header_data.read_uint32()}")
            ArkSaveLogger.save_log(f"V14 unknown value 2: {header_data.read_uint32()}")

        name_table_offset = header_data.read_int()
        self.name_offset = name_table_offset
        ArkSaveLogger.save_log(f"Name table offset: {name_table_offset}")
        self.save_context.game_time = header_data.read_double()
        ArkSaveLogger.save_log(f"Game time: {self.save_context.game_time}")

        if self.save_context.save_version >= 12:
            self.save_context.unknown_value = header_data.read_uint32()
            ArkSaveLogger.save_log(f"Unknown value: {self.save_context.unknown_value}")

        # The map name is the first entry of the location list (after its count).
        # Its offset depends on the header version, so it isn't hard-coded.
        map_name_position = header_data.get_position() + 4
        self.save_context.sections = SaveConnection.read_locations(header_data)

        header_data.set_position(map_name_position)
        self.save_context.map_name = header_data.read_string()

        # check_uint64(header_data, 0)
        header_data.set_position(name_table_offset)
        self.save_context.set_names(self.read_table(header_data))

    def read_actor_locations(self):
        actor_transforms = self.get_custom_value("ActorTransforms")
        ArkSaveLogger.save_log("Actor transforms table retrieved")
        if actor_transforms:
            at, atp = actor_transforms.read_actor_transforms()
            self.save_context.actor_transforms = at
            self.save_context.actor_transform_positions = atp
        # print(f"Length of actor transforms: {len(self.save_context.actor_transforms)}")

    def close(self):
        # getattr: __del__ also runs on an instance whose __init__ raised early
        if getattr(self, "connection", None):
            self.connection.close()
            self.connection = None

    def cache_all_classes(self):
        """Bulk pre-cache UUID -> class_name for all objects in DB.
        Call before parallel parsing to avoid SQLite lock contention."""
        if self._class_cache:
            return
        query = "SELECT key, value FROM game"
        with self._db_lock:
            cursor = self.connection.cursor()
            cursor.execute(query)
            rows = cursor.fetchall()
        for key_bytes, value_bytes in rows:
            obj_uuid = _fast_uuid_from_bytes(key_bytes)
            try:
                reader = object_parser(value_bytes, self.save_context)
                class_name, *_ = ArkGameObject.read_name(obj_uuid, reader)
                self._class_cache[obj_uuid] = class_name
            except Exception:
                pass

    def get_class_of_uuid(self, obj_uuid: uuid.UUID) -> Optional[str]:
        if obj_uuid in self._class_cache:
            return self._class_cache[obj_uuid]
        bin = self.get_game_obj_binary(obj_uuid)
        reader = object_parser(bin, self.save_context)
        class_name, *_ = ArkGameObject.read_name(obj_uuid, reader)
        self._class_cache[obj_uuid] = class_name
        return class_name

    def list_all_items_in_db(self):
        with self.connection as conn:
            count = conn.execute("SELECT COUNT(*) FROM game").fetchone()[0]
            ArkSaveLogger.save_log(f"Found {count} items in game table")

        # get custom values
        query = "SELECT key FROM custom"
        with self.connection as conn:
            cursor = conn.execute(query)
            for row in cursor:
                ArkSaveLogger.save_log(f"Custom key: {row[0]}")

    def add_name_to_name_table(self, name: str, id: Optional[int] = None):
        header_data = self.get_custom_value("SaveHeader")
        self.name_count += 1
        header_data.set_position(self.name_offset)
        header_data.replace_bytes(self.name_count.to_bytes(4, byteorder="little"))
        header_data.set_position(self.last_name_end)
        new_id = self.save_context.add_new_name(name, id)
        header_data.insert_uint32(new_id)
        header_data.insert_string(name)
        self.last_name_end = header_data.position

        # store new name table
        query = "UPDATE custom SET value = ? WHERE key = 'SaveHeader'"
        with self.connection as conn:
            conn.execute(query, (header_data.byte_buffer,))
            conn.commit()

        return new_id

    def find_value_in_game_table_objects(self, value: bytes):
        query = "SELECT key, value FROM game"
        cursor = self.connection.cursor()
        cursor.execute(query)
        for row in cursor:
            reader = object_parser(row[1], self.save_context)
            result = reader.find_byte_sequence(value, adjust_offset=0)

            for r in result:
                print(f"Found at {row[0]}, index: {r}")

                obj = self.get_game_object_by_id(SaveConnection.byte_array_to_uuid(row[0]))
                if obj:
                    print(f"Object: {obj.blueprint} ({obj.uuid})")

    def find_value_in_custom_tables(self, value: bytes):
        query = "SELECT key, value FROM custom"
        cursor = self.connection.cursor()
        cursor.execute(query)
        for row in cursor:
            reader = ArkBinaryParser(row[1], self.save_context)
            result = reader.find_byte_sequence(value, adjust_offset=0)

            for r in result:
                print(f"Found at {row[0]}, index: {r}")

    def replace_value_in_custom_tables(self, search: bytes, replace: bytes):
        query = "SELECT key, value FROM custom"
        cursor = self.connection.cursor()
        cursor.execute(query)
        for row in cursor:
            reader = ArkBinaryParser(row[1], self.save_context)
            result = reader.find_byte_sequence(search, adjust_offset=0)

            for r in result:
                print(f"Found at {row[0]}, index: {r}")
                reader.set_position(r)
                reader.replace_bytes(replace)

                query = "UPDATE custom SET value = ? WHERE key = ?"
                with self.connection as conn:
                    conn.execute(query, (reader.byte_buffer, row[0]))
                    conn.commit()

    def get_obj_uuids(self) -> Collection[uuid.UUID]:
        query = "SELECT key FROM game"
        cursor = self.connection.cursor()
        cursor.execute(query)
        return [SaveConnection.byte_array_to_uuid(row[0]) for row in cursor]

    def print_tables_and_sizes(self):
        query = "SELECT name FROM sqlite_master WHERE type='table'"
        cursor = self.connection.cursor()
        cursor.execute(query)
        for row in cursor:
            table_name = row[0]
            query = f"SELECT COUNT(*) FROM {table_name}"
            cursor.execute(query)
            count = cursor.fetchone()[0]
            print(f"Table {table_name} has {count} rows")

    def print_custom_table_sizes(self):
        query = "SELECT key, LENGTH(value) FROM custom"
        cursor = self.connection.cursor()
        cursor.execute(query)
        for row in cursor:
            print(f"Key: {row[0]}, size: {row[1]}")

    def add_obj_to_db(self, obj_uuid: uuid.UUID, obj_data: bytes):
        query = "INSERT INTO game (key, value) VALUES (?, ?)"
        with self.connection as conn:
            conn.execute(query, (SaveConnection.uuid_to_byte_array(obj_uuid), obj_data))
            conn.commit()

        self.get_game_object_by_id(obj_uuid, reparse=True)

    def modify_game_obj(self, obj_uuid: uuid.UUID, obj_data: bytes):
        query = "UPDATE game SET value = ? WHERE key = ?"
        with self.connection as conn:
            conn.execute(query, (obj_data, SaveConnection.uuid_to_byte_array(obj_uuid)))
            conn.commit()

        self.get_game_object_by_id(obj_uuid, reparse=True)

    def remove_obj_from_db(self, obj_uuid: uuid.UUID):
        try:
            query = "DELETE FROM game WHERE key = ?"
            with self.connection as conn:
                conn.execute(query, (SaveConnection.uuid_to_byte_array(obj_uuid),))
                conn.commit()
        except Exception as e:
            ArkSaveLogger.error_log(f"Error removing object {obj_uuid} from database: {e}")

        if obj_uuid in self.parsed_objects:
            self.parsed_objects.pop(obj_uuid)
        # is_in_db trusts this cache too.
        self._class_cache.pop(obj_uuid, None)

    def add_actor_transform(self, uuid: uuid.UUID, binary_data: bytes, no_store: bool = False):
        actor_transforms = self.get_custom_value("ActorTransforms")

        # print(f"Adding actor transform {uuid}")

        if actor_transforms:
            actor_transforms.set_position(actor_transforms.size() - 16)
            actor_transforms.insert_bytes(SaveConnection.uuid_to_byte_array(uuid))
            actor_transforms.set_position(actor_transforms.size() - 16)
            actor_transforms.insert_bytes(binary_data)
            # print(f"New size: {actor_transforms.size()}")

            query = "UPDATE custom SET value = ? WHERE key = 'ActorTransforms'"
            with self.connection as conn:
                conn.execute(query, (actor_transforms.byte_buffer,))
                conn.commit()

    def add_actor_transforms(self, new_actor_transforms: bytes):
        actor_transforms = self.get_custom_value("ActorTransforms")
        if actor_transforms:
            actor_transforms.set_position(actor_transforms.size() - 16)
            actor_transforms.insert_bytes(new_actor_transforms)

            query = "UPDATE custom SET value = ? WHERE key = 'ActorTransforms'"
            with self.connection as conn:
                conn.execute(query, (actor_transforms.byte_buffer,))
                conn.commit()

    def modify_actor_transform(self, uuid: uuid.UUID, binary_data: bytes) -> bool:
        """Overwrite the stored transform of `uuid`; returns whether it was found."""
        actor_transforms = self.get_custom_value("ActorTransforms")

        if actor_transforms:
            byte_sequence = SaveConnection.uuid_to_byte_array(uuid)
            ArkSaveLogger.save_log(f"Modifying actor transform for {uuid} ...")
            positions = actor_transforms.find_byte_sequence(byte_sequence, adjust_offset=0)
            ArkSaveLogger.save_log(f"Found positions: {positions}")
            if len(positions) > 1:
                ArkSaveLogger.warning_log(f"Multiple actor transforms found for {uuid}, modifying the first one.")
            if len(positions) == 0:
                ArkSaveLogger.error_log(f"No actor transform found for {uuid}, cannot modify.")
                return False
            actor_transforms.set_position(positions[0])
            actor_transforms.replace_bytes(byte_sequence + binary_data)

            query = "UPDATE custom SET value = ? WHERE key = 'ActorTransforms'"
            with self.connection as conn:
                conn.execute(query, (actor_transforms.byte_buffer,))
            return True
        return False

    def store_db(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        new_conn = sqlite3.connect(path)
        try:
            self.connection.backup(new_conn)
        finally:
            new_conn.close()

        print(f"Database successfully backed up to {path}")

    def get_save_binary_size(self) -> int:
        query = "SELECT SUM(LENGTH(value)) FROM game"
        cursor = self.connection.cursor()
        cursor.execute(query)
        result = cursor.fetchone()
        if result and result[0]:
            return result[0]
        return 0

    def get_all_present_classes(self):
        query = "SELECT value FROM game"
        classes = {}  # for its order: a list would be searched for every object
        seen = set()
        with self.connection as conn:
            cursor = conn.execute(query)
            for row in cursor:
                start = row[0][:_CLASS_START]
                if start in seen:
                    continue
                if self._names_a_class(start):
                    seen.add(start)
                byte_buffer = object_parser(row[0], self.save_context)
                # String-name-aware read: some objects store their class as an
                # inline string instead of a name-table id, which a raw
                # read_name() can't resolve (raises when generate_unknown is off).
                class_name, *_ = ArkGameObject.read_name(None, byte_buffer)
                classes[class_name] = None
        return list(classes)

    def _names_a_class(self, start: bytes) -> bool:
        """Whether the first bytes of an object tell its class: the id of a name. The
        others hold it as text further on."""
        return self.save_context.get_name(int.from_bytes(start[:4], "little")) is not None

    def _class_filter_clause(self, blueprint_name_filter) -> Tuple[str, List[bytes]]:
        """The class filter as an SQL condition, so that SQLite passes over the objects of
        other classes: a parser for each of them takes far longer than the search itself.
        Objects that have their class as text get through; the filter still sees those."""
        if self._class_starts_at != self.connection.total_changes:
            rows = self.connection.execute(f"SELECT DISTINCT substr(value, 1, {_CLASS_START}) FROM game")
            self._class_starts = [row[0] for row in rows]
            self._class_starts_at = self.connection.total_changes

        wanted = []
        for start in self._class_starts:
            if self._names_a_class(start):
                class_name, *_ = ArkGameObject.read_name(None, object_parser(start, self.save_context))
                if not blueprint_name_filter(class_name):
                    continue
            wanted.append(start)

        if len(wanted) == len(self._class_starts) or len(wanted) > _MAX_CLASS_PARAMS:
            return "", []
        return f"substr(value, 1, {_CLASS_START}) IN ({','.join('?' * len(wanted))})", wanted

    def get_custom_value(self, key: str) -> Optional['ArkBinaryParser']:
        query = f"SELECT value FROM custom WHERE key = ? LIMIT 1"
        cursor = self.connection.cursor()
        cursor.execute(query, (key,))
        row = cursor.fetchone()
        if row:
            return ArkBinaryParser(row[0], self.save_context)
        return None

    def get_game_obj_binary(self, obj_uuid: uuid.UUID) -> Optional[bytes]:
        query = "SELECT value FROM game WHERE key = ?"
        with self._db_lock:
            cursor = self.connection.cursor()
            cursor.execute(query, (SaveConnection.uuid_to_byte_array(obj_uuid),))
            row = cursor.fetchone()
        if not row:
            raise ValueError(f"Object with UUID {obj_uuid} not found in database")

        return row[0]

    def get_parser_for_game_object(self, obj_uuid: uuid.UUID) -> Optional[ArkBinaryParser]:
        binary = self.get_game_obj_binary(obj_uuid)
        if binary is None:
            return None
        return object_parser(binary, self.save_context)

    def is_in_db(self, obj_uuid: uuid.UUID) -> bool:
        # Check caches first to avoid SQLite lock contention
        if obj_uuid in self.parsed_objects:
            return True
        if obj_uuid in self._class_cache:
            return True
        query = "SELECT key FROM game WHERE key = ?"
        with self._db_lock:
            cursor = self.connection.cursor()
            cursor.execute(query, (SaveConnection.uuid_to_byte_array(obj_uuid),))
            result = cursor.fetchone() is not None
        return result

    def get_game_object_by_id(self, obj_uuid: uuid.UUID, reparse: bool = False,
                              selected_property_names: Optional[Collection[str]] = None) -> Optional['ArkGameObject']:
        requested_selected = frozenset(selected_property_names) if selected_property_names else None
        cached_obj = self.parsed_objects.get(obj_uuid)
        if cached_obj is not None and not reparse and _cache_satisfies(cached_obj, requested_selected):
            return cached_obj
        bin = self.get_game_obj_binary(obj_uuid)

        property_reuse = None
        reuse = self.reuse
        # An explicit reparse always parses from scratch.
        if reuse is not None and reuse.enabled and not reparse:
            old = reuse.previous_object(obj_uuid)
            if old is None:
                reuse.stats.fresh_objects += 1
            elif _cache_satisfies(old, requested_selected) and reuse.is_unchanged(old, bin):
                adopted = reuse.adopt(obj_uuid, old)
                self.parsed_objects[obj_uuid] = adopted
                return adopted
            else:
                reuse.stats.changed_objects += 1
                property_reuse = reuse.property_reuse(old, bin)

        reader = object_parser(bin, self.save_context)

        class_name, *_ = ArkGameObject.read_name(obj_uuid, reader)

        obj = SaveConnection.parse_as_predefined_object(obj_uuid, class_name, reader,
                                                       selected_property_names=requested_selected,
                                                       property_reuse=property_reuse,
                                                       failed_parses=self.failed_parses)
        if property_reuse is not None:
            reuse.stats.reused_properties += property_reuse.reused

        if obj:
            self.parsed_objects[obj_uuid] = obj

        return obj

    def _admit_class(self, class_name: str, reader_config: GameObjectReaderConfiguration) -> bool:
        """Blueprint filter and the skip for classes that keep failing to parse."""
        if reader_config.blueprint_name_filter and not reader_config.blueprint_name_filter(class_name):
            return False

        if self.failed_parses.get(class_name, 0) >= 5:
            if self.failed_parses[class_name] == 5:
                ArkSaveLogger.warning_log(f"Skipping parsing of class {class_name} due to previous errors")
            self.failed_parses[class_name] += 1
            self.faulty_objects += 1
            return False
        return True

    def get_game_objects(self, reader_config: GameObjectReaderConfiguration = GameObjectReaderConfiguration()) -> Dict[uuid.UUID, 'ArkGameObject']:
        with gc_paused():
            return self._get_game_objects(reader_config)

    def _get_game_objects(self, reader_config: GameObjectReaderConfiguration) -> Dict[uuid.UUID, 'ArkGameObject']:
        query = "SELECT key, value FROM game"
        conditions: List[str] = []
        params: List[bytes] = []
        game_objects = {}
        prop_ids = []
        selected_property_names = (
            frozenset(reader_config.selected_property_names)
            if reader_config.selected_property_names
            else None
        )
        excluded_prop_ids = []
        for prop in reader_config.excluded_property_names:
            id_ = self.save_context.get_name_id(prop)
            if id_ is not None:
                excluded_prop_ids.append(id_.to_bytes(4, byteorder="little") + b'\x00\x00\x00\x00')

        for prop in reader_config.property_names:
            id_ = self.save_context.get_name_id(prop)
            if id_ is not None:
                prop_ids.append(id_.to_bytes(4, byteorder="little") + b'\x00\x00\x00\x00')

        if reader_config.blueprint_name_filter:
            clause, wanted = self._class_filter_clause(reader_config.blueprint_name_filter)
            if clause:
                conditions.append(clause)
                params += wanted

        if prop_ids:
            # Let SQLite do the byte scan for the requested property names. This is
            # the same test `contains_any_pattern` would do in Python, but it runs
            # in C over the blobs SQLite already has, so rows that can't match are
            # never handed to Python at all — no UUID, no class name, no blob copy.
            # A property name absent from the save's name table yields no pattern
            # (nothing could carry it); if *none* resolve, prop_ids is empty and no
            # WHERE clause is added, which keeps the old "no property filter" path.
            conditions.append("(" + " OR ".join(["instr(value, ?) > 0"] * len(prop_ids)) + ")")
            params += prop_ids

        if excluded_prop_ids:
            # The same byte scan in reverse: rows whose blob carries any excluded
            # property name never reach Python at all.
            conditions += ["instr(value, ?) = 0"] * len(excluded_prop_ids)
            params += excluded_prop_ids

        if conditions:
            query += " WHERE " + " AND ".join(conditions)

        reuse = self.reuse if (self.reuse is not None and self.reuse.enabled) else None

        # With several workers the binaries are collected first: SQLite is read by one thread.
        # Otherwise each object is parsed as it is read, so that they aren't all in memory at once.
        parallel = _PARALLEL_ENABLED and self._max_workers > 1
        items_to_parse: List[Tuple[UUID, str, bytes, Optional[PropertyReuse]]] = []

        with self.connection as conn:
            cursor = conn.execute(query, params)
            for row in cursor:
                obj_uuid = self.byte_array_to_uuid(row[0])
                binary_data = row[1]

                if reader_config.uuid_filter and not reader_config.uuid_filter(obj_uuid):
                    continue

                cached_obj = self.parsed_objects.get(obj_uuid)
                cache_hit = cached_obj is not None and _cache_satisfies(cached_obj, selected_property_names)

                old = None
                class_name = None
                if reuse is not None and not cache_hit:
                    old = reuse.previous_object(obj_uuid)
                    if old is not None and reader_config.blueprint_name_filter is not None:
                        # Reading the class is cheaper than fingerprinting the binary,
                        # and a blueprint filter usually rejects most objects.
                        class_name, *_ = ArkGameObject.read_name(obj_uuid, object_parser(binary_data, self.save_context))
                        if not self._admit_class(class_name, reader_config):
                            continue
                    if (old is not None and _cache_satisfies(old, selected_property_names)
                            and reuse.is_unchanged(old, binary_data)):
                        # Identical binary: the class is the one the previous parse read.
                        if class_name is not None or self._admit_class(old.blueprint, reader_config):
                            adopted = reuse.adopt(obj_uuid, old)
                            game_objects[obj_uuid] = adopted
                            self.parsed_objects[obj_uuid] = adopted
                        continue

                if class_name is None:
                    byte_buffer = object_parser(binary_data, self.save_context)
                    class_name, *_ = ArkGameObject.read_name(obj_uuid, byte_buffer)
                    if not self._admit_class(class_name, reader_config):
                        continue

                if cache_hit:
                    # The byte scan above only proves the name id appears somewhere
                    # in the blob; for an already-parsed object the property list is
                    # the authoritative check.
                    found = len(prop_ids) == 0
                    for prop in reader_config.property_names:
                        if cached_obj.has_property(prop):
                            found = True
                            break
                    if found:
                        game_objects[obj_uuid] = cached_obj
                    continue

                property_reuse = None
                if reuse is not None:
                    if old is None:
                        reuse.stats.fresh_objects += 1
                    else:
                        reuse.stats.changed_objects += 1
                        property_reuse = reuse.property_reuse(old, binary_data)
                if parallel:
                    items_to_parse.append((obj_uuid, class_name, binary_data, property_reuse))
                    continue

                ark_game_object = self.parse_as_predefined_object(obj_uuid, class_name,
                                                                  object_parser(binary_data, self.save_context),
                                                                  selected_property_names=selected_property_names,
                                                                  property_reuse=property_reuse,
                                                                  failed_parses=self.failed_parses)
                if property_reuse is not None:
                    reuse.stats.reused_properties += property_reuse.reused
                if ark_game_object:
                    game_objects[obj_uuid] = ark_game_object
                    self.parsed_objects[obj_uuid] = ark_game_object
                    self.nr_parsed += 1
                    if self.nr_parsed % 25000 == 0:
                        ArkSaveLogger.save_log(f"Nr parsed: {self.nr_parsed}")
                else:
                    self.faulty_objects += 1

        if items_to_parse:
            if parallel:
                # Parallel parsing with _max_workers (optimal for free-threaded Python)
                ArkSaveLogger.save_log(f"Parsing {len(items_to_parse)} objects with {self._max_workers} workers...")
                ctx = self.save_context
                _worker_initialized = threading.local()
                
                def parse_item(item: Tuple[UUID, str, bytes, Optional[PropertyReuse]]) -> Tuple[UUID, Optional[ArkGameObject]]:
                    # Mark this thread as a worker (once per thread)
                    if not getattr(_worker_initialized, 'done', False):
                        mark_as_worker_thread()
                        _worker_initialized.done = True
                    obj_uuid, class_name, binary_data, property_reuse = item
                    obj = _parse_single_object(obj_uuid, class_name, binary_data, ctx,
                                               selected_property_names=selected_property_names,
                                               property_reuse=property_reuse,
                                               failed_parses=self.failed_parses)
                    return obj_uuid, obj
                
                with ThreadPoolExecutor(max_workers=self._max_workers) as executor:
                    results = list(executor.map(parse_item, items_to_parse))
                
                for obj_uuid, obj in results:
                    if obj:
                        game_objects[obj_uuid] = obj
                        self.parsed_objects[obj_uuid] = obj
                        self.nr_parsed += 1
                    else:
                        self.faulty_objects += 1
            if reuse is not None:
                reuse.stats.reused_properties += sum(
                    item[3].reused for item in items_to_parse if item[3] is not None
                )
        
        if self.faulty_objects > 0:
            # Always told, also with the errors switched off; the switch stays as it was.
            was_on = ArkSaveLogger.is_log_level_on(ArkSaveLogger.LogTypes.ERROR)
            ArkSaveLogger.set_log_level(ArkSaveLogger.LogTypes.ERROR, True)
            ArkSaveLogger.error_log(f"{self.faulty_objects} objects could not be parsed, if possible, please report this to the developers.")
            ArkSaveLogger.set_log_level(ArkSaveLogger.LogTypes.ERROR, was_on)
        
        return game_objects

    def reset_caching(self):
        self.parsed_objects.clear()

    @staticmethod
    def read_locations(header_data: 'ArkBinaryParser') -> list:
        parts = []

        num_parts = header_data.read_uint32()
        ArkSaveLogger.save_log(f"Number of header locations: {num_parts}")

        for _ in range(num_parts):
            part = header_data.read_string()
            if not part.endswith("_WP"):
                parts.append(HeaderLocation(part))
            header_data.validate_uint32(0xFFFFFFFF)
        return parts

    @staticmethod
    def byte_array_to_uuid(byte_array: bytes) -> uuid.UUID:
        return _fast_uuid_from_bytes(byte_array)

    @staticmethod
    def uuid_to_byte_array(obj_uuid: uuid.UUID) -> bytes:
        return obj_uuid.bytes

    @staticmethod
    def parse_as_predefined_object(obj_uuid, class_name, byte_buffer: ArkBinaryParser,
                                   selected_property_names: Optional[Collection[str]] = None,
                                   property_reuse: Optional[PropertyReuse] = None,
                                   failed_parses: Optional[Dict[str, int]] = None):
        if failed_parses is None:
            failed_parses = {}
        try:
            obj = ArkGameObject(obj_uuid, class_name, byte_buffer,
                                selected_property_names=selected_property_names,
                                property_reuse=property_reuse)
            # Lets a later parse of an updated save recognise this object as unchanged.
            obj._binary_digest = binary_digest(byte_buffer.byte_buffer)
            return obj
        except Exception as e:
            reraise = False
            if "/Game/" in class_name or "/Script/" in class_name:
                if ArkSaveLogger._allow_invalid_objects is False:
                    byte_buffer.find_names(type=2)
                    byte_buffer.structured_print(to_default_file=True)
                    ArkSaveLogger.error_log(f"Error parsing object {obj_uuid} of type {class_name}: {e}")
                    reraise = True
                
                ArkSaveLogger.warning_log(f"Error parsing object {obj_uuid} of type {class_name}, skipping...")
            else:
                byte_buffer.structured_print(to_default_file=True)
                if ArkSaveLogger._allow_invalid_mod_objects is False:
                    byte_buffer.find_names(type=2)
                    ArkSaveLogger.error_log(f"Error parsing mod object {obj_uuid} of type {class_name}: {e}")
                    reraise = True
                ArkSaveLogger.warning_log(f"Error parsing non-standard object of type {class_name}")

                # input("Press Enter to continue...")

            # Notify any registered debug handler (e.g. the testbench dumper).
            ArkSaveLogger._notify_object_failure(obj_uuid, class_name, byte_buffer, e, kind="game")

            failed_parses[class_name] = failed_parses.get(class_name, 0) + 1
            ArkSaveLogger.warning_log(f"Failed parses for this class: {failed_parses[class_name]}")

            if failed_parses[class_name] == 1:
                ArkSaveLogger.error_log("Reparsing with logging:")
                was_on = ArkSaveLogger.is_log_level_on(ArkSaveLogger.LogTypes.PARSER)
                ArkSaveLogger.set_log_level(ArkSaveLogger.LogTypes.PARSER, True)
                try:
                    ArkGameObject(obj_uuid, class_name, byte_buffer,
                                  selected_property_names=selected_property_names)
                except Exception as _:
                    ArkSaveLogger.set_log_level(ArkSaveLogger.LogTypes.PARSER, False)
                    ArkSaveLogger.open_hex_view(True)
                finally:
                    ArkSaveLogger.set_log_level(ArkSaveLogger.LogTypes.PARSER, was_on)

            if reraise:
                raise Exception(f"Error parsing object {obj_uuid} of type {class_name}: {e}")

        return None
