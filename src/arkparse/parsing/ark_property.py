from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, Callable, ClassVar, Dict, List, Optional, Set, Tuple, TypeVar, TYPE_CHECKING
from contextlib import contextmanager, nullcontext

from arkparse.logging import ArkSaveLogger

from arkparse.parsing.struct.ark_color import ArkColor
from arkparse.parsing.struct.ark_int_point import ArkIntPoint
from arkparse.parsing.struct.ark_linear_color import ArkLinearColor
from arkparse.parsing.struct.ark_quat import ArkQuat
from arkparse.parsing.struct.ark_rotator import ArkRotator
from arkparse.parsing.struct.ark_vector import ArkVector
from arkparse.parsing.struct.ark_vector2d import ArkVector2D
from arkparse.parsing.struct.ark_unique_net_id_repl import ArkUniqueNetIdRepl
from arkparse.parsing.struct.ark_vector_bool_pair import ArkVectorBoolPair
from arkparse.parsing.struct.ark_server_custom_folder import ArkServerCustomFolder
from arkparse.parsing.struct.ark_crafting_resource_requirement import ArkCraftingResourceRequirement
from arkparse.parsing.struct.ark_player_death_reason import ArkPlayerDeathReason
from arkparse.parsing.struct.ark_primal_saddle_structure import ArkPrimalSaddleStructure
from arkparse.parsing.struct.ark_gene_trait_struct import ArkGeneTraitStruct
from arkparse.parsing.struct.ark_gacha_resource_struct import ArkGachaResourceStruct
from arkparse.parsing.struct.ark_gigantoraptor_bonded_struct import ArkGigantoraptorBondedStruct
from arkparse.parsing.struct.ark_tracked_actor_id_category_pair_with_bool import (
    ArkTrackedActorIdCategoryPairWithBool,
)
from arkparse.parsing.struct.ark_tracked_actor_id_category_pair import ArkTrackedActorIdCategoryPair
from arkparse.parsing.struct.ark_my_persistent_buff_datas import ArkMyPersistentBuffDatas
from arkparse.parsing.struct.ark_item_net_id import ArkItemNetId
from arkparse.parsing.struct.object_reference import ObjectReference
from arkparse.parsing.struct.ark_struct_type import ArkStructType
from arkparse.parsing.struct.ark_dino_ancestor_entry import ArkDinoAncestorEntry
from arkparse.parsing.struct.ark_custom_item_data import ArkCustomItemData
from arkparse.parsing.struct.ark_painting_key_value import ArkPaintingKeyValue
from arkparse.parsing.struct.ark_dino_order_id import ArkDinoOrderID
from arkparse.parsing.struct.ark_tribe_alliance import ArkTribeAlliance
from arkparse.parsing.struct.ark_tribe_rank_group import ArkTribeRankGroup
from arkparse.parsing.struct.ark_milestone_tree_level_and_index import ArkMilestoneTreeLevelAndIndex
from arkparse.parsing.struct.ark_patrol_group_saved_data import ArkPatrolGroupSavedData

from arkparse.parsing import _plain_properties
from arkparse.parsing.ark_property_container import ArkPropertyContainer
from arkparse.parsing.ark_set import ArkSet

from .ark_value_type import ArkValueType
from ..enums.ark_enum import ArkEnumValue

UNSUPPORTED_STRUCTS: List[str] = []

if TYPE_CHECKING:
    from arkparse.parsing.ark_binary_parser import ArkBinaryParser

T = TypeVar("T")

# -------------------------------------------------------------------------------------------------
# Logging helpers
# -------------------------------------------------------------------------------------------------

@contextmanager
def _logged_block(title: str):
    ArkSaveLogger.enter_struct(title)
    try:
        yield
    finally:
        ArkSaveLogger.exit_struct()


def log_block(title: str):
    # The path only shows in the parser's log.
    return _logged_block(title) if ArkSaveLogger._parser_log_enabled else _NO_BLOCK


_NO_BLOCK = nullcontext()


def log_property_read(key: str, vtype: ArkValueType, start_pos: int, data_size: int, value: Any, position: int) -> None:
    # Fast path: check cached boolean directly (no method call overhead)
    if not ArkSaveLogger._parser_log_enabled:
        return
    ArkSaveLogger.parser_log(
        f"[property read: key={key}; type={vtype}; bin_pos={start_pos}; bin_size={data_size}; value={value}; index_pos={position}]"
    )


# -------------------------------------------------------------------------------------------------
# Lookup tables
# -------------------------------------------------------------------------------------------------

def _read_custom_item_data(bb: "ArkBinaryParser", data_size: int) -> Any:
    """Reads a CustomItemData struct.
    Like any Unreal struct, a CustomItemData may hold only its non-default fields: the CachedFuelData of
    Dragontopia's PrimalItemArmor_IncubatorBackpack has only CustomDataStrings. ArkCustomItemData reads each
    section only when present, so full and partial structs alike come back as an ArkCustomItemData. A struct
    it still can't read is read generically, as a property list (the struct size keeps the reading aligned)."""
    start = bb.get_position()
    try:
        return ArkCustomItemData(bb)
    except Exception as e:
        ArkSaveLogger.parser_log(f"CustomItemData at position {start} could not be read ({e}): reading it as a property list")
        bb.set_position(start)
    return ArkProperty.read_struct_properties(bb, struct_end=start + data_size)


