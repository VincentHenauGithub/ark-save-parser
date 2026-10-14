"""Converting game objects of pre-UE5.5 saves (version < 14) to the newer format.

ARK's UE5.5 update changed how a property's tag is written. The old tag gives the
type as one name and follows it with fields that depend on the type (the struct
name, an array's element type, a bool's value), then a byte that says whether a
property GUID follows. The new tag gives the type as a tree of names
(StructProperty -> Vector -> /Script/CoreUObject) and ends in a flags byte: array
index present, bool true, struct serialized natively.

Values are written as before, with two exceptions: the property lists of structs
use the new tags too, and an array of structs no longer repeats a tag for its
elements. The object's header differs in one place: the old format has a byte
after the section index where the new one has a 16-bit value.

The old tags leave out part of what the new ones hold: the package of a struct or
an enum, the GUID of a blueprint struct, the struct types inside maps and sets,
and whether a struct is serialized natively. Those come from the tables below,
taken from version-14 saves. A struct missing from them gets /Script/ShooterGame
as its package and a warning; a map or set of structs missing from them can't be
converted.
"""
import struct
from typing import Callable, Dict, Optional, Tuple

from arkparse.logging import ArkSaveLogger


TypeName = Tuple[str, Tuple["TypeName", ...]]

# Flags of a version-14 property tag
HAS_ARRAY_INDEX = 0x01
HAS_BINARY_OR_NATIVE_SERIALIZE = 0x08
BOOL_TRUE = 0x10

# The struct types as version-14 saves write them
STRUCT_TYPES: Dict[str, str] = {name: f"StructProperty({name}({package}))" for name, package in {
    "ARKDinoData": "/Script/ShooterGame",
    "BPNetExecParams": "/Script/Engine",
    "Color": "/Script/CoreUObject",
    "CraftingResourceRequirement": "/Script/ShooterGame",
    "CustomCosmeticAdditionalSettings": "/Script/ShooterGame",
    "CustomItemByteArray": "/Script/ShooterGame",
    "CustomItemByteArrays": "/Script/ShooterGame",
    "CustomItemData": "/Script/ShooterGame",
    "CustomItemDoubles": "/Script/ShooterGame",
    "DinoAncestorsEntry": "/Script/ShooterGame",
    "Guid": "/Script/CoreUObject",
    "IntPoint": "/Script/CoreUObject",
    "ItemCraftQueueEntry": "/Script/ShooterGame",
    "ItemNetID": "/Script/ShooterGame",
    "ItemNetInfo": "/Script/ShooterGame",
    "LinearColor": "/Script/CoreUObject",
    "MarketInfo": "/Script/ShooterGame",
    "MarketSellOrder": "/Script/ShooterGame",
    "MarketTradeData": "/Script/ShooterGame",
    "PaintingKeyValue": "/Script/ShooterGame",
    "PlayerDeathReason": "/Script/ShooterGame",
    "PrimalCharacterStatusValueModifier": "/Script/ShooterGame",
    "PrimalSaddleStructure": "/Script/ShooterGame",
    "PrimalWirelessReferences": "/Script/ShooterGame",
    "Quat": "/Script/CoreUObject",
    "Rotator": "/Script/CoreUObject",
    "ServerCustomFolder": "/Script/ShooterGame",
    "SkillCooldown": "/Script/ShooterGame",
    "SkinNetMessageParams": "/Script/ShooterGame",
    "StorageInterfaceItemData": "/Script/ShooterGame",
    "Transform": "/Script/CoreUObject",
    "UniqueNetIdRepl": "/Script/Engine",
    "UnreplicatedEggData": "/Script/ShooterGame",
    "Vector": "/Script/CoreUObject",
    "Vector2D": "/Script/CoreUObject",
}.items()}
# Blueprint structs carry their GUID as well
STRUCT_TYPES.update({name: f"StructProperty({name}({package}),{guid})" for name, package, guid in [
    ("ByteArray", "/Game/LostColony/Structures/TekBunker/Structs/ByteArray",
     "b79dbe46-422b-e7c8-932f-608e56c1a70f"),
    ("FishtankLayoutSettings", "/Game/Packs/TidesOfFortune/Structures/Fishtank/Structs/FishtankLayoutSettings",
     "4ff1979f-4325-2df3-8375-2a865d909858"),
    ("Gacha_ResourceStruct", "/Game/Extinction/Dinos/Gacha/Gacha_ResourceStruct",
     "688a73e0-3316-ad3c-ca82-2ea9258c16cc"),
    ("GeneTraitStruct", "/Game/Packs/Steampunk/Weapons/GeneScanner/Gameplay/GeneTraits/GeneTraitStruct",
     "c645c0c9-4a55-03da-1c38-13a3cb71e2ab"),
    ("GigantoraptorBonded_Struct", "/Game/ASA/Dinos/Gigantoraptor/GigantoraptorBonded_Struct",
     "5d3eb460-4ee5-20c5-b2b7-b8bd5dc19fe2"),
    ("PetDisplayDinoInfo", "/Game/LostColony/Structures/ShoulderPetDisplayStand/Structs/PetDisplayDinoInfo",
     "d3fca365-4318-2d00-8425-ae87b642d99a"),
    ("STR_DinoFoliage_FoliageGenerationInfo", "/Game/Packs/Frontier/CoreBlueprints/DinoFoliage/STR_DinoFoliage_FoliageGenerationInfo",
     "4510a4ec-4a0b-bbf1-a5e4-a09d97fbb5dc"),
    ("Struct_PatrolGroupSavedData", "/Game/LostColony/CoreBlueprints/Patrols/Structs/Struct_PatrolGroupSavedData",
     "b87007fd-454a-d37a-8643-a49d275a3b14"),
]})

