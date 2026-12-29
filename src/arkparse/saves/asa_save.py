import math
from pathlib import Path
from typing import Dict, Optional, Collection
import uuid

from arkparse.logging import ArkSaveLogger

from arkparse.parsing.game_object_reader_configuration import GameObjectReaderConfiguration
from arkparse.parsing.ark_binary_parser import ArkBinaryParser
from arkparse.object_model.misc.__parsed_object_base import ParsedObjectBase
from arkparse.enums import ArkMap
from arkparse.object_model.ark_game_object import ArkGameObject
from .save_connection import SaveConnection, object_parser
from .save_context import SaveContext
from .save_reuse import SaveReuse, ReuseStats
from arkparse.parsing.struct.actor_transform import ActorTransform
from .hibernation import HibernationStore

_ACTOR_TRANSFORM_SIZE = 7 * 8


def _is_full_parse(config: GameObjectReaderConfiguration) -> bool:
    return (
        config.uuid_filter is None
        and config.blueprint_name_filter is None
        and not config.property_names
        and not config.selected_property_names
        and not config.excluded_property_names
    )

class AsaSave:
    # Populate manually if constructor parameter use_connection is False
    

    def __init__(self, path: Path = None, contents: bytes = None, read_only: bool = False, use_connection: bool = True, map: ArkMap = None,
                 previous_save: Optional["AsaSave"] = None, reuse_properties: bool = True):
        """
        previous_save: an earlier parse of the same save (e.g. the previous
            autosave). Objects whose binary is unchanged are taken over from it
            instead of being parsed again, and changed objects reuse their
            unchanged properties (unless `reuse_properties` is False); see
            arkparse.saves.save_reuse. Only objects `previous_save` has already
            parsed can be reused, so parse it fully first for the most benefit.
            Its database isn't read, so it may be closed. The new save holds on
            to `previous_save` until it has parsed all objects (an unfiltered
            `get_game_objects()`) or `release_previous_save()` is called.
            Adopted objects share their parsed property values with
            `previous_save`; treat those as read-only (arkparse's own editing
            goes through the binary and a reparse). Requires `use_connection`.
        """

        self.save_context = SaveContext()
        self.parsed_objects: Dict[uuid.UUID, ArkGameObject] = {}
        if map is None and previous_save is not None:
            map = previous_save._map
        self._map = map
        self._failed_parses: Dict[str, int] = {}
        self._reuse: Optional[SaveReuse] = None
        self._reuse_stats: Optional[ReuseStats] = None
        # Bytes the actor transforms were parsed from, so a later save can reuse them.
        self._actor_transforms_source: Optional[bytes] = None

        # Populate manually if constructor parameter use_connection is False
        self.custom_value_GameModeCustomBytes: Optional['ArkBinaryParser'] = None
        self.custom_value_SaveHeader: Optional['ArkBinaryParser'] = None
        self.custom_value_ActorTransforms: Optional['ArkBinaryParser'] = None
        self.game_obj_binaries: Optional['Dict[uuid.UUID, Optional[bytes]]'] = None
        self.all_classes: Optional['list[str]'] = None
        self.containers: Optional[Dict[uuid.UUID, ArkGameObject]] = None
        self._hibernation_store: Optional[HibernationStore] = None
        self._containers_by_inventory: Optional[Dict[uuid.UUID, ArkGameObject]] = None

        self.profile_data_in_db = False
        self.save_dir = path.parent if path is not None else None
        self.save_connection = None
        if use_connection:
            self.save_connection = SaveConnection(save_context=self.save_context, path=path, contents=contents, read_only=read_only)
            if previous_save is not None:
                self._attach_previous_save(previous_save, reuse_properties)
            self.initialize()

    def __del__(self):
        self.close()

    def _attach_previous_save(self, previous_save: "AsaSave", reuse_properties: bool):
        # Only one generation is kept: the previous save drops its own predecessor,
        # so reparsing a series of saves doesn't chain them all in memory.
        previous_save.release_previous_save()
        reuse = SaveReuse(previous_save, self.save_context, reuse_properties=reuse_properties)
        self._reuse_stats = reuse.stats
        if reuse.enabled:
            self._reuse = reuse
            self.save_connection.reuse = reuse

    def release_previous_save(self):
        """Stop reusing the previous save and drop the reference to it."""
        # getattr: also runs from __del__ -> close() on a partially constructed save.
        reuse = getattr(self, "_reuse", None)
        if reuse is not None:
            reuse.release()
            self._reuse = None
        connection = getattr(self, "save_connection", None)
        if connection is not None:
            connection.reuse = None

    @property
    def reuse_stats(self) -> Optional[ReuseStats]:
        """What was taken over from `previous_save` (None if none was given)."""
        return self._reuse_stats

    def set_map(self, map: ArkMap):
        self._map = map

    @property
    def map(self) -> Optional[ArkMap]:
        if self._map is None:
            raise ValueError("Map not set for save")
        return self._map

    def set_max_workers(self, max_workers: int):
        if self.save_connection is not None:
            self.save_connection.set_max_workers(max_workers)

    def get_bytes(self) -> Optional[bytes]:
        if self.save_connection is not None:
            return self.save_connection.get_bytes()
        return None

    @property
    def faulty_objects(self) -> Dict[uuid.UUID, ArkGameObject]:
        if self.save_connection is not None:
            return self.save_connection.faulty_objects
        return 0

    def initialize(self):
        self.read_actor_locations()
        self.profile_data_in_db = self.profile_data_in_saves()
        self._get_game_time_params()

    # Markers of the embedded profile/tribe store inside GameModeCustomBytes.
    _TRIBE_STORE_MARKER = b"/Script/ShooterGame.PrimalTribeData"
    _PLAYER_STORE_MARKER = b"PrimalPlayerDataBP.PrimalPlayerDataBP_C"

    def profile_data_in_saves(self) -> bool:
        parser: ArkBinaryParser = self.get_custom_value("GameModeCustomBytes")
        if parser is None:
            ArkSaveLogger.save_log("No GameModeCustomBytes in the save, profile data not in saves")
            return False

        if len(parser.byte_buffer) < 30:
            ArkSaveLogger.save_log("GameModeCustomBytes is too short, profile data not in saves")
            return False

        # A large GameModeCustomBytes does not by itself mean the profile/tribe
        # store lives in the save: some saves use it for unrelated data (player
        # name registries, ...). Only the store markers are conclusive.
        buffer = bytes(parser.byte_buffer)
        if self._TRIBE_STORE_MARKER not in buffer and self._PLAYER_STORE_MARKER not in buffer:
            ArkSaveLogger.save_log(
                "GameModeCustomBytes contains no player/tribe store markers, profile data not in saves"
            )
            return False

        return True

    def get_class_of_uuid(self, obj_uuid: uuid.UUID) -> Optional[str]:
        return self.save_connection.get_class_of_uuid(obj_uuid)

    def _get_game_time_params(self):
        config: GameObjectReaderConfiguration = GameObjectReaderConfiguration()
        config.blueprint_name_filter = lambda name: name is not None and "daycycle" in name.lower()
        config.include_hibernated = False

        objs = self.get_game_objects(config)

        current_time = 0
        current_day = 0

        # Prefer the day cycle that carries a day number. The number is left out of
        # the save while it is still 0 (the first day), so a day cycle with only a
        # time of day still counts.
        day_cycles = [obj for obj in objs.values() if obj.get_property_value("CurrentTime", None) is not None]
        day_cycles.sort(key=lambda obj: obj.get_property_value("theDayNumberToMakeSerilizationWork", None) is None)
        if day_cycles:
            current_time = day_cycles[0].get_property_value("CurrentTime")
            current_day = day_cycles[0].get_property_value("theDayNumberToMakeSerilizationWork", 0)

        self.save_context.current_time = current_time
        self.save_context.current_day = current_day

        ArkSaveLogger.save_log(f"Current time: {self.save_context.current_time}, current day: {self.save_context.current_day}")

    def get_game_time_readable_string(self):
        current_hours = str(max(0, math.floor(self.save_context.current_time / 3600)))
        if len(current_hours) < 2:
            current_hours = f"0{current_hours}"
        remaining: float = (self.save_context.current_time % 3600)
        current_minutes = str(max(0, math.floor(remaining / 60)))
        if len(current_minutes) < 2:
            current_minutes = f"0{current_minutes}"
        current_seconds = str(max(0, math.floor(remaining % 60)))
        if len(current_seconds) < 2:
            current_seconds = f"0{current_seconds}"
        return f"Day {self.save_context.current_day}, {current_hours}:{current_minutes}:{current_seconds}"
    
    def get_container_of_inventory(self, inv_uuid: uuid.UUID) -> ArkGameObject:
        if self.containers is None:
            ArkSaveLogger.save_log("Fetching all containers with MyInventoryComponent property")
            config = GameObjectReaderConfiguration()
            config.property_names = ["MyInventoryComponent"]
            self.containers = self.get_game_objects(config)
            ArkSaveLogger.save_log(f"Found {len(self.containers)} containers with MyInventoryComponent property")
            self._containers_by_inventory = None

        if self._containers_by_inventory is None:
            self._containers_by_inventory = {}
            for _, container in self.containers.items():
                inventory = container.get_property_value("MyInventoryComponent")
                if inventory is not None:
                    self._containers_by_inventory.setdefault(uuid.UUID(inventory.value), container)

        return self._containers_by_inventory.get(inv_uuid)

    def read_actor_locations(self):
        actor_transforms = self.get_custom_value("ActorTransforms")
        ArkSaveLogger.save_log("Actor transforms table retrieved")
        if actor_transforms:
            result = None
            if self._reuse is not None:
                result = self._reuse.read_actor_transforms(actor_transforms)
            if result is None:
                result = actor_transforms.read_actor_transforms()
            at, atp = result
            self.save_context.actor_transforms = at
            self.save_context.actor_transform_positions = atp
            self._actor_transforms_source = actor_transforms.byte_buffer
            self._place_hibernated_objects()
        # print(f"Length of actor transforms: {len(self.save_context.actor_transforms)}")

    def get_actor_transform(self, uuid: uuid.UUID):
        if uuid in self.save_context.actor_transforms:
            return self.save_context.actor_transforms[uuid]
        ArkSaveLogger.error_log(f"Actor transform for {uuid} not found")
        return None

    def find_in_header(self, byte_sequence: bytes) -> Optional[int]:
        header_data = self.get_custom_value("SaveHeader")
        if not header_data:
            return None

        positions = header_data.find_byte_sequence(byte_sequence, adjust_offset=0)
        if not positions:
            print(f"Byte sequence {byte_sequence} not found in header")
            return None

        ArkSaveLogger.save_log(f"Found byte sequence in header at position {positions}")
        header_data.set_position(positions[0])
        ArkSaveLogger.set_file(header_data, "header.bin")
        ArkSaveLogger.open_hex_view(True)
        return None

    def add_name_to_name_table(self, name: str, id: Optional[int] = None):
        if self.save_connection is not None:
            new_id = self.save_connection.add_name_to_name_table(name, id)
            return new_id

    def get_parser_for_game_object(self, obj_uuid: uuid.UUID) -> Optional[ArkBinaryParser]:
        if self.game_obj_binaries is not None and obj_uuid in self.game_obj_binaries:
            return object_parser(self.game_obj_binaries[obj_uuid], self.save_context)
        if self.save_connection is not None:
            try:
                return self.save_connection.get_parser_for_game_object(obj_uuid)
            except ValueError:
                if self._hibernation_store is not None and self.is_hibernated(obj_uuid):
                    obj = self._hibernation_store.objects[obj_uuid]
                    raise ValueError(f"{obj.blueprint} ({obj_uuid}) is in the hibernation store: "
                                     f"it can be read, not edited") from None
                raise
        return None
    
    def find_value_in_game_table_objects(self, value: bytes):
        if self.save_connection is not None:
            self.save_connection.find_value_in_game_table_objects(value)
            
    def find_value_in_custom_tables(self, value: bytes):
        if self.save_connection is not None:
            self.save_connection.find_value_in_custom_tables(value)

    def replace_value_in_custom_tables(self, search: bytes, replace: bytes):
        if self.save_connection is not None:
            self.save_connection.replace_value_in_custom_tables(search, replace)

    def get_obj_uuids(self) -> Collection[uuid.UUID]:
        if self.game_obj_binaries is not None:
            return list(self.game_obj_binaries.keys())
        if self.save_connection is not None:
            return self.save_connection.get_obj_uuids()
        return []
    
    def print_tables_and_sizes(self):
        if self.save_connection is not None:
            self.save_connection.print_tables_and_sizes()

    def print_custom_table_sizes(self):
        if self.save_connection is not None:
            self.save_connection.print_custom_table_sizes()
    
    def is_in_db(self, obj_uuid: uuid.UUID) -> bool:
        if self.game_obj_binaries is not None and obj_uuid in self.game_obj_binaries:
            return True
        if self.save_connection is not None:
            return self.save_connection.is_in_db(obj_uuid)
        return False
    
    def add_to_db(self, obj: ParsedObjectBase):
        self.add_obj_to_db(obj.object.uuid, obj.binary.byte_buffer)
        
    def add_obj_to_db(self, obj_uuid: uuid.UUID, obj_data: bytes):
        if self.save_connection is not None:
            self.save_connection.add_obj_to_db(obj_uuid, obj_data)

    def modify_game_obj(self, obj_uuid: uuid.UUID, obj_data: bytes):
        if self.save_connection is not None:
            self.save_connection.modify_game_obj(obj_uuid, obj_data)

    def remove_obj_from_db(self, obj_uuid: uuid.UUID):
        if self.save_connection is not None:
            self.save_connection.remove_obj_from_db(obj_uuid)

    def add_actor_transform(self, uuid: uuid.UUID, binary_data: bytes, no_store: bool = False):
        if self.save_connection is not None:
            self.save_connection.add_actor_transform(uuid, binary_data, no_store)

    def add_actor_transforms(self, new_actor_transforms: bytes):
        if self.save_connection is not None:
            self.save_connection.add_actor_transforms(new_actor_transforms)

    def modify_actor_transform(self, uuid: uuid.UUID, binary_data: bytes):
        if self.save_connection is not None and self.save_connection.modify_actor_transform(uuid, binary_data):
            self._update_actor_transform_in_memory(uuid, binary_data)

    def _update_actor_transform_in_memory(self, obj_uuid: uuid.UUID, binary_data: bytes):
        """Make a transform written to the database visible without rereading
        every transform: in the save context and on parsed objects."""
        transform = ActorTransform(ArkBinaryParser(binary_data, self.save_context))
        self.save_context.actor_transforms[obj_uuid] = transform
        caches = [self.parsed_objects]
        if self.save_connection is not None:
            caches.append(self.save_connection.parsed_objects)
        for cache in caches:
            obj = cache.get(obj_uuid)
            if obj is not None:
                obj.location = transform

        # A later save reusing this one compares its records against these bytes,
        # so they must keep matching the transforms in memory.
        source = self._actor_transforms_source
        position = self.save_context.actor_transform_positions.get(obj_uuid)
        if source is None or position is None:
            return
        if len(binary_data) != _ACTOR_TRANSFORM_SIZE:
            self._actor_transforms_source = None
            return
        if not isinstance(source, bytearray):
            source = self._actor_transforms_source = bytearray(source)
        source[position + 16:position + 16 + _ACTOR_TRANSFORM_SIZE] = binary_data

    def store_db(self, path: Path):
        if self.save_connection is not None:
            self.save_connection.store_db(path)

    def get_save_binary_size(self) -> int:
        if self.save_connection is not None:
            return self.save_connection.get_save_binary_size()
        return 0

    def reset_caching(self):
        self.parsed_objects.clear()
        # Parsed objects too: made again when they are asked for.
        self.containers = None
        self._containers_by_inventory = None
        if self.save_connection is not None:
            self.save_connection.reset_caching()

    def get_game_objects(self, reader_config: GameObjectReaderConfiguration = GameObjectReaderConfiguration()) -> Dict[uuid.UUID, 'ArkGameObject']:
        if self.parsed_objects is not None and len(self.parsed_objects) > 0:
            return self.parsed_objects
        else:
            if self.save_connection is not None:
                objects = self.save_connection.get_game_objects(reader_config)
                if self._reuse is not None and _is_full_parse(reader_config):
                    # Everything is parsed now; nothing left to take from the previous save.
                    self.release_previous_save()
                hibernated = self._hibernated_objects_for(reader_config)
                if hibernated:
                    objects = dict(objects)
                    for obj_uuid, obj in hibernated.items():
                        objects.setdefault(obj_uuid, obj)
                return objects
            return {}
    
    def get_all_present_classes(self):
        if self.all_classes is not None:
            return self.all_classes
        else:
            if self.save_connection is not None:
                return self.save_connection.get_all_present_classes()
            return None

    def get_game_object_by_id(
        self,
        obj_uuid: uuid.UUID,
        reparse: bool = False,
        selected_property_names: Optional[Collection[str]] = None,
    ) -> Optional['ArkGameObject']:
        requested_selected = (
            frozenset(selected_property_names)
            if selected_property_names
            else None
        )
        cached_obj = self.parsed_objects.get(obj_uuid)
        if cached_obj is not None and not reparse:
            cached_selected = getattr(cached_obj, "_selected_property_names", None)
            if (
                requested_selected is None and cached_selected is None
            ) or (
                requested_selected is not None
                and (cached_selected is None or requested_selected.issubset(cached_selected))
            ):
                return cached_obj
        if self.game_obj_binaries is not None and obj_uuid in self.game_obj_binaries:
            bin = self.game_obj_binaries[obj_uuid]
            reader = object_parser(bin, self.save_context)
            obj = SaveConnection.parse_as_predefined_object(
                obj_uuid,
                reader.read_name(),
                reader,
                selected_property_names=requested_selected,
                failed_parses=self._failed_parses,
            )
            if obj:
                self.parsed_objects[obj_uuid] = obj
            return obj

        hibernated = self.get_hibernation_store().get(obj_uuid)
        if hibernated is not None:
            return hibernated.object

        if self.save_connection is not None:
            return self.save_connection.get_game_object_by_id(
                obj_uuid,
                reparse,
                selected_property_names=requested_selected,
            )
        return None

    # ------------------------------------------------------------------ #
    # Hibernation store (building pieces taken out of the world)          #
    # ------------------------------------------------------------------ #
    def _game_object_names(self) -> Dict[str, uuid.UUID]:
        """Object name ("Floor_Stone_C_2135385108") -> UUID of the game table objects,
        read from the object headers only (no properties)."""
        result: Dict[str, uuid.UUID] = {}

        def add(obj_uuid: uuid.UUID, binary: bytes):
            try:
                reader = object_parser(binary, self.save_context)
                _, string_name, string_names, _ = ArkGameObject.read_name(obj_uuid, reader)
                if string_name:
                    names = string_names
                else:
                    reader.read_uint32()
                    names, _ = reader.read_names(reader.read_int())
                if names and str(names[0]) not in result:
                    result[str(names[0])] = obj_uuid
            except Exception:
                pass

        with self.save_context.unknown_names_allowed():
            if self.game_obj_binaries:
                for obj_uuid, binary in self.game_obj_binaries.items():
                    if binary is not None:
                        add(obj_uuid, binary)
            elif self.save_connection is not None:
                with self.save_connection.connection as conn:
                    for key, binary in conn.execute("SELECT key, value FROM game"):
                        add(SaveConnection.byte_array_to_uuid(key), binary)
        return result

    def get_hibernation_store(self, strict: bool = False) -> HibernationStore:
        """Reads (once) the hibernation store of the save. Its objects also get
        an entry in the actor transforms, like the game table objects.

        A store that could not be read entirely keeps what could be read and
        reports why (found, is_complete, read_error, object_errors, property_errors,
        error_summary()); with strict=True, HibernationFormatError is raised instead."""
        if self._hibernation_store is None:
            parser = self.get_custom_value("GameModeCustomBytes")
            data = bytes(parser.byte_buffer) if parser is not None else b""
            offset = HibernationStore.find(data) if data else None
            if offset is None:
                self._hibernation_store = HibernationStore(b"", self.save_context.get_name, offset=None)
            else:
                live_names: Optional[Dict[str, uuid.UUID]] = None

                def resolve(name: str) -> Optional[uuid.UUID]:
                    nonlocal live_names
                    if live_names is None:
                        live_names = self._game_object_names()
                    return live_names.get(name)

                # Read errors are kept by the store itself (see HibernationStore.is_complete).
                self._hibernation_store = HibernationStore(data, self.save_context.get_name, resolve, offset)
            self._place_hibernated_objects()
            ArkSaveLogger.save_log(f"Hibernation store: {len(self._hibernation_store)} objects")
        if strict:
            self._hibernation_store.raise_on_error()
        return self._hibernation_store

    def _place_hibernated_objects(self) -> None:
        """Give the hibernated objects (once read) an entry in the actor transforms."""
        if self._hibernation_store is None or not self._hibernation_store.objects:
            return
        if self.save_context.actor_transforms is None:
            self.save_context.actor_transforms = {}
        for obj_uuid, hibernated in self._hibernation_store.all_objects().items():
            self.save_context.actor_transforms.setdefault(obj_uuid, hibernated.location)

    def get_hibernated_objects(self) -> Dict[uuid.UUID, ArkGameObject]:
        return {obj_uuid: h.object for obj_uuid, h in self.get_hibernation_store().all_objects().items()}

    def is_hibernated(self, obj_uuid: uuid.UUID) -> bool:
        return self.get_hibernation_store().get(obj_uuid) is not None

    def register_hibernated_objects(self) -> int:
        """Adds the hibernated objects to `parsed_objects` (for callers that fill
        `parsed_objects` themselves, e.g. with use_connection=False). Returns how many."""
        objects = self.get_hibernated_objects()
        for obj_uuid, obj in objects.items():
            self.parsed_objects.setdefault(obj_uuid, obj)
        return len(objects)

    def _hibernated_objects_for(self, reader_config: GameObjectReaderConfiguration) -> Dict[uuid.UUID, ArkGameObject]:
        result: Dict[uuid.UUID, ArkGameObject] = {}
        if not getattr(reader_config, "include_hibernated", True):
            return result
        for obj_uuid, obj in self.get_hibernated_objects().items():
            if reader_config.uuid_filter and not reader_config.uuid_filter(obj_uuid):
                continue
            if reader_config.blueprint_name_filter and not reader_config.blueprint_name_filter(obj.blueprint):
                continue
            if reader_config.property_names and not any(obj.has_property(n) for n in reader_config.property_names):
                continue
            if reader_config.excluded_property_names and any(obj.has_property(n) for n in reader_config.excluded_property_names):
                continue
            result[obj_uuid] = obj
        return result

    def get_custom_value(self, key: str) -> Optional['ArkBinaryParser']:
        if "GameModeCustomBytes" in key and self.custom_value_GameModeCustomBytes is not None:
            return self.custom_value_GameModeCustomBytes
        if "SaveHeader" in key and self.custom_value_SaveHeader is not None:
            return self.custom_value_SaveHeader
        if "ActorTransforms" in key and self.custom_value_ActorTransforms is not None:
            return self.custom_value_ActorTransforms

        if self.save_connection is not None:
            return self.save_connection.get_custom_value(key)
        return None

    def close(self):
        self.release_previous_save()
        if self.save_connection is not None:
            self.save_connection.close()