# Map ArkStructType enum to constructors. Some need data_size, so we wrap with lambdas of (bb, ds)
_STRUCT_READERS: Dict[ArkStructType, Callable[["ArkBinaryParser", int], Any]] = {
    ArkStructType.Color: lambda bb, ds: ArkColor(bb),
    ArkStructType.LinearColor: lambda bb, ds: ArkLinearColor(bb),
    ArkStructType.Quat: lambda bb, ds: ArkQuat(bb),
    ArkStructType.Rotator: lambda bb, ds: ArkRotator(bb),
    ArkStructType.Vector: lambda bb, ds: ArkVector(bb),
    ArkStructType.Vector2D: lambda bb, ds: ArkVector2D(bb, ds),
    ArkStructType.UniqueNetIdRepl: lambda bb, ds: ArkUniqueNetIdRepl(bb),
    ArkStructType.VectorBoolPair: lambda bb, ds: ArkVectorBoolPair(bb),
    ArkStructType.ArkTrackedActorIdCategoryPairWithBool: lambda bb, ds: ArkTrackedActorIdCategoryPairWithBool(bb),
    ArkStructType.ArkTrackedActorIdCategoryPair: lambda bb, ds: ArkTrackedActorIdCategoryPair(bb),
    ArkStructType.MyPersistentBuffDatas: lambda bb, ds: ArkMyPersistentBuffDatas(bb, ds),
    ArkStructType.ItemNetId: lambda bb, ds: ArkItemNetId(bb),
    ArkStructType.ArkDinoAncestor: lambda bb, ds: ArkDinoAncestorEntry(bb),
    ArkStructType.ArkIntPoint: lambda bb, ds: ArkIntPoint(bb),
    ArkStructType.ArkCustomItemData: _read_custom_item_data,
    ArkStructType.ArkServerCustomFolder: lambda bb, ds: ArkServerCustomFolder(bb),
    ArkStructType.ArkCraftingResourceRequirement: lambda bb, ds: ArkCraftingResourceRequirement(bb),
    ArkStructType.ArkPlayerDeathReason: lambda bb, ds: ArkPlayerDeathReason(bb),
    ArkStructType.ArkPrimalSaddleStructure: lambda bb, ds: ArkPrimalSaddleStructure(bb),
    ArkStructType.ArkGeneTraitStruct: lambda bb, ds: ArkGeneTraitStruct(bb),
    ArkStructType.GachaResourceStruct: lambda bb, ds: ArkGachaResourceStruct(bb),
    ArkStructType.GigantoraptorBondedStruct: lambda bb, ds: ArkGigantoraptorBondedStruct(bb),
    ArkStructType.ArkPaintingKeyValue: lambda bb, ds: ArkPaintingKeyValue(bb),
    ArkStructType.ArkDinoOrderID: lambda bb, ds: ArkDinoOrderID(bb),
    ArkStructType.ArkTribeAlliance: lambda bb, ds: ArkTribeAlliance(bb),
    ArkStructType.ArkTribeRankGroup: lambda bb, ds: ArkTribeRankGroup(bb),
    ArkStructType.ArkMilestoneTreeLevelAndIndex: lambda bb, ds: ArkMilestoneTreeLevelAndIndex(bb),
    ArkStructType.ArkPatrolGroupSavedData: lambda bb, ds: ArkPatrolGroupSavedData(bb),
    # FGuid is serialized natively as 16 raw bytes, not as a property list
    ArkStructType.Guid: lambda bb, ds: bb.read_uuid(),
}

# Flags driving how a primitive value is read
class _Spec:
    __slots__ = ("needs_unknown", "needs_pos_flag", "reader")

    def __init__(self, needs_unknown: bool, needs_pos_flag: bool, reader: Callable[["ArkBinaryParser"], Any]):
        self.needs_unknown = needs_unknown
        self.needs_pos_flag = needs_pos_flag
        self.reader = reader


_SIMPLE_SPECS: Dict[ArkValueType, _Spec] = {
    ArkValueType.Boolean: _Spec(False, False, lambda bb: bb.read_byte() != 0),
    ArkValueType.Int: _Spec(True, False, lambda bb: bb.read_int()),
    ArkValueType.Double: _Spec(True, False, lambda bb: bb.read_double()),
    ArkValueType.UInt32: _Spec(True, False, lambda bb: bb.read_uint32()),
    ArkValueType.UInt64: _Spec(True, False, lambda bb: bb.read_uint64()),
    ArkValueType.Int64: _Spec(True, False, lambda bb: bb.read_int64()),
    ArkValueType.SoftObject: _Spec(True, False, lambda bb: ArkProperty.read_soft_object_property_value(bb)),

    ArkValueType.Name: _Spec(False, True, lambda bb: bb.read_name()),
    ArkValueType.Float: _Spec(False, True, lambda bb: bb.read_float()),
    ArkValueType.Int8: _Spec(False, True, lambda bb: bb.read_byte()),
    ArkValueType.Object: _Spec(False, True, lambda bb: ObjectReference(bb)),
    ArkValueType.UInt16: _Spec(False, True, lambda bb: bb.read_uint16()),
    ArkValueType.Int16: _Spec(False, True, lambda bb: bb.read_short()),
    ArkValueType.String: _Spec(False, True, lambda bb: bb.read_string()),
}

_LOGGABLE_COMPLEX = {ArkValueType.Struct, ArkValueType.Array, ArkValueType.Map, ArkValueType.Set}


