"""Reader for the hibernation store of ARK: Survival Ascended saves.

Recent ASA versions take building pieces that no player has been near for a
while out of the world: they are no longer rows of the `game` table, but records
of a store appended to the `GameModeCustomBytes` custom value, after the
player/tribe store. A save written while nobody was near a base can therefore
hold most of that base only there.

Layout (all integers little endian):

    int32   version                     (15 in the saves seen so far)
    uint32  magic                       0xCCAA1122
    int32   N, N x FString              class paths of the hibernated objects
    int32   N, N x int32                class ids (1-based, used by the summaries)
    int32   N, N x uint8                per-class flag (always 1 so far)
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
        float  unknown                  (1.2 so far)
        int32  header size              (16 + 4 * import count)
        int32  5, int32 522, int32 1018 (archive versions)
        int32  import count, import count x int32 (indices into the A names)
        int32  object size, object      object serialized as in a cryopod, then
                                        compressed with the "wildcard" scheme
                                        (no zlib); names are uint16 indices into
                                        the L names + uint32 number, object
                                        references are int32 (-1 = first import)
        summary                         class id, team, last ally range time,
                                        decay period, yaw, StructureID, linked
                                        StructureIDs, ... (redundant with the
                                        object, see HibernationSummary)

The objects are turned into regular ArkGameObject instances (read only: they
have no binary in the game table), so the object model classes (Structure,
...) work on them unchanged.
"""

from __future__ import annotations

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
class HibernatedObject:
    uuid: UUID
    blueprint: str
    name: str
    location: ActorTransform
    object: ArkGameObject
    imports: List[str]  # objects and classes the object refers to
    unresolved_references: List[str] = field(default_factory=list)
    summary: Optional[HibernationSummary] = None