# Structs whose tags have HAS_BINARY_OR_NATIVE_SERIALIZE set. Most of them are
# written as raw values; CustomItemData is a property list all the same.
NATIVE_STRUCTS = frozenset({
    "Color", "CustomItemData", "Guid", "IntPoint", "LinearColor", "Quat", "Rotator",
    "UniqueNetIdRepl", "Vector", "Vector2D",
})

ENUM_PACKAGES: Dict[str, str] = {
    "EBabyCuddleType": "/Script/ShooterGame",
    "EMedicalStandMode": "/Game/LostColony/Structures/MedicalStand/Enums/EMedicalStandMode",
    "EMovementMode": "/Script/Engine",
    "EPrimalEquipmentType": "/Script/Engine",
    "EPrimalStructureElevatorState": "/Script/ShooterGame",
    "ESeedCropPhase": "/Script/ShooterGame",
    "E_DinoCompanion_ShortDistanceBehavior": "/Game/Packs/Wasteland/Dinos/CompanionDino/CoreBlueprints/E_DinoCompanion_ShortDistanceBehavior",
    "E_DinoCompanion_WhistleSkills": "/Game/Packs/Wasteland/Dinos/CompanionDino/CoreBlueprints/E_DinoCompanion_WhistleSkills",
    "E_NocturnalStateLock": "/Game/PrimalEarth/CoreBlueprints/E_NocturnalStateLock",
    "E_ParrotImitationTypes": "/Game/Packs/TidesOfFortune/Dinos/Parrot/CoreBlueprints/E_ParrotImitationTypes",
    "E_StegoBackplateMode": "/Game/PrimalEarth/Dinos/Stego/E_StegoBackplateMode",
    "E_YoungIceFox_MoralSupportState": "/Game/LostColony/Dinos/YoungIceFox/CoreBlueprints/E_YoungIceFox_MoralSupportState",
    "Para_WarningMode": "/Game/PrimalEarth/Dinos/Para/Para_WarningMode",
}

# Maps and sets that hold structs, by property name: the old tags only say "StructProperty"
CONTAINER_TYPES: Dict[str, str] = {
    "FoliageGenerationInfo": f"MapProperty(SoftObjectProperty,{STRUCT_TYPES['STR_DinoFoliage_FoliageGenerationInfo']})",
    "modules": f"MapProperty({STRUCT_TYPES['Vector']},ObjectProperty)",
    "SellOrders": f"MapProperty(Int64Property,{STRUCT_TYPES['MarketSellOrder']})",
    "WirelessExchangeRefs": f"MapProperty(NameProperty,{STRUCT_TYPES['PrimalWirelessReferences']})",
    "WirelessItems": f"MapProperty(ObjectProperty,{STRUCT_TYPES['StorageInterfaceItemData']})",
}