# -------------------------------------------------------------------------------------------------
# Dataclass
# -------------------------------------------------------------------------------------------------
@dataclass
class ArkProperty:
    SKIPPED_PROPERTY: ClassVar[object] = object()
    # The layout that arkparse.parsing._plain_properties reads (older saves have another one).
    PLAIN_LAYOUT: ClassVar[bool] = True

    name: str
    type: str
    value: Any
    position: int = field(default=0)
    unknown_byte: Optional[int] = field(default=None, repr=False)

    nr_of_bytes: int = field(default=0, init=False)
    name_position: int = field(default=0, init=False)
    value_position: int = field(default=0, init=False)
    bytes: Optional[bytes] = field(default=None, init=False, repr=False)

    def __init__(self, name: str, type: str, position: int, unknown_byte: int, value: T):
        # Keep ctor to match the original signature/behavior
        self.name = name
        self.type = type
        self.position = position
        self.unknown_byte = unknown_byte
        self.value = value
        self.nr_of_bytes = 0
        self.name_position = 0
        self.value_position = 0
        self.bytes = None

    def to_json_obj(self):
        return { "name": self.name, "type": self.type, "value": self.value.__str__() }

    # ---------------------------------------------------------------------------------------------
    # Public API
    # ---------------------------------------------------------------------------------------------
    @staticmethod
    def read_property(
        byte_buffer: "ArkBinaryParser",
        in_array: bool = False,
        struct_end: int = -1,
        selected_property_names: Optional[Set[str]] = None,
    ) -> Optional["ArkProperty"]:
        name_position = byte_buffer.get_position()
        value_position = 0
        with byte_buffer.save_context.unknown_names_allowed():
            key = byte_buffer.read_name()

        if key is None or key == "None":
            if ArkSaveLogger._parser_log_enabled:
                ArkSaveLogger.parser_log("Exiting struct (None marker) (pos = " + str(byte_buffer.get_position()) + " (hex: " + hex(byte_buffer.get_position()) + "))")
                ArkSaveLogger.exit_struct()

            # Only skip the 4 trailing zeros if we haven't already reached the
            # declared struct boundary. When struct_end is known and we're right
            # at it, those zeros belong to the outer stream, not this struct.
            if (struct_end == -1 or byte_buffer.position < struct_end) \
                    and byte_buffer.size() - byte_buffer.position >= 4 \
                    and byte_buffer.peek_int() == 0:
                byte_buffer.skip_bytes(4)
            return None

        value_type = byte_buffer.read_value_type_by_name()
        data_size = byte_buffer.read_int()
        position = byte_buffer.read_int()
        start_data_position = byte_buffer.get_position()

        if value_type in _LOGGABLE_COMPLEX:
            if ArkSaveLogger._parser_log_enabled:
                ArkSaveLogger.parser_log(
                    f"[prop={key};  type={value_type}; bin_pos={start_data_position}; size={data_size}; index_pos={position}]"
                )

        if selected_property_names is not None and key not in selected_property_names:
            ArkProperty._skip_property_value(value_type, position, data_size, byte_buffer)
            return ArkProperty.SKIPPED_PROPERTY

        # Dispatch simple/complex
        if value_type in _SIMPLE_SPECS:
            prop, value_position = ArkProperty._read_simple_property(key, value_type, position, byte_buffer)
        elif value_type == ArkValueType.Byte:
            prop, value_position = ArkProperty._read_byte_property(key, position, data_size, byte_buffer)
        elif value_type == ArkValueType.Struct:
            byte_buffer.set_position(byte_buffer.get_position() - 8)  # V14 fix
            nr_of_names = byte_buffer.read_uint32()
            struct_type = byte_buffer.read_name()
            val, value_position = ArkProperty.read_struct_property(byte_buffer, data_size, struct_type, in_array, nr_of_names=nr_of_names)
            prop = ArkProperty(key, value_type.name, position, 0, val)
        elif value_type == ArkValueType.Array:
            prop, value_position = ArkProperty.read_array_property(key, value_type.name, position, byte_buffer, data_size)
        elif value_type == ArkValueType.Map:
            byte_buffer.set_position(byte_buffer.get_position() - 4)
            prop = ArkProperty.read_map_property(key, value_type.name, position, byte_buffer, data_size)
        elif value_type == ArkValueType.Set:
            byte_buffer.set_position(byte_buffer.get_position() - 4)
            prop = ArkProperty.read_set_property(key, value_type.name, position, byte_buffer, data_size)
        elif value_type == ArkValueType.Enum:
            prop, value_position = ArkProperty._read_enum_property(key, data_size, byte_buffer)
        else:
            print(
                f"Unsupported property type {value_type} with data size {data_size} at position {start_data_position}"
            )
            prop = None

        if value_type not in _LOGGABLE_COMPLEX and prop is not None:
            log_property_read(key, value_type, start_data_position, data_size, prop.value, position)

        if prop is not None:
            prop.nr_of_bytes = data_size
            prop.name_position = name_position
            prop.value_position = value_position
            prop.bytes = byte_buffer.byte_buffer[name_position:byte_buffer.get_position()]

        return prop

    # ---------------------------------------------------------------------------------------------
    # Simple/primitive readers
    # ---------------------------------------------------------------------------------------------
    @staticmethod
    def _read_simple_property(key: str, vtype: ArkValueType, position: int, bb: "ArkBinaryParser") -> Tuple["ArkProperty", int]:
        spec = _SIMPLE_SPECS[vtype]

        unknown = bb.read_byte() if spec.needs_unknown else 0
        meta_flag = unknown
        if spec.needs_pos_flag:
            unknown = bb.read_byte()
            is_pos = unknown == 1
            position = bb.read_int() if is_pos else 0
            meta_flag = is_pos  # preserve original semantics of unknown_byte field for these types
        if unknown & 2:                         # a property guid follows (Blueprint variables, saves written by the DevKit)
            bb.set_position(bb.get_position() + 16)
        value_position = bb.get_position()
        value = spec.reader(bb)

        return ArkProperty(key, vtype.name, position, meta_flag, value), value_position

    @staticmethod
    def _read_byte_property(key: str, position: int, data_size: int, bb: "ArkBinaryParser") -> Tuple["ArkProperty", int]:
        pre_read_pos = bb.get_position()
        is_enum = data_size != 0  # original heuristic

        if not is_enum:
            is_position = bb.read_byte() == 1  # or data size??? preserved behavior
            position = bb.read_int() if is_position else 0
            value_position = bb.get_position()
            byte_val = bb.read_unsigned_byte()
            return ArkProperty(key, ArkValueType.Byte.name, position, 0, byte_val), value_position

        # Enum path
        bb.set_position(pre_read_pos - 4)
        enum_type = bb.read_name()  # unused but kept
        _size = bb.read_int()
        _enum_bp = bb.read_name()  # unused but kept
        bb.validate_uint32(0)
        _enum_byte_size = bb.read_byte()
        bb.validate_uint32(0)
        enum_name = bb.read_name()
        if ArkSaveLogger._parser_log_enabled:
            ArkSaveLogger.parser_log(f"[ENUM: key={key}; value={ArkEnumValue(enum_name)}; start_pos={pre_read_pos}]")
        value_position = bb.get_position()
        return ArkProperty(key, ArkValueType.Enum, position, data_size, ArkEnumValue(enum_name)), value_position

    @staticmethod
    def _read_enum_property(key: str, nr_of_type_params: int, bb: "ArkBinaryParser") -> Tuple["ArkProperty", int]:
        """Read a top-level EnumProperty.

        Its type tree is EnumProperty(<enum>(<module path>), <underlying type>),
        so what read_property took for the data size is the parameter count, and
        what it took for the array index is the first parameter's name. The value
        is always the enumerator's name, whatever the underlying integer type.
        """
        bb.set_position(bb.get_position() - 4)
        ArkProperty._skip_type_params(bb, nr_of_type_params)
        size = bb.read_uint32()
        position = bb.read_int() if bb.read_byte() & 0x01 else 0  # HasArrayIndex
        value_position = bb.get_position()
        enum_name = bb.read_name()
        if ArkSaveLogger._parser_log_enabled:
            ArkSaveLogger.parser_log(f"[ENUM: key={key}; value={ArkEnumValue(enum_name)}; start_pos={value_position}]")
        return ArkProperty(key, ArkValueType.Enum, position, size, ArkEnumValue(enum_name)), value_position

    @staticmethod
    def _skip_property_value(value_type: ArkValueType, position: int, data_size: int, bb: "ArkBinaryParser") -> None:
        """Advance `bb` past an unwanted property's value without building it.

        The win comes from Struct and Array, which otherwise construct whole object
        graphs; those two compute the declared end offset and jump straight to it.
        Map and Set are rare enough that a bespoke offset walk would be all risk and
        no measurable gain, so they run the real reader and drop the result - the
        stream position is then correct by construction. Byte does the same because
        its enum form needs the reader's layout logic anyway.
        """
        if value_type in _SIMPLE_SPECS:
            ArkProperty._skip_simple_property(value_type, position, data_size, bb)
        elif value_type == ArkValueType.Byte:
            ArkProperty._skip_byte_property(position, data_size, bb)
        elif value_type == ArkValueType.Struct:
            ArkProperty._skip_struct_property(data_size, bb)
        elif value_type == ArkValueType.Array:
            ArkProperty._skip_array_property(data_size, bb)
        elif value_type == ArkValueType.Map:
            bb.set_position(bb.get_position() - 4)
            ArkProperty.read_map_property("_", value_type.name, position, bb, data_size)
        elif value_type == ArkValueType.Set:
            bb.set_position(bb.get_position() - 4)
            ArkProperty.read_set_property("_", value_type.name, position, bb, data_size)
        elif value_type == ArkValueType.Enum:
            ArkProperty._read_enum_property("_", data_size, bb)
        else:
            print(
                f"Unsupported property type {value_type} with data size {data_size} at position {bb.get_position()}"
            )

    @staticmethod
    def _skip_simple_property(value_type: ArkValueType, position: int, data_size: int, bb: "ArkBinaryParser") -> None:
        spec = _SIMPLE_SPECS[value_type]

        if spec.needs_unknown:
            bb.skip_bytes(1)
            spec.reader(bb)
            return

        if spec.needs_pos_flag:
            is_pos = bb.read_byte() == 1
            if is_pos:
                bb.skip_bytes(4)
            spec.reader(bb)
            return

        if value_type == ArkValueType.Boolean:
            bb.skip_bytes(1)

    @staticmethod
    def _skip_byte_property(position: int, data_size: int, bb: "ArkBinaryParser") -> None:
        ArkProperty._read_byte_property("_", position, data_size, bb)

    @staticmethod
    def _skip_struct_property(data_size: int, bb: "ArkBinaryParser") -> None:
        bb.set_position(bb.get_position() - 8)
        nr_of_names = bb.read_uint32()
        bb.read_name()
        data_size, _, _, _ = ArkProperty.__read_struct_header(
            bb,
            nr_of_struct_names=nr_of_names,
        )
        bb.set_position(bb.get_position() + data_size)

    @staticmethod
    def _skip_array_property(data_size: int, bb: "ArkBinaryParser") -> None:
        bb.set_position(bb.get_position() - 4)
        array_type = bb.read_name()
        nr_of_struct_names = bb.read_int()

        if array_type != "StructProperty":
            data_size = bb.read_uint32()
            bb.skip_bytes(1)
            data_start_position = bb.get_position()
            bb.set_position(data_start_position + data_size)
            return

        bb.read_name()
        data_size, _, _, _ = ArkProperty.__read_struct_header(
            bb,
            in_array=True,
            nr_of_struct_names=nr_of_struct_names,
        )
        data_start_position = bb.get_position() - 4
        bb.set_position(data_start_position + data_size)

    # ---------------------------------------------------------------------------------------------
    # Map/Set/Array readers
    # ---------------------------------------------------------------------------------------------
    @staticmethod
    def read_map_property(key: str, value_type_name: str, position: int, bb: "ArkBinaryParser", data_size: int) -> "ArkProperty":
        if ArkSaveLogger._parser_log_enabled:
            ArkSaveLogger.parser_log(f"Reading map property {key} with value type {value_type_name} at position {position} with data size {data_size}")
        key_type = bb.read_value_type_by_name()
        struct_names = bb.read_uint32()
        map_name = "None"

        if key_type == ArkValueType.Struct:
            return ArkProperty._read_struct_keyed_map(key, position, bb, struct_names)
        else:
            if key_type == ArkValueType.Byte and ArkValueType.from_name(bb.peek_name()) is None:
                # Enum-keyed map (e.g. TMap<TEnumAsByte<EFoo>, ...>): the key's
                # enum type is serialized as a descriptor block before the value
                # type: [enum name][int][enum path][int]. Consume it so the value
                # type is read from the correct offset. Some Byte-keyed maps
                # (e.g. TMap<TEnumAsByte, Int>) omit this descriptor and store
                # the value type directly, so only consume it when the next name
                # isn't itself a value-type name.
                enum_key_type = bb.read_name()
                bb.read_int()
                enum_key_path = bb.read_name()
                bb.read_int()
                if ArkSaveLogger._parser_log_enabled:
                    ArkSaveLogger.parser_log(
                        f"Enum-keyed map: enum={enum_key_type} ({enum_key_path})"
                    )
            value_type = bb.read_value_type_by_name()
            struct_names = bb.read_int()
            if struct_names > 0:
                map_name = bb.read_name()

        if ArkSaveLogger._parser_log_enabled:
            ArkSaveLogger.parser_log(f"Map key type: {key_type}, value type: {value_type}, struct names: {struct_names}, map name: {map_name}")

        data_size, position, read_pos, _ = ArkProperty.__read_struct_header(bb, 0, in_map=True, nr_of_struct_names=struct_names)
        start_of_data = bb.get_position() - 4
        is_end = bb.position + data_size >= bb.size()
        is_end_m4 = bb.position + data_size - 4 >= bb.size()

        if (not is_end and bb.peek_name(data_size) != "") and (bb.peek_name() != "" or (not is_end_m4 and bb.peek_name(data_size-4) != "")):
            if ArkSaveLogger._parser_log_enabled:
                ArkSaveLogger.parser_log(f"Restoring position to {start_of_data} for MapStruct")
            bb.set_position(bb.position - 4)

        if ArkSaveLogger._parser_log_enabled:
            ArkSaveLogger.parser_log(f"Current position after map header: {bb.get_position()}, data size: {data_size}, expected end: {start_of_data + data_size}, buffer size: {bb.size()}")

        map_items = bb.read_uint32()
        if ArkSaveLogger._parser_log_enabled:
            ArkSaveLogger.parser_log(f"Map has {map_items} items")

        entries: List[ArkProperty] = []
        for _ in range(map_items):
            if value_type == ArkValueType.Struct:
                entries.append(ArkProperty.read_struct_map(key_type, bb, map_name))
            else:
                _readable = lambda vt: vt in _SIMPLE_SPECS or vt == ArkValueType.Byte
                if _readable(value_type) and _readable(key_type):
                    map_key = ArkProperty.read_property_value(key_type, bb)
                    map_value = ArkProperty.read_property_value(value_type, bb)
                    entry = ArkProperty(f"{map_key}", value_type.name, 0, 0, map_value)
                    entries.append(entry)
                    if ArkSaveLogger._parser_log_enabled:
                        ArkSaveLogger.parser_log(f"Map entry: {map_key} -> {map_value}")
                else:
                    ArkSaveLogger.error_log(f"Unsupported map value type {value_type} in map {key}")
                    raise RuntimeError(f"Unsupported map value type {value_type} in map {key}")

        ArkProperty._fixup_if_left(bb, start_of_data, data_size, "Map")

        prop = ArkProperty(key, value_type_name, position, 0, ArkPropertyContainer(entries))
        
        return prop

    @staticmethod
    def _skip_type_params(bb: "ArkBinaryParser", count: int) -> None:
        """Skip `count` entries of a property tag's type tree ([name][param count][params...])."""
        for _ in range(count):
            bb.read_name()
            ArkProperty._skip_type_params(bb, bb.read_uint32())

    @staticmethod
    def _read_map_struct(bb: "ArkBinaryParser", struct_type: str) -> Any:
        """A struct inside a map: its dedicated reader, or a None-terminated property list."""
        ark_struct_type = ArkStructType.from_type_name(struct_type)
        if ark_struct_type in _STRUCT_READERS:
            return _STRUCT_READERS[ark_struct_type](bb, 0)
        props: List[ArkProperty] = []
        while bb.has_more():
            p = ArkProperty.read_property(bb)
            if p is None:
                break
            props.append(p)
        return ArkPropertyContainer(props)

    @staticmethod
    def _read_struct_keyed_map(key: str, position: int, bb: "ArkBinaryParser", key_params: int) -> "ArkProperty":
        """A TMap with struct keys (e.g. TMap<FVector, UObject*>).

        Read from the type tree the tag spells out: [key struct name][its params],
        [value type][value params], then [data size][tag flags], the entries to
        remove, the entry count and the entries. The data size gives the exact
        end, so an entry layout that can't be read skips the map instead of
        losing the rest of the object.
        """
        key_struct = None
        for i in range(key_params):
            name = bb.read_name()
            if i == 0:
                key_struct = name
            ArkProperty._skip_type_params(bb, bb.read_uint32())

        value_type = bb.read_value_type_by_name()
        value_params = bb.read_uint32()
        value_struct = None
        for i in range(value_params):
            name = bb.read_name()
            if i == 0:
                value_struct = name
            ArkProperty._skip_type_params(bb, bb.read_uint32())

        data_size = bb.read_int()
        flags = bb.read_byte()
        if flags & 0x01:  # array index
            position = bb.read_int()
        if flags & 0x02:  # property guid
            bb.skip_bytes(16)
        end = bb.get_position() + data_size

        entries: List[ArkProperty] = []
        try:
            bb.read_int()  # entries to remove
            count = bb.read_int()
            for _ in range(count):
                map_key = ArkProperty._read_map_struct(bb, key_struct)
                if value_type == ArkValueType.Struct:
                    value = ArkProperty._read_map_struct(bb, value_struct)
                else:
                    value = ArkProperty.read_property_value(value_type, bb)
                entries.append(ArkProperty(map_key, value_type.name, 0, 0, value))
            if bb.get_position() != end:
                raise ValueError(f"read up to {bb.get_position()}, map ends at {end}")
        except Exception as e:
            ArkSaveLogger.warning_log(
                f"Could not read map {key} (key {key_struct}, value {value_type.name}): {e}; skipping it")
            entries = []
            bb.set_position(end)

        return ArkProperty(key, ArkValueType.Map.name, position, 0, ArkPropertyContainer(entries))

    @staticmethod
    def read_struct_map(key_type: ArkValueType, bb: "ArkBinaryParser", map_name: str) -> "ArkProperty":
        props: List[ArkProperty] = []
        if key_type == ArkValueType.Byte:
            # Enum-keyed map entry: the key is the enum value name (e.g.
            # E_ActorType_AAT::NewEnumerator0), serialized as a name reference
            # rather than a single byte.
            key_name = bb.read_name()
        else:
            key_name = ArkProperty.read_property_value(key_type, bb)
        with log_block(f"Map({key_name}:{map_name})"):
            while bb.has_more():
                p = ArkProperty.read_property(bb)
                if p is None:
                    break
                props.append(p)
        return ArkProperty(key_name, "MapProperty", 0, 0, ArkPropertyContainer(props))

    @staticmethod
    def read_set_property(key: str, value_type_name: str, position: int, bb: "ArkBinaryParser", data_size: int) -> "ArkProperty":
        value_type = bb.read_value_type_by_name()
        bb.validate_uint32(0)
        data_size = bb.read_int()
        bb.validate_byte(0)
        start_of_data = bb.get_position()
        bb.validate_uint32(0)
        count = bb.read_int()

        with log_block(f"Set({value_type})"):
            values = [ArkProperty.read_property_value(value_type, bb) for _ in range(count)]

        if start_of_data + data_size != bb.get_position():
            print("Set read incorrectly, bytes left to read, expected:", start_of_data + data_size - bb.get_position())

        if ArkSaveLogger._parser_log_enabled:
            ArkSaveLogger.parser_log(f"Read set property {key} with {count} values of type {value_type_name}")
        if ArkSaveLogger._parser_log_enabled:
            ArkSaveLogger.parser_log(f"Set values: {values}")

        prop = ArkProperty(key, value_type_name, position, 0, ArkSet(value_type, values))
    
        return prop

    @staticmethod
    def _has_struct_reader(struct_type: str) -> bool:
        """Whether this struct type has a dedicated (fixed-layout) reader.

        Types without one are read generically as a property list; see
        ``_read_struct_body`` and the guarded array backup in
        ``read_array_property``.
        """
        return ArkStructType.from_type_name(struct_type) in _STRUCT_READERS

    @staticmethod
    def read_array_property(key: str, type_: str, position: int, bb: "ArkBinaryParser", data_size: int) -> Tuple["ArkProperty", int]:
        # V14 no position in array
        bb.set_position(bb.get_position() - 4)
        array_type = bb.read_name()
        array_items = data_size
        nr_of_struct_names = bb.read_int()
        array_length = None

        if array_type != "StructProperty":
            data_size = bb.read_uint32()
            end_of_struct = bb.read_byte()
            if end_of_struct & 2:               # a property guid follows (Blueprint variables, saves written by the DevKit)
                bb.set_position(bb.get_position() + 16)
            data_start_position = bb.get_position()
            array_length = bb.read_uint32()
        else:
            end_of_struct = 0  # not used, keep for signature
            data_start_position = 0

        start_values_pos = bb.get_position()

        if array_type == "StructProperty":
            array_content_type = bb.read_name()
            data_size, position, _, _ = ArkProperty.__read_struct_header(bb, position, in_array=True, nr_of_struct_names=nr_of_struct_names)
            data_start_position = bb.get_position() - 4

            is_end = bb.position + data_size - 4 > bb.size()
            if bb.peek_name() != "" or (not is_end and bb.peek_name(data_size-4) != ""):
                if ArkSaveLogger._parser_log_enabled:
                    ArkSaveLogger.parser_log(f"Restoring position to {data_start_position} for StructProperty")
                bb.set_position(bb.position - 4)

            array_items = bb.read_uint32()
            array_end = data_start_position + data_size

            # Structs without a dedicated reader are read generically as a property
            # list (see _read_struct_body). That backup is reliable for well-formed,
            # None-terminated property-list structs but can't be guaranteed for an
            # arbitrary packed layout, so guard it: if a generic element read raises,
            # recover by skipping to the array's known end and record the type for
            # follow-up rather than failing the whole object. A dedicated reader
            # raising is a real bug, so let that propagate.
            has_reader = ArkProperty._has_struct_reader(array_content_type)

            with log_block(f"Arr({array_content_type})"):
                if ArkSaveLogger._parser_log_enabled:
                    ArkSaveLogger.parser_log(
                        f"[STRUCT ARRAY: key='none'; nr_of_value={array_items}; type={array_content_type}; bin_length={data_size}]"
                    )
                struct_array = []
                try:
                    for _ in range(array_items):
                        struct_array.append(
                            ArkProperty.read_struct_property(bb, data_size, array_content_type, True)[0]
                        )
                except Exception as exc:
                    if has_reader:
                        raise
                    ArkSaveLogger.warning_log(
                        f"Generic read of struct array '{array_content_type}' failed after "
                        f"{len(struct_array)}/{array_items} element(s): {exc}; skipping to end of array"
                    )
                    ArkSaveLogger._notify_struct_mismatch(
                        array_content_type, data_size, data_start_position, bb.position, bb
                    )
                    bb.set_position(array_end)

            prop = ArkProperty(key, type_, position, 0, struct_array)
            if bb.position != array_end:
                # The read didn't consume exactly the declared size. Record the
                # mismatch (the testbench captures these) and realign to the end.
                ArkSaveLogger.warning_log(
                    f"Array of struct '{array_content_type}' read incorrectly, "
                    f"bytes off: {array_end - bb.position}; realigning to end of array"
                )
                ArkSaveLogger._notify_struct_mismatch(
                    array_content_type, data_size, data_start_position, bb.position, bb
                )
                bb.set_position(array_end)

            return prop, start_values_pos

        # Value array branch
        with log_block(f"Arr({array_type})"):
            if ArkSaveLogger._parser_log_enabled:
                ArkSaveLogger.parser_log(
                    f"[VALUE ARRAY: key={key}; nr_of_values={array_length}; type={array_type}]"
                )

            if key == "MyPersistentBuffDatas":
                value, _ = ArkProperty.read_struct_property(bb, array_length, key, True)
                prop = ArkProperty(key, "Struct", position, 0x00, value)
            else:
                values: List[Any] = []
                for _ in range(array_length):
                    # Preserve original odd branch
                    if bb.read_uint32 == 0x09AD2622:  # pragma: no cover
                        values.append(bb.read_name())
                    else:
                        values.append(ArkProperty.read_property_value(ArkValueType.from_name(array_type), bb))

                if ArkSaveLogger._parser_log_enabled:
                    if array_type != "ByteProperty":
                        for i, v in enumerate(values):
                            ArkSaveLogger.parser_log(f"value {i}: {v}")
                    else:
                        ArkSaveLogger.parser_log(f"Array value: {values}")

                prop = ArkProperty(key, type_, position, end_of_struct, values)
                

        if ArkSaveLogger._parser_log_enabled:
            ArkSaveLogger.parser_log(f"============ END Arr({array_type}) ============")
        return prop, start_values_pos

    # ---------------------------------------------------------------------------------------------
    # Struct reading
    # ---------------------------------------------------------------------------------------------
    @staticmethod
    def __read_struct_header(bb: "ArkBinaryParser", position: int = 0, in_array: bool = False, in_map: bool = False, nr_of_struct_names: int = 1) -> Tuple[int, int, bool]:
        if nr_of_struct_names != 0:
            bb.validate_uint32(1)
        with log_block("StructHeader"):
            if nr_of_struct_names > 10:
                ArkSaveLogger.warning_log(f"Too many struct names: {nr_of_struct_names}; reverting to reading one name")
                nr_of_struct_names = 1
            if ArkSaveLogger._parser_log_enabled:
                ArkSaveLogger.parser_log(f"reading {nr_of_struct_names} names")
            for i in range(nr_of_struct_names):
                _new_name = bb.read_name()
                if ArkSaveLogger._parser_log_enabled:
                    ArkSaveLogger.parser_log(f"name {i}: {_new_name}")
                bb.validate_uint32(0)
            data_size = bb.read_uint32()
            size_byte = bb.read_byte()  # V14 unknown byte

            no_pos_values = [0, 8]
            if in_array or in_map:
                no_pos_values = []

            read_pos = (size_byte not in no_pos_values)
            if read_pos:
                position = bb.read_uint32()

            if ArkSaveLogger._parser_log_enabled:
                ArkSaveLogger.parser_log(f"pos byte={size_byte}, pos read={read_pos}, position={position}, data size={data_size}")

        return data_size, position, read_pos, size_byte

    @staticmethod
    def read_struct_property(bb: "ArkBinaryParser", data_size: int, struct_type: str, in_array: bool, nr_of_names: int = 1) -> Any:
        if not in_array:
            with log_block(f"S({struct_type})"):            
                data_size, _, _, _ = ArkProperty.__read_struct_header(bb, nr_of_struct_names=nr_of_names)
                value_position = bb.get_position()
                return ArkProperty._read_struct_body(bb, data_size, struct_type, in_array), value_position
        else:
            if ArkSaveLogger._parser_log_enabled:
                ArkSaveLogger.parser_log(f"Reading struct property {struct_type} with data size {data_size}")
            value_position = bb.get_position()
            return ArkProperty._read_struct_body(bb, data_size, struct_type, in_array), value_position

    @staticmethod
    def _read_struct_body(bb: "ArkBinaryParser", data_size: int, struct_type: str, in_array: bool) -> Any:
        ark_struct_type = ArkStructType.from_type_name(struct_type)
        
        if (ark_struct_type is not None) or in_array:
            # Known fixed-layout structs (LinearColor/Vector/Color/...) are packed
            # primitives with no None terminator. In archive parsing there is no name
            # table, so peek_name() falls back to read_string() and would mis-read their
            # packed float bytes as a string length, overflowing the buffer. Skip the
            # None probe for these and let the dedicated reader consume the exact bytes.
            if in_array and ark_struct_type not in _STRUCT_READERS and bb.peek_name() == "None":
                ArkSaveLogger.parser_log("Exiting struct (None marker)")
                return bb.read_name()
            if data_size <= 4:
                if ArkSaveLogger._parser_log_enabled:
                    ArkSaveLogger.parser_log(f"Reading struct {struct_type} as primitive value")
                return None
            if ark_struct_type in _STRUCT_READERS:
                if ArkSaveLogger._parser_log_enabled:
                    ArkSaveLogger.parser_log(f"Reading struct {struct_type} with data size {data_size}")
                return _STRUCT_READERS[ark_struct_type](bb, data_size)
            if in_array:
                # No dedicated reader for this struct type. Fall through to the
                # generic property-list read below — the designed backup for unknown
                # structs in arrays. It reads cleanly for well-formed, None-terminated
                # property-list structs, and read_array_property validates the array's
                # total size and recovers from any type it can't fully consume, so
                # this is not by itself an error. Record the type once (quietly) so it
                # is discoverable without the noise of a per-type warning.
                if struct_type not in UNSUPPORTED_STRUCTS:
                    if ArkSaveLogger._parser_log_enabled:
                        ArkSaveLogger.parser_log(
                            f"No dedicated reader for struct '{struct_type}' in array; "
                            f"reading generically as a property list"
                        )
                    UNSUPPORTED_STRUCTS.append(struct_type)

        if ArkSaveLogger._parser_log_enabled:
            ArkSaveLogger.parser_log(f"Reading struct {struct_type} with data size {data_size} as property list at position {bb.get_position()}")
        # Fallback: struct as property list
        position = bb.get_position()
        props = ArkProperty.read_struct_properties(bb, struct_end=position + data_size)
        if bb.get_position() != position + data_size and not in_array:
            ArkSaveLogger.warning_log(f"WARNING: Struct reading position mismatch for type {struct_type}")
            ArkSaveLogger.warning_log(
                f"StructType: {struct_type}, DataSize: {data_size}, Position: {position}, CurrentPosition: {bb.get_position()}"
            )
            # Notify any registered debug handler (e.g. the testbench recorder).
            ArkSaveLogger._notify_struct_mismatch(struct_type, data_size, position, bb.get_position(), bb)
            bb.set_position(position + data_size)
        return props

    @staticmethod
    def read_struct_properties(bb: "ArkBinaryParser", struct_end: int = -1) -> ArkPropertyContainer:
        props: List[ArkProperty] = []
        plain = _plain_properties.applies_to(bb)
        while not props or bb.has_more():
            if plain:
                _plain_properties.read_plain(bb, props, bb.size(), ArkProperty)
                if props and not bb.has_more():
                    break
            struct_property = ArkProperty.read_property(bb, struct_end=struct_end)
            if struct_property is None:
                break
            if ArkSaveLogger._parser_log_enabled:
                ArkSaveLogger.parser_log(
                    f"Struct properties: {struct_property.name} {struct_property.type} {struct_property.value}"
                )
            props.append(struct_property)

        if ArkSaveLogger._parser_log_enabled:
            ArkSaveLogger.parser_log(f"Read {len(props)} struct properties")
        return ArkPropertyContainer(props)

    # ---------------------------------------------------------------------------------------------
    # Misc helpers
    # ---------------------------------------------------------------------------------------------
    @staticmethod
    def read_property_value(value_type: ArkValueType, bb: "ArkBinaryParser") -> Any:
        if value_type in _SIMPLE_SPECS:
            return _SIMPLE_SPECS[value_type].reader(bb)
        if value_type == ArkValueType.Byte:
            return bb.read_unsigned_byte()
        # if value_type == ArkValueType.Struct:
        #     prop, _ = ArkProperty.read_struct_property(bb, bb.read_int(), True)
        #     return prop
        raise RuntimeError(f"Cannot read value type: {value_type} at position {bb.get_position()}")

    @staticmethod
    def read_soft_object_property_value(bb: "ArkBinaryParser") -> str:
        with log_block("SfO"):
            names = []
            while bb.peek_int() != 0:
                obj_name = bb.read_name()
                names.append(obj_name)
            bb.validate_bytes_as_string("00 00 00 00", 4)
            ArkSaveLogger.parser_log(f"Read soft object property {names}")
            return names

    @staticmethod
    def _fixup_if_left(bb: "ArkBinaryParser", start: int, size: int, label: str) -> None:
        if bb.get_position() != start + size:
            remaining = bb.read_bytes(start + size - bb.get_position())
            ArkSaveLogger.parser_log(f"{label} read incorrectly, bytes left to read: {remaining}")

    def __str__(self):
        return f"ArkProperty(name={self.name}, type={self.type}, value={self.value})"
