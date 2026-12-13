import struct
from dataclasses import dataclass
from typing import TYPE_CHECKING
from .object_reference import ObjectReference
from arkparse.logging import ArkSaveLogger
from .ark_key_value_pair import ArkKeyValuePair

if TYPE_CHECKING:   
    from arkparse.parsing import ArkBinaryParser
    from arkparse.parsing._property_writer import PropertyWriter

@dataclass
class ArkByteArray:
    size: int
    data: bytes

    def __init__(self, ark_binary_data: "ArkBinaryParser"):
        ark_binary_data.validate_name("Bytes")
        ark_binary_data.validate_name("ArrayProperty")
        ark_binary_data.validate_uint32(1)
        ark_binary_data.validate_name("ByteProperty")
        ark_binary_data.validate_uint32(0)

        ark_binary_data.read_uint32() # total size
        ark_binary_data.validate_byte(0)

        self.size = ark_binary_data.read_uint32()
        self.data = ark_binary_data.read_bytes(self.size) if self.size > 0 else b''

        ark_binary_data.validate_name("None")

    def to_json_obj(self):
        return { "size": self.size, "data": self.data.__str__() }

@dataclass
class ArkCustomItemData:
    byte_arrays: list[ArkByteArray] = None
    doubles: list[float] = None
    floats: list[float] = None
    strings: list[str] = None
    classes: list[ObjectReference] = None
    objects: list[ObjectReference] = None
    names: list[str] = None
    painting_id_map: list[ArkKeyValuePair] = None
    painting_revision_map: list[ArkKeyValuePair] = None
    custom_data_name: str = None
    custom_data_soft_classes: list[str] = None

    skins: list[str] = None

    def __init__(self, ark_binary_data: "ArkBinaryParser"):
        with ark_binary_data.save_context.unknown_names_allowed():
            self.__read_body(ark_binary_data)

    def _present(self, ark_binary_data: "ArkBinaryParser", name: str) -> bool:
        # The sections are tagged properties, which UE leaves out when they hold
        # their default value. Vanilla always writes them; a modded struct (e.g.
        # Dragontopia's CachedFuelData) may carry only CustomDataStrings.
        if ark_binary_data.peek_name() == name:
            return True
        ArkSaveLogger.parser_log(f"CustomItemData section {name} absent")
        self._absent.add(name)
        return False

    def __read_body(self, ark_binary_data: "ArkBinaryParser"):
        # Which always-written sections were missing, so to_bytes writes back
        # the same layout. Instances built via __new__ (cryopod writer) lack
        # this attribute and write every section.
        self._absent = set()
        self.byte_arrays = []
        total_size = None
        if self._present(ark_binary_data, "CustomDataBytes"):
            total_size = self.__read_header(ark_binary_data)
            ArkSaveLogger.parser_log(f"Reading CustomItemData at position {ark_binary_data.position}, expected size: {total_size} bytes")
            self._read_arrays(ark_binary_data)
        else:
            self.nr_of_arrays = 0

        self.objects = []
        self.painting_id_map = []
        self.painting_revision_map = []
        self.custom_data_soft_classes = []
        self.skins = []

        # Which of the optional sections were present, so to_bytes writes
        # back the same layout (an absent section is not an empty one).
        self.has_objects = False
        self.has_painting_id_map = False
        self.has_painting_revision_map = False
        self.has_soft_classes = False

        self.doubles = self.__read_custom_data_doubles(ark_binary_data) \
            if self._present(ark_binary_data, "CustomDataDoubles") else []
        self.strings = self.__read_custom_data_strings(ark_binary_data) \
            if self._present(ark_binary_data, "CustomDataStrings") else []
        self.floats = self._read_custom_data_floats(ark_binary_data) \
            if self._present(ark_binary_data, "CustomDataFloats") else []
        if ark_binary_data.peek_name() == "CustomDataObjects": # check if CustomDataObjects is present
            ArkSaveLogger.parser_log("CustomDataObjects found, reading objects...")
            self.has_objects = True
            self.objects = self.__read_custom_data_objects(ark_binary_data)
        self.classes = self.__read_custom_data_classes(ark_binary_data) \
            if self._present(ark_binary_data, "CustomDataClasses") else []
        self.names = self.__read_custom_data_names(ark_binary_data) \
            if self._present(ark_binary_data, "CustomDataNames") else []
        
        if ark_binary_data.peek_name() == "UniquePaintingIdMap":  # check if UniquePaintingIdMap is present
            ArkSaveLogger.parser_log("UniquePaintingIdMap found, reading painting ID map...")
            self.has_painting_id_map = True
            self.painting_id_map = self.__read_painting_id_map(ark_binary_data)
        if ark_binary_data.peek_name() == "PaintingRevisionMap":  # check if PaintingRevisionMap is present
            ArkSaveLogger.parser_log("PaintingRevisionMap found, reading painting revision map...")
            self.has_painting_revision_map = True
            self.painting_revision_map = self.__read_painting_revision_map(ark_binary_data)
        self.custom_data_name = self.__read_custom_data_name(ark_binary_data) \
            if self._present(ark_binary_data, "CustomDataName") else None
        if ark_binary_data.peek_name() == "CustomDataSoftClasses":  # check if CustomDataSoftClasses is present
            ArkSaveLogger.parser_log("CustomDataSoftClasses found, reading custom data soft classes...")
            self.has_soft_classes = True
            self.custom_data_soft_classes = self.__read_custom_data_soft_classes(ark_binary_data)

        # Check for any extra strings
        # if ark_binary_data.peek_name() != "None":
        #     skins_length = ark_binary_data.read_uint32()
        #     ark_binary_data.validate_byte(0)
        #     nr_of_strings = ark_binary_data.read_uint32()
        #     for _ in range(nr_of_strings):
        #         bp = ark_binary_data.read_string()
        #         shorthand = ark_binary_data.read_string()
        #         ark_binary_data.validate_uint32(0)
        #         self.skins.append([bp, shorthand])

        ark_binary_data.validate_name("None")

        # Some modded CustomItemData (e.g. the Cryopods mod) append extra empty
        # trailing sections, each serialized as a [uint32 0][None] pair. Vanilla
        # data has none of these, so this loop is a no-op there; the next array
        # element starts with a real name ("CustomDataBytes") whose first 4 bytes
        # are non-zero, which stops the loop.
        while (ark_binary_data.size() - ark_binary_data.position) >= 12 \
                and ark_binary_data.peek_int() == 0 \
                and ark_binary_data.peek_name(4) == "None":
            ark_binary_data.read_uint32()   # 0
            ark_binary_data.read_name()     # None
            ArkSaveLogger.parser_log("Consumed trailing [0][None] padding in CustomItemData")

        ArkSaveLogger.parser_log(f"CustomItemData of type {self.custom_data_name} read successfully, total size: {total_size} bytes")
        for string in self.strings:
            ArkSaveLogger.parser_log(f"String: {string}")
        for obj in self.objects:
            ArkSaveLogger.parser_log(f"Object: {obj}")
        for double in self.doubles:
            ArkSaveLogger.parser_log(f"Double: {double}")
        for float_value in self.floats:
            ArkSaveLogger.parser_log(f"Float: {float_value}")
        for name in self.names:
            ArkSaveLogger.parser_log(f"Name: {name}")

    def to_json_obj(self, include_byte_arrays: bool = False):
        json_obj = { "doubles": self.doubles,
                     "floats": self.floats,
                     "strings": self.strings,
                     "classes": self.classes,
                     "objects": self.objects,
                     "painting_id_map": self.painting_id_map,
                     "painting_revision_map": self.painting_revision_map,
                     "custom_data_name": self.custom_data_name,
                     "custom_data_soft_classes": self.custom_data_soft_classes }

        if include_byte_arrays:
            json_obj["byte_arrays"] = self.byte_arrays

        return json_obj

    def to_bytes(self, writer: "PropertyWriter") -> bytes:
        """The struct's body (its properties up to the closing None), laid out as
        the reader above expects it -- the inverse of the constructor."""
        w = writer
        absent = getattr(self, "_absent", ())

        body = b""
        if "CustomDataBytes" not in absent:
            byte_arrays = []
            for b in self.byte_arrays or []:
                data = bytes(b.data)
                byte_arrays.append(w.property("Bytes", ("ArrayProperty", "ByteProperty"),
                                              struct.pack("<I", len(data)) + data) + w.none())
            body += w.struct("CustomDataBytes", "CustomItemByteArrays",
                             w.array("ByteArrays", ("StructProperty", "CustomItemByteArray", "/Script/ShooterGame"),
                                     byte_arrays) + w.none())

        if "CustomDataDoubles" not in absent:
            body += w.struct("CustomDataDoubles", "CustomItemDoubles",
                             w.array("Doubles", ("DoubleProperty",),
                                     [struct.pack("<d", v) for v in self.doubles or []]) + w.none())
        if "CustomDataStrings" not in absent:
            body += w.array("CustomDataStrings", ("StrProperty",), [w.string(s) for s in self.strings or []])
        if "CustomDataFloats" not in absent:
            body += w.array("CustomDataFloats", ("FloatProperty",), [struct.pack("<f", v) for v in self.floats or []])
        if self.has_objects or self.objects:
            body += w.array("CustomDataObjects", ("ObjectProperty",), [o.to_bytes(w) for o in self.objects])
        if "CustomDataClasses" not in absent:
            body += w.array("CustomDataClasses", ("ObjectProperty",), [c.to_bytes(w) for c in self.classes or []])
        if "CustomDataNames" not in absent:
            body += w.array("CustomDataNames", ("NameProperty",), [w.name(n) for n in self.names or []])

        painting_type = ("StructProperty", "PaintingKeyValue", "/Script/ShooterGame")
        if self.has_painting_id_map or self.painting_id_map:
            body += w.array("UniquePaintingIdMap", painting_type,
                            [p.to_bytes(w) + w.none() for p in self.painting_id_map or []])
        if self.has_painting_revision_map or self.painting_revision_map:
            body += w.array("PaintingRevisionMap", painting_type,
                            [p.to_bytes(w) + w.none() for p in self.painting_revision_map or []])

        if "CustomDataName" not in absent:
            body += w.property("CustomDataName", ("NameProperty",), w.name(self.custom_data_name))
        if self.has_soft_classes or self.custom_data_soft_classes:
            # With a name table each soft class is one name plus an (empty) sub-path.
            body += w.array("CustomDataSoftClasses", ("SoftObjectProperty",),
                            [w.name(c) + w.string(None) for c in self.custom_data_soft_classes or []])

        return body + w.none()

    def __read_header(self, ark_binary_data: "ArkBinaryParser"):
        total_size = self.__read_struct_start(ark_binary_data, "CustomDataBytes", "CustomItemByteArrays")
        ArkSaveLogger.parser_log(f"CustomItemData total size: {total_size} bytes")

        return total_size
    
    def _read_arrays(self, ark_binary_data: "ArkBinaryParser"):
        arr_size, arr_start = self.__read_array_header(ark_binary_data)

        nr_of_arrays = ark_binary_data.read_uint32()
        self.nr_of_arrays = nr_of_arrays

        if nr_of_arrays == 0:
            ark_binary_data.validate_name("None")
            return

        for _ in range(nr_of_arrays):
            byte_array = ArkByteArray(ark_binary_data)
            if self.byte_arrays is None:
                self.byte_arrays = []
            self.byte_arrays.append(byte_array)

        if ark_binary_data.position != arr_start + arr_size:
            raise ValueError(f"Expected to read {arr_size} bytes, but read {ark_binary_data.position - arr_start} bytes")

        ark_binary_data.validate_name("None")
    
    def __read_array_header(self, ark_binary_data: "ArkBinaryParser"):
        ark_binary_data.validate_name("ByteArrays")
        ark_binary_data.validate_name("ArrayProperty")
        ark_binary_data.validate_uint32(1)
        ark_binary_data.validate_name("StructProperty")
        ark_binary_data.validate_uint32(1)
        ark_binary_data.validate_name("CustomItemByteArray")
        ark_binary_data.validate_uint32(1)
        ark_binary_data.validate_name("/Script/ShooterGame")
        ark_binary_data.validate_uint32(0)

        arr_size = ark_binary_data.read_uint32()
        ark_binary_data.validate_byte(0)
        arr_items = ark_binary_data.position

        return arr_size, arr_items
    
    def __read_custom_data_doubles(self, ark_binary_data: "ArkBinaryParser"):
        self.__read_struct_start(ark_binary_data, "CustomDataDoubles", "CustomItemDoubles")

        ark_binary_data.validate_name("Doubles")
        ark_binary_data.validate_name("ArrayProperty")
        ark_binary_data.validate_uint32(1)
        ark_binary_data.validate_name("DoubleProperty")
        ark_binary_data.validate_uint32(0)
        ark_binary_data.read_uint32() # size of the data in bytes
        ark_binary_data.validate_byte(0)
        nr_of_values = ark_binary_data.read_uint32()

        doubles = [ark_binary_data.read_double() for _ in range(nr_of_values)]

        ark_binary_data.validate_name("None")

        return doubles
    
    def __read_custom_data_strings(self, ark_binary_data: "ArkBinaryParser"):
        ark_binary_data.validate_name("CustomDataStrings")
        ark_binary_data.validate_name("ArrayProperty")
        ark_binary_data.validate_uint32(1)
        ark_binary_data.validate_name("StrProperty")
        ark_binary_data.validate_uint32(0)
        ark_binary_data.read_uint32() # size of the data in bytes
        ark_binary_data.validate_byte(0)
        nr_of_values = ark_binary_data.read_uint32()

        strings = [ark_binary_data.read_string() for _ in range(nr_of_values)]

        return strings

    def _read_custom_data_floats(self, ark_binary_data: "ArkBinaryParser"):
        ark_binary_data.validate_name("CustomDataFloats")
        ark_binary_data.validate_name("ArrayProperty")
        ark_binary_data.validate_uint32(1)
        ark_binary_data.validate_name("FloatProperty")
        ark_binary_data.validate_uint32(0)
        ark_binary_data.read_uint32() # size of the data in bytes
        ark_binary_data.validate_byte(0)
        nr_of_values = ark_binary_data.read_uint32()

        floats = [ark_binary_data.read_float() for _ in range(nr_of_values)]

        return floats   
    
    def __read_custom_data_classes(self, ark_binary_data: "ArkBinaryParser"):
        ark_binary_data.validate_name("CustomDataClasses")
        ark_binary_data.validate_name("ArrayProperty")
        ark_binary_data.validate_uint32(1)
        ark_binary_data.validate_name("ObjectProperty")
        ark_binary_data.validate_uint32(0)
        ark_binary_data.read_uint32() # size of the data in bytes
        ark_binary_data.validate_byte(0)
        
        nr_of_values = ark_binary_data.read_uint32()
        objects = []
        for _ in range(nr_of_values):
            obj = ObjectReference(ark_binary_data)
            objects.append(obj)

        return objects
    
    def __read_custom_data_objects(self, ark_binary_data: "ArkBinaryParser"):
        ark_binary_data.validate_name("CustomDataObjects")
        ark_binary_data.validate_name("ArrayProperty")
        ark_binary_data.validate_uint32(1)
        ark_binary_data.validate_name("ObjectProperty")
        ark_binary_data.validate_uint32(0)
        ark_binary_data.read_uint32() # size of the data in bytes
        ark_binary_data.validate_byte(0)
        
        nr_of_values = ark_binary_data.read_uint32()
        objects = []
        for _ in range(nr_of_values):
            obj = ObjectReference(ark_binary_data)
            objects.append(obj)

        return objects
    
    def __read_custom_data_names(self, ark_binary_data: "ArkBinaryParser"):
        ark_binary_data.validate_name("CustomDataNames")
        ark_binary_data.validate_name("ArrayProperty")
        ark_binary_data.validate_uint32(1)
        ark_binary_data.validate_name("NameProperty")
        ark_binary_data.validate_uint32(0)
        ark_binary_data.read_uint32() # size of the data in bytes
        ark_binary_data.validate_byte(0)
        nr_of_values = ark_binary_data.read_uint32()

        names = [ark_binary_data.read_name() for _ in range(nr_of_values)]

        return names
    
    def __read_painting_id_map(self, ark_binary_data: "ArkBinaryParser"):
        ark_binary_data.validate_name("UniquePaintingIdMap")
        ark_binary_data.validate_name("ArrayProperty")
        ark_binary_data.validate_uint32(1)
        ark_binary_data.validate_name("StructProperty")
        ark_binary_data.validate_uint32(1)
        ark_binary_data.validate_name("PaintingKeyValue")
        ark_binary_data.validate_uint32(1)
        ark_binary_data.validate_name("/Script/ShooterGame")
        ark_binary_data.validate_uint32(0)
        ark_binary_data.read_uint32() # size of the data in bytes
        ark_binary_data.validate_byte(0)
        nr_of_pairs = ark_binary_data.read_uint32()

        pairs = []
        for _ in range(nr_of_pairs):
            pairs.append(ArkKeyValuePair(ark_binary_data))

        if nr_of_pairs > 0:
            ark_binary_data.validate_name("None")

        return pairs
        
    def __read_painting_revision_map(self, ark_binary_data: "ArkBinaryParser"):
        ark_binary_data.validate_name("PaintingRevisionMap")
        ark_binary_data.validate_name("ArrayProperty")
        ark_binary_data.validate_uint32(1)
        ark_binary_data.validate_name("StructProperty")
        ark_binary_data.validate_uint32(1)
        ark_binary_data.validate_name("PaintingKeyValue")
        ark_binary_data.validate_uint32(1)
        ark_binary_data.validate_name("/Script/ShooterGame")
        ark_binary_data.validate_uint32(0)
        ark_binary_data.read_uint32()
        ark_binary_data.validate_byte(0)
        nr_of_pairs = ark_binary_data.read_uint32()

        pairs = []
        for _ in range(nr_of_pairs):
            pairs.append(ArkKeyValuePair(ark_binary_data))

        if nr_of_pairs > 0:
            ark_binary_data.validate_name("None")

        return pairs
        
    def __read_custom_data_name(self, ark_binary_data: "ArkBinaryParser"):
        ark_binary_data.validate_name("CustomDataName")
        ark_binary_data.validate_name("NameProperty")
        ark_binary_data.validate_uint32(0)
        ark_binary_data.read_uint32()  # size of the data in bytes
        ark_binary_data.validate_byte(0)

        name = ark_binary_data.read_name()

        return name
    
    def __read_custom_data_soft_classes(self, ark_binary_data: "ArkBinaryParser"):
        ark_binary_data.validate_name("CustomDataSoftClasses")
        ark_binary_data.validate_name("ArrayProperty")
        ark_binary_data.validate_uint32(1)
        ark_binary_data.validate_name("SoftObjectProperty")
        ark_binary_data.validate_uint32(0)
        data_size = ark_binary_data.read_uint32()
        ark_binary_data.validate_byte(0) 

        if data_size == 4:
            ark_binary_data.validate_uint32(0)
            return []

        nr_of_items = ark_binary_data.read_uint32()
        soft_classes = []

        # Each soft-class entry is an FSoftObjectPath.
        # - With name table (game saves): single FName (name_id + always_zero) + SubPathString.
        # - Without name table (archives, UE 5.5): FTopLevelAssetPath — PackageName string
        #   + AssetName string — followed by SubPathString.
        has_name_table = ark_binary_data.save_context.has_name_table()
        for _ in range(nr_of_items):
            pkg_name = ark_binary_data.read_name()    # PackageName (or full path when name table)
            if not has_name_table:
                ark_binary_data.read_name()           # AssetName (archives only)
            ark_binary_data.read_string()             # SubPathString (usually empty)
            soft_classes.append(pkg_name)

        return soft_classes

    def __read_struct_start(self, ark_binary_data: "ArkBinaryParser", name: str, content_type: str):
        ark_binary_data.validate_name(name)
        ark_binary_data.validate_name("StructProperty")
        ark_binary_data.validate_uint32(1)
        ark_binary_data.validate_name(content_type)
        ark_binary_data.validate_uint32(1)
        ark_binary_data.validate_name("/Script/ShooterGame")
        ark_binary_data.validate_uint32(0)

        data_size = ark_binary_data.read_uint32()
        ark_binary_data.validate_byte(0)

        return data_size
    