# Structs whose properties version-14 saves write in another order than older ones
# (the order a property list is read in doesn't matter to the game, but does to
# the readers of some structs here)
PROPERTY_ORDER: Dict[str, Tuple[str, ...]] = {
    "CustomItemData": (
        "CustomDataBytes", "CustomDataDoubles", "CustomDataStrings", "CustomDataFloats",
        "CustomDataObjects", "CustomDataClasses", "CustomDataNames", "UniquePaintingIdMap",
        "PaintingRevisionMap", "CustomDataName", "CustomDataSoftClasses",
    ),
}

_FIXED_SIZES = {
    "BoolProperty": 1, "ByteProperty": 1, "Int8Property": 1,
    "Int16Property": 2, "UInt16Property": 2,
    "IntProperty": 4, "UInt32Property": 4, "FloatProperty": 4,
    "Int64Property": 8, "UInt64Property": 8, "DoubleProperty": 8,
}


# Values that hold names, or whose size is in the value
_CONVERTED_TYPES = frozenset({"NameProperty", "EnumProperty", "StrProperty", "ObjectProperty", "SoftObjectProperty"})


class LegacyConversionError(ValueError):
    pass


_warned_about = set()


def _warn_once(message: str):
    if message not in _warned_about:
        _warned_about.add(message)
        ArkSaveLogger.warning_log(message)


def parse_type_name(text: str) -> TypeName:
    """Read a type written as in the tables above: `MapProperty(NameProperty,StructProperty(...))`."""
    def node(pos: int) -> Tuple[TypeName, int]:
        end = pos
        while end < len(text) and text[end] not in "(),":
            end += 1
        name, children = text[pos:end], []
        if end < len(text) and text[end] == "(":
            end += 1
            while True:
                child, end = node(end)
                children.append(child)
                end += 1
                if text[end - 1] == ")":
                    break
        return (name, tuple(children)), end

    type_name, end = node(0)
    if end != len(text):
        raise ValueError(f"Malformed type name {text}")
    return type_name


def _simple(name: str) -> TypeName:
    return (name, ())


