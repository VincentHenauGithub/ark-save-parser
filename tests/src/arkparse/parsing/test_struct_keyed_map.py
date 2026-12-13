"""Maps with struct keys, e.g. TMap<FVector, UObject*> (Bunker_Base.modules).

Built from synthetic bytes in the save's property tag layout, so the tests
don't depend on a particular save.
"""
import struct
from uuid import UUID, uuid4

from arkparse.parsing.ark_binary_parser import ArkBinaryParser
from arkparse.parsing.ark_property import ArkProperty
from arkparse.parsing.ark_property_container import ArkPropertyContainer
from arkparse.parsing.struct.ark_vector import ArkVector
from arkparse.saves.save_context import SaveContext

NAMES = ["modules", "MapProperty", "StructProperty", "Vector", "/Script/CoreUObject",
         "ObjectProperty", "None", "After", "IntProperty", "ArrayProperty"]
IDS = {name: i + 1 for i, name in enumerate(NAMES)}


def name(n: str) -> bytes:
    return struct.pack("<II", IDS[n], 0)


def u32(v: int) -> bytes:
    return struct.pack("<I", v)


def i32(v: int) -> bytes:
    return struct.pack("<i", v)


def vector_object_map(entries, value_type: str = "ObjectProperty") -> bytes:
    data = i32(0) + i32(len(entries))
    for vector, target in entries:
        data += struct.pack("<ddd", *vector) + struct.pack("<h", 0) + target.bytes
    return (name("modules") + name("MapProperty") + u32(2)
            + name("StructProperty") + u32(1) + name("Vector") + u32(1) + name("/Script/CoreUObject") + u32(0)
            + name(value_type) + u32(0)
            + i32(len(data)) + bytes([0x08]) + data)


def int_property(prop: str, value: int) -> bytes:
    return name(prop) + name("IntProperty") + u32(0) + u32(4) + bytes([0]) + i32(value)


def parse(blob: bytes) -> ArkPropertyContainer:
    ctx = SaveContext()
    ctx.set_names({i: n for n, i in IDS.items()})
    container = ArkPropertyContainer()
    bb = ArkBinaryParser(blob, ctx)
    container.read_properties(bb, ArkProperty, len(blob))
    return container


def test_struct_keyed_map_is_read():
    entries = [((0.0, 0.0, -4.0), uuid4()), ((1.5, -2.25, 300.0), uuid4())]
    container = parse(vector_object_map(entries) + int_property("After", 81) + name("None") + u32(0))

    modules = container.find_property("modules")
    assert modules is not None and modules.type == "Map"
    read = modules.value.properties
    assert len(read) == 2
    for prop, (vector, target) in zip(read, entries):
        assert isinstance(prop.name, ArkVector)
        assert (prop.name.x, prop.name.y, prop.name.z) == vector
        assert UUID(prop.value.value) == target
    # The properties after the map are still read.
    assert container.get_property_value("After") == 81


def test_unreadable_struct_keyed_map_is_skipped_not_truncating():
    # An array as the value type can't be read as a plain map value.
    blob = vector_object_map([((0.0, 0.0, 0.0), uuid4())], value_type="ArrayProperty")
    container = parse(blob + int_property("After", 7) + name("None") + u32(0))

    assert container.find_property("modules").value.properties == []
    assert container.get_property_value("After") == 7


def test_property_names_skips_non_string_map_keys():
    container = parse(vector_object_map([((0.0, 0.0, 0.0), uuid4())]) + name("None") + u32(0))
    assert container.property_names == {"modules"}
