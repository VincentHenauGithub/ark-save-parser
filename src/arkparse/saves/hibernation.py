"""Reader for the hibernation store of ARK: Survival Ascended saves.

Recent ASA versions take building pieces that no player has been near for a
while out of the world: they are no longer rows of the `game` table, but records
of a store appended to the `GameModeCustomBytes` custom value, after the
player/tribe store. A save written while nobody was near a base can therefore
hold most of that base only there.

Layout (all integers little endian):

    int32   version                     (10 and 15 in the saves seen so far)
    uint32  magic                       0xCCAA1122
    int32   N, N x FString              class paths of the hibernated objects
    int32   N, N x int32                class ids (1-based, used by the summaries)
    int32   N, N x uint8                per-class flag (always 1 so far; not in
                                        version 10)
    int32   A, A x (uint32 name id, uint32 number, int32 index)
                                        object names the records refer to (the
                                        "imports"): name id is a key of the save
                                        header name table, the number is the FName
                                        number (shown as name_<number - 1>)
    int32   L, L x (uint32 name id, uint32 number)
                                        local name table of the serialized objects
    int32   R, R x record

    record:
        double x, y, z                  location
        float  unknown                  (1.2, 1.0, 0.4, 0.2 or 0 so far)
        int32  header size, header
        int32  object size, object
        tail                            version 15: summary (class id, team, last
                                        ally range time, decay period, yaw,
                                        StructureID, linked StructureIDs, ...,
                                        redundant with the object, see
                                        HibernationSummary); version 10: only the
                                        class id (int32)

    header (object size > 0):
        int32  5, int32 522, int32 1018 (archive versions; 1013 in version 10)
        int32  import count, import count x int32 (indices into the A names)

    object: serialized as in a cryopod, then compressed with the "wildcard" scheme
        (no zlib); names are uint16 indices into the L names + uint32 number.

        uint32 object count (1 for most building pieces; 2 for a painted sign:
               the sign and its painting component; 2 or more for a dino: the dino,
               its status component, ...), then for each object a header (UUID,
               class, 0, names, section, has-transform + location and rotation as
               floats, offset of its properties, 0). Each object's properties start
               with a control byte and end with (1, UUID); an int32 may follow
               between two objects (1, in version 10), and an int32 0 follows the
               last one when there are several. Object references are int32: a
               negative value is an import (-1 = first import), a positive value an
               object of the same record (1 = first). The objects after the first
               are its components (HibernationStore.components).

    A record with an empty object (version 10: about two thirds of the wild
    dinos) is compact: its header is a block of 51 or 76 bytes holding unknown
    flags and values, then the location again and the yaw (doubles). It has no
    UUID and no properties; it is kept as a CompactRecord (class, location, raw
    block).

The objects are turned into regular ArkGameObject instances (read only: they
have no binary in the game table), so the object model classes (Structure,
Dino, ...) work on them unchanged.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple
from uuid import UUID

from arkparse.logging import ArkSaveLogger
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.parsing.ark_binary_parser import ArkBinaryParser
from arkparse.parsing.ark_property import ArkProperty
from arkparse.parsing.ark_property_container import ArkPropertyContainer
from arkparse.parsing.ark_value_type import ArkValueType
from arkparse.parsing.struct.actor_transform import ActorTransform
from arkparse.parsing.struct.ark_rotator import ArkRotator
from arkparse.parsing.struct.ark_vector import ArkVector
from arkparse.parsing.struct.object_reference import ObjectReference

HIBERNATION_MAGIC = 0xCCAA1122
_MAGIC_BYTES = struct.pack("<I", HIBERNATION_MAGIC)

# EPropertyTagFlags (UE 5.4+ tagged property format)
_TAG_HAS_ARRAY_INDEX = 0x01
_TAG_HAS_PROPERTY_GUID = 0x02
_TAG_HAS_PROPERTY_EXTENSIONS = 0x04
_TAG_BOOL_TRUE = 0x10


class HibernationFormatError(Exception):
    pass


def _fname_str(name: str, number: int) -> str:
    return name if number == 0 else f"{name}_{number - 1}"


@dataclass
class HibernationSummary:
    """Fixed-size summary the game keeps next to each hibernated object.

    Everything it holds is also in the object itself; it is kept for
    completeness (and to read the StructureIDs of linked pieces)."""
    class_id: int
    targeting_team: int
    last_in_ally_range_time: float
    decay_period: float  # seconds (36 days for stone, 24 for wood, ...)
    yaw: float
    flags: Tuple[int, int]
    structure_id: int
    linked_structure_ids: List[int] = field(default_factory=list)
    placed_on_floor_structure_ids: List[int] = field(default_factory=list)
    raw: bytes = b""


@dataclass
class HibernatedSubobject:
    """A component serialized with its actor (the painting of a painted sign)."""
    uuid: UUID
    properties: List[ArkProperty]

    def get_property_value(self, name: str, default=None):
        for prop in self.properties:
            if prop.name == name:
                return prop.value
        return default


@dataclass
class HibernatedObject:
    uuid: UUID
    blueprint: str
    name: str
    location: ActorTransform
    object: ArkGameObject
    imports: List[str]  # objects and classes the object refers to
    unresolved_references: List[str] = field(default_factory=list)
    summary: Optional[HibernationSummary] = None  # None in version 10 stores
    subobjects: List[HibernatedSubobject] = field(default_factory=list)
    # Objects serialized with this one, with a header of their own (the status
    # component of a dino, the painting of a sign): entries of HibernationStore.components.
    components: List[UUID] = field(default_factory=list)
    owner: Optional[UUID] = None  # for a component: the object it belongs to


@dataclass
class CompactRecord:
    """A record without object (see the module documentation): a wild dino the
    game keeps as its class and transform only."""
    blueprint: str
    location: ActorTransform
    raw: bytes  # the record header block (flags and values not decoded)


class _Reader:
    __slots__ = ("b", "p", "names", "imports", "unresolved", "resolve", "errors", "locals")

    def __init__(self, data: bytes, names: List[str], imports: List[Tuple[str, str, bool]],
                 resolve: Callable[[str], Optional[UUID]]):
        self.locals: List[UUID] = []  # the objects of the record, for positive references
        self.b = data
        self.p = 0
        self.names = names
        self.imports = imports
        self.unresolved: List[str] = []
        self.resolve = resolve
        self.errors: List[str] = []

    def _unpack(self, fmt: str, size: int):
        v = struct.unpack_from(fmt, self.b, self.p)[0]
        self.p += size
        return v

    def u8(self) -> int: return self._unpack("<B", 1)
    def i8(self) -> int: return self._unpack("<b", 1)
    def u16(self) -> int: return self._unpack("<H", 2)
    def i16(self) -> int: return self._unpack("<h", 2)
    def i32(self) -> int: return self._unpack("<i", 4)
    def u32(self) -> int: return self._unpack("<I", 4)
    def i64(self) -> int: return self._unpack("<q", 8)
    def u64(self) -> int: return self._unpack("<Q", 8)
    def f32(self) -> float: return self._unpack("<f", 4)
    def f64(self) -> float: return self._unpack("<d", 8)

    def guid(self) -> UUID:
        g = UUID(bytes=bytes(self.b[self.p:self.p + 16]))
        self.p += 16
        return g

    def fname(self) -> str:
        index = self.u16()
        number = self.u32()
        if index >= len(self.names):
            raise HibernationFormatError(f"Name index {index} out of range ({len(self.names)} names)")
        return _fname_str(self.names[index], number)

    def fstring(self) -> str:
        length = self.i32()
        if length == 0:
            return ""
        if length < 0:
            raw = bytes(self.b[self.p:self.p - 2 * length])
            self.p += -2 * length
            return raw.decode("utf-16-le").rstrip("\x00")
        raw = bytes(self.b[self.p:self.p + length])
        self.p += length
        return raw.decode("utf-8", errors="replace").rstrip("\x00")

    def type_name(self) -> Tuple[str, list]:
        name = self.fname()
        count = self.i32()
        return name, [self.type_name() for _ in range(count)]

    def object_reference(self) -> Optional[ObjectReference]:
        index = self.i32()
        ref = ObjectReference()
        if index == 0:
            # Null reference, read as the game table objects read it.
            ref.type = ObjectReference.TYPE_UNKNOWN
            ref.value = None
            return ref
        if index < 0 and -index - 1 < len(self.imports):
            name, path, is_class = self.imports[-index - 1]
            target = None if is_class else self.resolve(name)
            if target is not None:
                ref.type = ObjectReference.TYPE_UUID
                ref.value = str(target)
            elif is_class:
                # Class reference (structure skin, ...), written as the game table objects have it.
                ref.type = ObjectReference.TYPE_PATH
                ref.value = f"BlueprintGeneratedClass {path}" if path.endswith("_C") else path
            else:
                # An object the save no longer holds (destroyed piece, dead dino, ...).
                ref.type = ObjectReference.TYPE_PATH
                ref.value = name
                self.unresolved.append(name)
        elif 0 < index <= len(self.locals):
            # Another object of the same record (a dino's status component, itself).
            ref.type = ObjectReference.TYPE_UUID
            ref.value = str(self.locals[index - 1])
        else:
            ref.type = ObjectReference.TYPE_UNKNOWN
            ref.value = index
        return ref


def _value_type_name(type_name: str) -> str:
    vt = ArkValueType.from_name(type_name)
    return vt.name if vt is not None else type_name


def _read_value(r: _Reader, type_node: Tuple[str, list], size: int, tag_flags: int):
    """Reads one value of the given type (the cursor is moved by the caller
    to the end of the value, so a partial read is harmless)."""
    t, params = type_node
    if t == "BoolProperty":
        return bool(tag_flags & _TAG_BOOL_TRUE)
    if t == "IntProperty": return r.i32()
    if t == "UInt32Property": return r.u32()
    if t == "Int64Property": return r.i64()
    if t == "UInt64Property": return r.u64()
    if t == "Int16Property": return r.i16()
    if t == "UInt16Property": return r.u16()
    if t == "Int8Property": return r.i8()
    if t == "FloatProperty": return r.f32()
    if t == "DoubleProperty": return r.f64()
    if t == "StrProperty": return r.fstring()
    if t == "NameProperty": return r.fname()
    if t == "ObjectProperty":
        if size == 0:
            # Written without a value (HardLimitWildDinoToVolume of some wild dinos): null.
            ref = ObjectReference()
            ref.type = ObjectReference.TYPE_UNKNOWN
            ref.value = None
            return ref
        return r.object_reference()
    if t in ("ByteProperty", "EnumProperty"):
        # With an enum, the value is the enumerator name.
        if size == 6 or t == "EnumProperty":
            return r.fname()
        return r.u8()
    if t == "StructProperty":
        struct_name = params[0][0] if params else ""
        return _read_struct(r, struct_name, size)
    if t == "ArrayProperty":
        inner = params[0] if params else ("", [])
        count = r.i32()
        if count < 0 or count > len(r.b) - r.p:
            raise HibernationFormatError(f"invalid array length {count}")
        return [_read_array_element(r, inner) for _ in range(count)]
    raise HibernationFormatError(f"unsupported property type {t}")


def _read_array_element(r: _Reader, inner: Tuple[str, list]):
    t = inner[0]
    if t == "StructProperty":
        struct_name = inner[1][0][0] if inner[1] else ""
        return _read_struct(r, struct_name, -1)
    if t == "BoolProperty":
        return r.u8() != 0
    return _read_value(r, inner, -1, 0)


def _read_struct(r: _Reader, struct_name: str, size: int):
    if struct_name == "Vector":
        return ArkVector(x=r.f64(), y=r.f64(), z=r.f64())
    if struct_name == "Rotator":
        pitch, yaw, roll = r.f64(), r.f64(), r.f64()
        return ArkRotator(pitch=pitch, yaw=yaw, roll=roll)
    if struct_name == "Quat":
        return (r.f64(), r.f64(), r.f64(), r.f64())
    if struct_name in ("Guid", "UniqueNetIdRepl"):
        return r.guid() if struct_name == "Guid" else bytes(r.b[r.p:r.p + size])
    if struct_name == "LinearColor":
        return (r.f32(), r.f32(), r.f32(), r.f32())
    if struct_name == "Color":
        return (r.u8(), r.u8(), r.u8(), r.u8())
    container = ArkPropertyContainer()
    container.properties = _read_properties(r)
    return container


def _read_properties(r: _Reader) -> List[ArkProperty]:
    props: List[ArkProperty] = []
    while True:
        name = r.fname()
        if name == "None":
            return props
        type_node = r.type_name()
        size = r.i32()
        tag_flags = r.u8()
        array_index = r.i32() if tag_flags & _TAG_HAS_ARRAY_INDEX else 0
        if tag_flags & _TAG_HAS_PROPERTY_GUID:
            r.guid()
        if tag_flags & _TAG_HAS_PROPERTY_EXTENSIONS:
            r.u8()
        if size < 0 or r.p + size > len(r.b):
            raise HibernationFormatError(f"property {name} has an invalid size ({size})")
        start = r.p
        try:
            value = _read_value(r, type_node, size, tag_flags)
        except Exception as e:
            # Left out (and reported): keep going, the size tells where the next property starts.
            ArkSaveLogger.warning_log(f"Hibernation store: could not read {name} ({type_node[0]}): {e}")
            r.errors.append(f"property {name} ({type_node[0]}) left out: {e}")
            r.p = start + size
            continue
        if type_node[0] != "BoolProperty" and r.p != start + size:
            # The value was not as long as its tag says: it is damaged.
            r.errors.append(f"property {name} ({type_node[0]}) left out: {r.p - start} bytes read, {size} expected")
            r.p = start + size
            continue
        r.p = start + size
        prop = ArkProperty(name, _value_type_name(type_node[0]), array_index, 0, value)
        prop.nr_of_bytes = size
        props.append(prop)


class HibernationStore:
    """The hibernated objects of a save (see the module documentation)."""

    def __init__(self, data: bytes, get_name: Callable[[int], Optional[str]],
                 resolve_name: Optional[Callable[[str], Optional[UUID]]] = None,
                 offset: Optional[int] = None):
        self.version: Optional[int] = None
        self.classes: List[str] = []
        self.class_ids: List[int] = []
        self.class_flags: List[int] = []
        self.object_names: List[str] = []
        self.object_paths: List[str] = []
        self.local_names: List[str] = []
        self.objects: Dict[UUID, HibernatedObject] = {}
        self.compact: List[CompactRecord] = []  # records without object (see CompactRecord)
        # Objects serialized with a hibernated object (a dino's status component, the
        # painting of a sign), by UUID; their owner is HibernatedObject.owner.
        self.components: Dict[UUID, HibernatedObject] = {}
        self._external_resolve = resolve_name
        self._links_to: Optional[Dict[UUID, List[UUID]]] = None

        # Read state. A save without hibernation store has found == False; a store
        # that could not be read entirely has is_complete == False, with the reasons
        # below (what could still be read is in `objects`).
        self.found: bool = False
        self.read_error: Optional[str] = None       # the store stopped being readable
        self.object_errors: Dict[int, str] = {}     # record index -> why the object was skipped
        self.property_errors: Dict[int, List[str]] = {}  # record index -> properties kept as raw bytes
        self.expected_count: Optional[int] = None   # number of records the store announces

        if offset is None:
            offset = HibernationStore.find(data)
        if offset is None:
            return
        self.found = True
        try:
            self._parse(data, offset, get_name)
        except Exception as e:
            self.read_error = f"{type(e).__name__}: {e}"
        if not self.is_complete:
            ArkSaveLogger.error_log(f"Hibernation store not read entirely: {self.error_summary()}")

    @property
    def is_complete(self) -> bool:
        """True when every hibernated object was read (or the save has no store)."""
        return self.read_error is None and not self.object_errors and not self.property_errors

    def error_summary(self) -> Optional[str]:
        if self.is_complete:
            return None
        parts = []
        if self.read_error is not None:
            parts.append(self.read_error)
        if self.object_errors:
            index, error = next(iter(self.object_errors.items()))
            parts.append(f"{len(self.object_errors)} object(s) skipped (first: record {index}: {error})")
        if self.property_errors:
            index, errors = next(iter(self.property_errors.items()))
            parts.append(f"{len(self.property_errors)} object(s) with unreadable properties (first: record {index}: {errors[0]})")
        total = "?" if self.expected_count is None else self.expected_count
        parts.append(f"{len(self.objects)} of {total} objects read")
        return "; ".join(parts)

    def raise_on_error(self) -> None:
        """Raises HibernationFormatError when the store could not be read entirely."""
        if not self.is_complete:
            raise HibernationFormatError(self.error_summary())

    @staticmethod
    def find(data: bytes) -> Optional[int]:
        """Offset of the magic number, or None when the save has no hibernation store."""
        candidates = []
        pos = data.find(_MAGIC_BYTES)
        while pos >= 0:
            # The magic is followed by a plausible class count and a class path.
            if pos + 12 <= len(data):
                count, length = struct.unpack_from("<ii", data, pos + 4)
                if 0 <= count < 100000 and 0 < length < 1024 and data[pos + 12:pos + 13] == b"/":
                    return pos
            # Damaged store: the magic is still preceded by the store version.
            if pos >= 4 and 0 < struct.unpack_from("<i", data, pos - 4)[0] < 1000:
                candidates.append(pos)
            pos = data.find(_MAGIC_BYTES, pos + 1)
        # Reported as found (and unreadable) rather than as absent.
        return candidates[-1] if candidates else None

    def _parse(self, data: bytes, offset: int, get_name: Callable[[int], Optional[str]]):
        def name_of(name_id: int) -> str:
            name = get_name(name_id)
            if name is None:
                raise HibernationFormatError(f"Name id {name_id} not in the save name table")
            return name

        if offset >= 4:
            self.version = struct.unpack_from("<i", data, offset - 4)[0]
        p = offset + 4

        def i32():
            nonlocal p
            v = struct.unpack_from("<i", data, p)[0]
            p += 4
            return v

        def count_of(what: str, item_size: int) -> int:
            count = i32()
            if count < 0 or p + count * item_size > len(data):
                raise HibernationFormatError(f"invalid {what} count {count} at offset {p - 4}")
            return count

        count = count_of("class", 5)
        for _ in range(count):
            length = i32()
            if length <= 0 or length > 4096 or p + length > len(data):
                raise HibernationFormatError(f"invalid class name length {length} at offset {p - 4}")
            self.classes.append(data[p:p + length].rstrip(b"\x00").decode("utf-8", errors="replace"))
            p += length
        count = count_of("class id", 4)
        self.class_ids = list(struct.unpack_from(f"<{count}i", data, p)); p += 4 * count
        # The per-class flags (not in version 10): as many as classes, each 0 or 1.
        flag_count = struct.unpack_from("<i", data, p)[0] if p + 4 <= len(data) else -1
        if flag_count == len(self.classes) and set(data[p + 4:p + 4 + flag_count]) <= {0, 1}:
            count = count_of("class flag", 1)
            self.class_flags = list(data[p:p + count]); p += count

        count = count_of("object name", 12)
        for i in range(count):
            name_id, number, _index = struct.unpack_from("<IIi", data, p)
            p += 12
            # Object paths (".../Dragontopia_WP:PersistentLevel.Floor_Stone_C" + number) are
            # referred to by their object name ("Floor_Stone_C_2135385108"), as in the
            # names of the game objects; class paths (number 0) are kept whole.
            path = name_of(name_id)
            self.object_paths.append(path)
            self.object_names.append(_fname_str(path.split(".")[-1], number))

        count = count_of("local name", 8)
        for _ in range(count):
            name_id, number = struct.unpack_from("<II", data, p)
            p += 8
            self.local_names.append(_fname_str(name_of(name_id), number))

        record_count = count_of("record", 40)
        self.expected_count = record_count

        # Records are read one after the other: one that cannot be read stops the
        # reading (the position of the next one is unknown), the ones before it are kept.
        raw_records = []
        for index in range(record_count):
            start = p
            try:
                record, p = self._read_record(data, p)
            except Exception as e:
                self.read_error = f"record {index} of {record_count} (offset {start}) could not be read: {e}"
                break
            if isinstance(record, CompactRecord):
                self.compact.append(record)
            else:
                raw_records.append((index,) + record)
        if self.read_error is None and p != len(data):
            self.read_error = f"{len(data) - p} unexpected byte(s) after the last record (offset {p})"

        # First pass: names and UUIDs, so that references between hibernated
        # objects can be resolved to UUIDs in the second pass.
        decompressed = []
        own_names: Dict[str, UUID] = {}
        for index, location, imports, blob, class_id, summary in raw_records:
            try:
                inflated = ArkBinaryParser._wildcard_decompress(bytes(blob))
                r = _Reader(inflated, self.local_names, imports, lambda _n: None)
                r.u32()
                obj_uuid = r.guid()
                # The object name follows the class; read it now.
                r.fname(); r.u32()
                names = [r.fname() for _ in range(r.i32())]
            except Exception as e:
                self.object_errors[index] = f"{type(e).__name__}: {e}"
                continue
            decompressed.append((index, inflated, location, imports, class_id, summary))
            if names:
                own_names[names[0]] = obj_uuid

        def resolve(name: str) -> Optional[UUID]:
            if name in own_names:
                return own_names[name]
            if self._external_resolve is not None:
                return self._external_resolve(name)
            return None

        for index, inflated, location, imports, class_id, summary in decompressed:
            try:
                objects, property_errors = self._read_object(inflated, location, imports, class_id, summary, resolve)
            except Exception as e:
                self.object_errors[index] = f"{type(e).__name__}: {e}"
                continue
            duplicate = next((o.uuid for o in objects if o.uuid in self.objects or o.uuid in self.components), None)
            if duplicate is not None:
                self.object_errors[index] = f"duplicate object {duplicate}"
                continue
            self.objects[objects[0].uuid] = objects[0]
            for component in objects[1:]:
                self.components[component.uuid] = component
            if property_errors:
                self.property_errors[index] = property_errors

    def _read_record(self, data: bytes, p: int):
        """Reads the record at p; returns ((location, imports, object bytes, class id, summary)
        or a CompactRecord, next position)."""
        def check(condition: bool, message: str):
            if not condition:
                raise HibernationFormatError(message)

        check(p + 36 <= len(data), "truncated record")
        x, y, z, _unknown, header_size = struct.unpack_from("<dddfi", data, p)
        p += 32
        check(all(math.isfinite(v) and abs(v) < 1e8 for v in (x, y, z)), f"invalid location ({x}, {y}, {z})")
        check(0 < header_size <= 16 + 4 * max(len(self.object_names), 64)
              and p + header_size + 4 <= len(data), f"invalid header size {header_size}")
        header_bytes = data[p:p + header_size]
        p += header_size
        object_size = struct.unpack_from("<i", data, p)[0]
        p += 4
        check(0 <= object_size and p + object_size <= len(data), f"invalid object size {object_size}")
        blob = data[p:p + object_size]
        p += object_size

        if self.version is not None and self.version < 15:
            check(p + 4 <= len(data), "truncated record")
            class_id = struct.unpack_from("<i", data, p)[0]
            p += 4
            summary = None
        else:
            summary, p = self._read_summary(data, p)
            class_id = summary.class_id
        check(1 <= class_id <= len(self.classes), f"invalid class id {class_id}")

        if object_size == 0:
            # Compact record: the location again and the yaw follow the first 19 bytes.
            yaw = 0.0
            if header_size >= 51:
                hx, hy, hz, hyaw = struct.unpack_from("<dddd", header_bytes, 19)
                if abs(hx - x) < 1 and abs(hy - y) < 1 and abs(hz - z) < 1 and math.isfinite(hyaw):
                    yaw = hyaw
            transform = ActorTransform(vector=ArkVector(x=x, y=y, z=z), rotator=ArkRotator(pitch=0, yaw=yaw, roll=0))
            return CompactRecord(self.classes[class_id - 1], transform, bytes(header_bytes)), p

        check(header_size >= 16 and header_size % 4 == 0, f"invalid header size {header_size}")
        header = struct.unpack_from(f"<{header_size // 4}i", header_bytes)
        check(header[:2] == (5, 522) and 1000 <= header[2] < 1100, f"unknown record versions {header[:3]}")
        import_count = header[3]
        check(import_count == header_size // 4 - 4, f"invalid import count {import_count}")
        indices = header[4:4 + import_count]
        check(all(0 <= i < len(self.object_names) for i in indices), "import index out of range")
        imports = [(self.object_names[i], self.object_paths[i], self.object_names[i] == self.object_paths[i].split(".")[-1])
                   for i in indices]
        return ((x, y, z), imports, blob, class_id, summary), p

    def _read_summary(self, data: bytes, p: int) -> Tuple[HibernationSummary, int]:
        start = p
        class_id, team = struct.unpack_from("<ii", data, p); p += 8
        last_ally = struct.unpack_from("<d", data, p)[0]; p += 8
        decay, _z0, yaw, _a, _b = struct.unpack_from("<fifii", data, p); p += 20
        _c, flag1, flag2, _d, structure_id, _e = struct.unpack_from("<HBBiIi", data, p); p += 16
        n = struct.unpack_from("<i", data, p)[0]; p += 4
        if not 0 <= n <= 4096:
            raise HibernationFormatError(f"invalid linked structure count {n}")
        linked = list(struct.unpack_from(f"<{n}I", data, p)); p += 4 * n
        n = struct.unpack_from("<i", data, p)[0]; p += 4
        if not 0 <= n <= 4096:
            raise HibernationFormatError(f"invalid placed-on-floor structure count {n}")
        on_floor = list(struct.unpack_from(f"<{n}I", data, p)); p += 4 * n
        p += 12  # unknown (mostly zeros)
        if p > len(data):
            raise HibernationFormatError("truncated record summary")
        return HibernationSummary(class_id, team, last_ally, decay, yaw, (flag1, flag2), structure_id,
                                  linked, on_floor, bytes(data[start:p])), p

    def _read_object(self, inflated: bytes, location, imports: List[Tuple[str, str, bool]], class_id: int,
                     summary: Optional[HibernationSummary],
                     resolve: Callable[[str], Optional[UUID]]) -> Tuple[List[HibernatedObject], List[str]]:
        """Reads the objects of a record: the hibernated object first, then its
        components (each a HibernatedObject of its own)."""
        def check(condition: bool, message: str):
            if not condition:
                raise HibernationFormatError(message)

        r = _Reader(inflated, self.local_names, imports, resolve)
        object_count = r.u32()
        check(1 <= object_count <= 16, f"invalid object count {object_count}")

        headers = []
        for i in range(object_count):
            obj_uuid = r.guid()
            blueprint = r.fname()
            r.u32()  # 0
            name_count = r.i32()
            check(0 <= name_count <= 64, f"invalid name count {name_count}")
            names = [r.fname() for _ in range(name_count)]
            r.i32(); r.u16(); r.u16()  # section, unknown, 0
            rotation = ArkRotator()
            has_transform = r.u32() == 1
            if has_transform:
                fx, fy, fz = r.f32(), r.f32(), r.f32()  # location as floats (the record header has it as doubles)
                check(i > 0 or (abs(fx - location[0]) < 1 and abs(fy - location[1]) < 1 and abs(fz - location[2]) < 1),
                      "location does not match the record header")
                pitch, yaw, roll = r.f32(), r.f32(), r.f32()
                rotation = ArkRotator(pitch=pitch, yaw=yaw, roll=roll)
            properties_offset = r.u32()
            r.u32()  # 0
            headers.append((obj_uuid, blueprint, names, has_transform, rotation, properties_offset))
        r.locals = [h[0] for h in headers]

        check(headers[0][1] == self.classes[class_id - 1],
              f"class {headers[0][1]} does not match the record ({self.classes[class_id - 1]})")

        read = []
        for obj_uuid, blueprint, names, has_transform, rotation, properties_offset in headers:
            # Between two objects there may be an int32 (1 in version 10, none in version 15).
            check(r.p <= properties_offset <= r.p + 4 and properties_offset < len(r.b),
                  f"invalid properties offset {properties_offset}")
            r.p = properties_offset
            r.u8()  # serialization control byte
            properties = _read_properties(r)
            # Each object ends with 1 and its UUID again.
            end = b"\x01\x00\x00\x00" + obj_uuid.bytes
            check(bytes(r.b[r.p:r.p + 20]) == end, f"object end does not match its UUID ({blueprint})")
            r.p += 20
            read.append(properties)
        if object_count > 1:
            check(r.b[r.p:] == b"\x00\x00\x00\x00", "unexpected bytes after the last object")
            r.p += 4
        check(r.p == len(r.b), f"{len(r.b) - r.p} unexpected byte(s) after the object")

        # The components, also as subobjects (uuid and properties).
        subobjects = [HibernatedSubobject(h[0], props) for h, props in zip(headers[1:], read[1:])]

        properties = read[0]
        rotation = headers[0][4]
        if summary is not None:
            # The summary repeats some values of the object: a difference means one of
            # the two copies is damaged (the object is kept, and reported).
            values = {prop.name: prop.value for prop in properties}
            if values.get("StructureID", summary.structure_id) != summary.structure_id:
                r.errors.append(f"StructureID {values['StructureID']} differs from the summary ({summary.structure_id})")
            if values.get("TargetingTeam", summary.targeting_team) != summary.targeting_team:
                r.errors.append(f"TargetingTeam {values['TargetingTeam']} differs from the summary ({summary.targeting_team})")
            last_ally = values.get("LastInAllyRangeTimeSerialized")
            if isinstance(last_ally, float) and last_ally != summary.last_in_ally_range_time:
                r.errors.append(f"LastInAllyRangeTimeSerialized {last_ally} differs from the summary ({summary.last_in_ally_range_time})")
            if abs(rotation.yaw - summary.yaw) > 0.01:
                r.errors.append(f"yaw {rotation.yaw} differs from the summary ({summary.yaw})")

        import_names = [path if is_class else name for name, path, is_class in imports]
        unresolved = sorted(set(r.unresolved))
        result: List[HibernatedObject] = []
        for i, ((obj_uuid, blueprint, names, has_transform, rot, _o), props) in enumerate(zip(headers, read)):
            transform = ActorTransform(vector=ArkVector(x=location[0], y=location[1], z=location[2]), rotator=rot)
            obj = ArkGameObject(uuid=obj_uuid, blueprint=blueprint)
            obj.names = names
            obj.properties = props
            obj._build_index()
            obj.location = transform if (i == 0 or has_transform) else None
            obj.is_hibernated = True
            result.append(HibernatedObject(obj_uuid, blueprint, names[0] if names else "", transform, obj,
                                           import_names, unresolved,
                                           summary if i == 0 else None,
                                           subobjects if i == 0 else [],
                                           owner=None if i == 0 else headers[0][0]))
        result[0].components = [h.uuid for h in result[1:]]
        return result, r.errors

    def links_to(self, obj_uuid: UUID) -> List[UUID]:
        """Hibernated pieces whose LinkedStructures include the given object.

        A game table piece linked to hibernated pieces keeps a null UUID for each
        of them in its own LinkedStructures; this gives the pieces themselves."""
        if self._links_to is None:
            self._links_to = {}
            for hibernated in self.objects.values():
                for ref in hibernated.object.get_array_property_value("LinkedStructures", []):
                    if ref is not None and ref.type == ObjectReference.TYPE_UUID and ref.value:
                        self._links_to.setdefault(UUID(ref.value), []).append(hibernated.uuid)
        return list(self._links_to.get(obj_uuid, []))

    def get(self, obj_uuid: UUID) -> Optional[HibernatedObject]:
        """A hibernated object or component by UUID."""
        return self.objects.get(obj_uuid) or self.components.get(obj_uuid)

    def all_objects(self) -> Dict[UUID, HibernatedObject]:
        """The hibernated objects and their components."""
        return {**self.objects, **self.components}

    def __len__(self) -> int:
        return len(self.objects)