class _Reader:
    __slots__ = ("b", "p", "names", "imports", "unresolved", "resolve")

    def __init__(self, data: bytes, names: List[str], imports: List[Tuple[str, str, bool]],
                 resolve: Callable[[str], Optional[UUID]]):
        self.b = data
        self.p = 0
        self.names = names
        self.imports = imports
        self.unresolved: List[str] = []
        self.resolve = resolve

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
    if t == "ObjectProperty": return r.object_reference()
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
        return [_read_array_element(r, inner) for _ in range(count)]
    return bytes(r.b[r.p:r.p + size])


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
        start = r.p
        try:
            value = _read_value(r, type_node, size, tag_flags)
        except Exception as e:  # keep going: the size tells where the next property starts
            ArkSaveLogger.warning_log(f"Hibernation store: could not read {name} ({type_node[0]}): {e}")
            value = bytes(r.b[start:start + size])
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
        self._external_resolve = resolve_name
        self._links_to: Optional[Dict[UUID, List[UUID]]] = None

        if offset is None:
            offset = HibernationStore.find(data)
        if offset is None:
            return
        self._parse(data, offset, get_name)

    @staticmethod
    def find(data: bytes) -> Optional[int]:
        """Offset of the magic number, or None when the save has no hibernation store."""
        pos = data.find(_MAGIC_BYTES)
        while pos >= 0:
            # The magic is followed by a plausible class count and a class path.
            if pos + 12 <= len(data):
                count, length = struct.unpack_from("<ii", data, pos + 4)
                if 0 <= count < 100000 and 0 < length < 1024 and data[pos + 12:pos + 13] == b"/":
                    return pos
            pos = data.find(_MAGIC_BYTES, pos + 1)
        return None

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

        count = i32()
        for _ in range(count):
            length = i32()
            self.classes.append(data[p:p + length].rstrip(b"\x00").decode("utf-8", errors="replace"))
            p += length
        count = i32()
        self.class_ids = list(struct.unpack_from(f"<{count}i", data, p)); p += 4 * count
        count = i32()
        self.class_flags = list(data[p:p + count]); p += count

        count = i32()
        for i in range(count):
            name_id, number, _index = struct.unpack_from("<IIi", data, p)
            p += 12
            # Object paths (".../Dragontopia_WP:PersistentLevel.Floor_Stone_C" + number) are
            # referred to by their object name ("Floor_Stone_C_2135385108"), as in the
            # names of the game objects; class paths (number 0) are kept whole.
            path = name_of(name_id)
            self.object_paths.append(path)
            self.object_names.append(_fname_str(path.split(".")[-1], number))

        count = i32()
        for _ in range(count):
            name_id, number = struct.unpack_from("<II", data, p)
            p += 8
            self.local_names.append(_fname_str(name_of(name_id), number))

        record_count = i32()
        raw_records = []
        for _ in range(record_count):
            x, y, z, unknown, header_size = struct.unpack_from("<dddfi", data, p)
            p += 32
            header = struct.unpack_from(f"<{header_size // 4}i", data, p)
            p += header_size
            if header[:3] != (5, 522, 1018):
                ArkSaveLogger.warning_log(f"Hibernation store: unexpected record versions {header[:3]}")
            import_count = header[3]
            imports = [(self.object_names[i], self.object_paths[i], self.object_names[i] == self.object_paths[i].split(".")[-1])
                       for i in header[4:4 + import_count]]
            object_size = i32()
            blob = data[p:p + object_size]
            p += object_size
            summary, p = self._read_summary(data, p)
            raw_records.append(((x, y, z), imports, blob, summary))

        # First pass: names and UUIDs, so that references between hibernated
        # objects can be resolved to UUIDs in the second pass.
        decompressed = []
        own_names: Dict[str, UUID] = {}
        for location, imports, blob, summary in raw_records:
            inflated = ArkBinaryParser._wildcard_decompress(bytes(blob))
            r = _Reader(inflated, self.local_names, imports, lambda _n: None)
            r.u32()
            obj_uuid = r.guid()
            decompressed.append((inflated, location, imports, summary))
            # The object name follows the class; read it now.
            r.fname(); r.u32()
            names = [r.fname() for _ in range(r.i32())]
            if names:
                own_names[names[0]] = obj_uuid

        def resolve(name: str) -> Optional[UUID]:
            if name in own_names:
                return own_names[name]
            if self._external_resolve is not None:
                return self._external_resolve(name)
            return None

        for inflated, location, imports, summary in decompressed:
            try:
                obj = self._read_object(inflated, location, imports, summary, resolve)
                self.objects[obj.uuid] = obj
            except Exception as e:
                ArkSaveLogger.error_log(f"Hibernation store: could not read an object: {e}")

    def _read_summary(self, data: bytes, p: int) -> Tuple[HibernationSummary, int]:
        start = p
        class_id, team = struct.unpack_from("<ii", data, p); p += 8
        last_ally = struct.unpack_from("<d", data, p)[0]; p += 8
        decay, _z0, yaw, _a, _b = struct.unpack_from("<fifii", data, p); p += 20
        _c, flag1, flag2, _d, structure_id, _e = struct.unpack_from("<HBBiIi", data, p); p += 16
        n = struct.unpack_from("<i", data, p)[0]; p += 4
        linked = list(struct.unpack_from(f"<{n}I", data, p)); p += 4 * n
        n = struct.unpack_from("<i", data, p)[0]; p += 4
        on_floor = list(struct.unpack_from(f"<{n}I", data, p)); p += 4 * n
        p += 12  # unknown (mostly zeros)
        return HibernationSummary(class_id, team, last_ally, decay, yaw, (flag1, flag2), structure_id,
                                  linked, on_floor, bytes(data[start:p])), p

    def _read_object(self, inflated: bytes, location, imports: List[Tuple[str, str, bool]], summary: HibernationSummary,
                     resolve: Callable[[str], Optional[UUID]]) -> HibernatedObject:
        r = _Reader(inflated, self.local_names, imports, resolve)
        r.u32()  # 1
        obj_uuid = r.guid()
        blueprint = r.fname()
        r.u32()  # 0
        names = [r.fname() for _ in range(r.i32())]
        r.i32(); r.u16(); r.u16()  # section, unknown, 0
        rotation = ArkRotator()
        if r.u32() == 1:
            r.f32(); r.f32(); r.f32()  # location (floats; the record header has it as doubles)
            pitch, yaw, roll = r.f32(), r.f32(), r.f32()
            rotation = ArkRotator(pitch=pitch, yaw=yaw, roll=roll)
        properties_offset = r.u32()
        r.u32()  # 0
        r.p = properties_offset
        r.u8()  # serialization control byte
        properties = _read_properties(r)

        transform = ActorTransform(vector=ArkVector(x=location[0], y=location[1], z=location[2]), rotator=rotation)

        obj = ArkGameObject(uuid=obj_uuid, blueprint=blueprint)
        obj.names = names
        obj.properties = properties
        obj._build_index()
        obj.location = transform
        obj.is_hibernated = True
        return HibernatedObject(obj_uuid, blueprint, names[0] if names else "", transform, obj,
                                [path if is_class else name for name, path, is_class in imports],
                                sorted(set(r.unresolved)), summary)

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

    def __len__(self) -> int:
        return len(self.objects)