class LegacyObjectConverter:
    """Rewrites one game object binary of a version-13 save in the version-14 format.

    `names` resolves the name ids in the binary (the source save's name table, or
    the part of it an export recorded); `encode_name` gives the id of a name in
    the target save. Name ids are re-encoded, everything else is copied.
    """

    def __init__(self, binary: bytes, names: Dict[int, str], encode_name: Callable[[str], int]):
        self.binary = bytes(binary)
        self.names = names
        self.encode_name = encode_name
        self.position = 0

    def convert(self) -> bytes:
        out = bytearray()
        class_name, number = self._read_name()
        if "AnimSequence" in class_name:
            # Read without properties (see ArkGameObject), and laid out differently
            raise LegacyConversionError(f"Can't convert {class_name} objects")
        out += self._write_name(class_name, number)
        out += self._bytes(4)                   # always 0
        name_count = self._i32()
        out += struct.pack("<i", name_count)
        for _ in range(name_count):             # object names, stored as strings
            out += self._string()
        out += self._bytes(4)                   # section
        out += struct.pack("<H", self._u8())    # one byte became two
        out += self._properties()
        out += self.binary[self.position:]      # the object's UUID
        return bytes(out)

    # Reading

    def _bytes(self, count: int) -> bytes:
        if self.position + count > len(self.binary):
            raise LegacyConversionError(f"Read past the end of the object at {self.position}")
        data = self.binary[self.position:self.position + count]
        self.position += count
        return data

    def _u8(self) -> int:
        return self._bytes(1)[0]

    def _i16(self) -> int:
        return struct.unpack("<h", self._bytes(2))[0]

    def _i32(self) -> int:
        return struct.unpack("<i", self._bytes(4))[0]

    def _peek_u32(self, offset: int = 0) -> Optional[int]:
        position = self.position + offset
        if position + 4 > len(self.binary):
            return None
        return struct.unpack_from("<I", self.binary, position)[0]

    def _read_name(self) -> Tuple[str, int]:
        position = self.position
        name_id, number = struct.unpack("<Ii", self._bytes(8))
        name = self.names.get(name_id)
        if name is None:
            raise LegacyConversionError(f"Unknown name id {name_id:#x} at {position}")
        return name, number

    def _string(self) -> bytes:
        length = self._i32()
        return struct.pack("<i", length) + self._bytes(length if length >= 0 else -2 * length)

    def _is_property_list(self) -> bool:
        """Whether a list of tagged properties (or its None) starts here."""
        name = self.names.get(self._peek_u32())
        if name == "None":
            return True
        type_name = self.names.get(self._peek_u32(8))
        return name is not None and type_name is not None and type_name.endswith("Property")

    # Writing

    def _write_name(self, name: str, number: int = 0) -> bytes:
        return struct.pack("<Ii", self.encode_name(name), number)

    def _name(self) -> bytes:
        return self._write_name(*self._read_name())

    def _type_name(self, type_name: TypeName) -> bytes:
        name, children = type_name
        return self._write_name(name) + struct.pack("<I", len(children)) \
            + b"".join(self._type_name(child) for child in children)

    # Properties

    def _properties(self, struct_name: Optional[str] = None) -> bytes:
        properties = []
        while True:
            name, number = self._read_name()
            if name == "None":
                break
            properties.append((name, self._write_name(name, number) + self._property(name)))
        order = PROPERTY_ORDER.get(struct_name)
        if order is not None:
            properties.sort(key=lambda p: order.index(p[0]) if p[0] in order else len(order))
        return b"".join(p for _, p in properties) + self._write_name("None")

    def _property(self, name: str) -> bytes:
        """The rest of a property after its name."""
        value_type, _ = self._read_name()
        size = self._i32()
        array_index = self._i32()
        flags = HAS_ARRAY_INDEX if array_index != 0 else 0

        # The fields between the type and the property GUID flag
        if value_type == "BoolProperty":
            flags |= BOOL_TRUE if self._u8() else 0
        elif value_type == "StructProperty":
            struct_name, _ = self._read_name()
            self._bytes(16)  # struct GUID
        elif value_type in ("ByteProperty", "EnumProperty"):
            enum_name, _ = self._read_name()
        elif value_type in ("ArrayProperty", "SetProperty"):
            inner_type, _ = self._read_name()
        elif value_type == "MapProperty":
            key_type, _ = self._read_name()
            map_value_type, _ = self._read_name()
        if self._u8():
            self._bytes(16)  # property GUID, which the new tags leave out

        start = self.position
        if value_type == "BoolProperty":
            type_name, value = _simple(value_type), b""
        elif value_type == "StructProperty":
            type_name = self._struct_type(struct_name)
            value, native = self._struct_value(struct_name, size)
            if struct_name in NATIVE_STRUCTS or (struct_name not in STRUCT_TYPES and native):
                flags |= HAS_BINARY_OR_NATIVE_SERIALIZE
        elif value_type in ("ByteProperty", "EnumProperty"):
            type_name, value = self._enum(value_type, enum_name, size)
        elif value_type == "ArrayProperty":
            type_name, value, native = self._array(inner_type, size)
            if native:
                flags |= HAS_BINARY_OR_NATIVE_SERIALIZE
        elif value_type in ("SetProperty", "MapProperty"):
            inner = (inner_type,) if value_type == "SetProperty" else (key_type, map_value_type)
            type_name, value = self._container(name, value_type, inner)
        else:
            type_name = _simple(value_type)
            value = self._element(value_type, size)

        if self.position != start + size:
            raise LegacyConversionError(
                f"{name} ({value_type}): read {self.position - start} of its {size} bytes")

        out = self._type_name(type_name) + struct.pack("<iB", len(value), flags)
        if flags & HAS_ARRAY_INDEX:
            out += struct.pack("<i", array_index)
        return out + value

    def _struct_type(self, struct_name: str) -> TypeName:
        known = STRUCT_TYPES.get(struct_name)
        if known is not None:
            return parse_type_name(known)
        _warn_once(f"Struct type {struct_name} is unknown in version-14 saves, "
                   f"assuming it is in /Script/ShooterGame")
        return ("StructProperty", ((struct_name, (_simple("/Script/ShooterGame"),)),))

    def _struct_value(self, struct_name: str, size: Optional[int]) -> Tuple[bytes, bool]:
        """A struct: a property list, or raw values (then `size` is needed)."""
        if self._is_property_list():
            return self._properties(struct_name), False
        if size is None:
            raise LegacyConversionError(f"Struct of unknown size at {self.position}")
        return self._bytes(size), True

    def _enum(self, value_type: str, enum_name: str, size: int) -> Tuple[TypeName, bytes]:
        if enum_name == "None":
            return _simple(value_type), self._bytes(size)
        package = ENUM_PACKAGES.get(enum_name)
        if package is None:
            _warn_once(f"Enum {enum_name} is unknown in version-14 saves, "
                       f"assuming it is in /Script/ShooterGame")
            package = "/Script/ShooterGame"
        enum = (enum_name, (_simple(package),))
        if value_type == "EnumProperty":
            type_name = (value_type, (enum, _simple("ByteProperty")))
        else:
            type_name = (value_type, (enum,))
        # A ByteProperty holding an enum stores the value's name
        return type_name, self._element("NameProperty", size) if size == 8 else self._bytes(size)

    def _array(self, inner_type: str, size: int) -> Tuple[TypeName, bytes, bool]:
        end = self.position + size
        count = self._i32()
        out = struct.pack("<i", count)
        if inner_type != "StructProperty":
            if inner_type in _FIXED_SIZES or inner_type in _CONVERTED_TYPES:
                for _ in range(count):
                    out += self._element(inner_type, None)
            else:
                out += self._element(inner_type, end - self.position)
            return ("ArrayProperty", (_simple(inner_type),)), out, False

        # The old format repeats a tag for the elements: name, type, size, index,
        # struct name, struct GUID and property GUID flag.
        self._read_name()
        self._read_name()
        self._i32()
        self._i32()
        struct_name, _ = self._read_name()
        self._bytes(16)
        if self._u8():
            self._bytes(16)

        native = False
        if count and not self._is_property_list():
            native = True
            out += self._bytes(end - self.position)
        else:
            for _ in range(count):
                out += self._properties(struct_name)
        if struct_name in NATIVE_STRUCTS or struct_name in STRUCT_TYPES:
            native = struct_name in NATIVE_STRUCTS
        return ("ArrayProperty", (self._struct_type(struct_name),)), out, native

    def _container(self, name: str, value_type: str, inner: Tuple[str, ...]) -> Tuple[TypeName, bytes]:
        """A set or map: elements to remove (none), then the elements."""
        if "StructProperty" in inner:
            known = CONTAINER_TYPES.get(name)
            if known is None:
                raise LegacyConversionError(f"Can't tell the struct types in {value_type} {name}")
            type_name = parse_type_name(known)
        else:
            type_name = (value_type, tuple(_simple(t) for t in inner))

        removed = self._i32()
        if removed:
            raise LegacyConversionError(f"{value_type} {name} lists {removed} element(s) to remove")
        count = self._i32()
        out = struct.pack("<ii", removed, count)
        for _ in range(count):
            for element_type in type_name[1]:
                if element_type[0] == "StructProperty":
                    out += self._struct_value(element_type[1][0][0], None)[0]
                else:
                    out += self._element(element_type[0], None)
        return type_name, out

    def _element(self, value_type: str, size: Optional[int]) -> bytes:
        """One value of a simple type: a property's value or an element of an
        array, set or map. `size`, when known, bounds what is left of it."""
        fixed = _FIXED_SIZES.get(value_type)
        if fixed is not None:
            return self._bytes(fixed)
        if value_type in ("NameProperty", "EnumProperty"):
            return self._name()
        if value_type == "StrProperty":
            return self._string()
        if value_type == "ObjectProperty":
            return self._object_reference()
        if value_type == "SoftObjectProperty":
            return self._soft_object_path()
        if size is not None:
            _warn_once(f"Copying {value_type} values as they are")
            return self._bytes(size)
        raise LegacyConversionError(f"Can't convert a {value_type} value at {self.position}")

    def _object_reference(self) -> bytes:
        reference_type = self._i16()
        out = struct.pack("<h", reference_type)
        if reference_type in (1, 256):      # by path, a name
            return out + self._name()
        if reference_type == 0:             # by UUID
            return out + self._bytes(16)
        if reference_type == 4:             # by id
            return out + self._bytes(4)
        raise LegacyConversionError(f"Unknown object reference type {reference_type} at {self.position - 2}")

    def _soft_object_path(self) -> bytes:
        out = bytearray()
        while self._peek_u32() != 0:
            out += self._name()
        return bytes(out) + self._bytes(4)


def convert_legacy_object(binary: bytes, names: Dict[int, str], encode_name: Callable[[str], int]) -> bytes:
    """Rewrite a game object binary of a version-13 save in the version-14 format; see
    `LegacyObjectConverter`."""
    return LegacyObjectConverter(binary, names, encode_name).convert()
