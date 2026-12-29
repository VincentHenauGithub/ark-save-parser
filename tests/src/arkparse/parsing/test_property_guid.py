"""Blueprint variables in saves written by the DevKit carry a 16-byte property guid (flag 2) before the value."""
import struct
from uuid import uuid4

import pytest

from arkparse.parsing.ark_binary_parser import ArkBinaryParser
from arkparse.parsing.ark_property import ArkProperty
from arkparse.parsing.ark_property_container import ArkPropertyContainer
from arkparse.saves.save_context import SaveContext

NAMES = ["None", "EvTime", "EvSeq", "Total", "Word", "IntProperty", "FloatProperty", "StrProperty", "ArrayProperty"]


def _name(n):
    return struct.pack("<Ii", NAMES.index(n) + 1, 0)


@pytest.mark.parametrize("flag,guid", [(0, b""), (2, uuid4().bytes)])
def test_values_behind_a_property_guid(flag, guid):
    before = bytes([flag]) + guid
    values = struct.pack("<I3i", 3, 7, 8, 9)
    data = (_name("EvTime") + _name("ArrayProperty") + struct.pack("<i", 1) + _name("IntProperty") + struct.pack("<iI", 0, len(values)) + before + values
            + _name("EvSeq") + _name("IntProperty") + struct.pack("<ii", 4, 0) + before + struct.pack("<i", 77)
            + _name("Total") + _name("FloatProperty") + struct.pack("<ii", 4, 0) + before + struct.pack("<f", 1.5)
            + _name("Word") + _name("StrProperty") + struct.pack("<ii", 8, 0) + before + struct.pack("<i", 4) + b"abc\0"
            + _name("None"))
    context = SaveContext()
    context.set_names({i + 1: n for i, n in enumerate(NAMES)})
    context.save_version = 14
    container = ArkPropertyContainer()
    container.read_properties(ArkBinaryParser(data, context), ArkProperty, len(data))
    assert [(p.name, p.value) for p in container.properties] == [("EvTime", [7, 8, 9]), ("EvSeq", 77), ("Total", 1.5), ("Word", "abc")]
