"""Plain properties read in one go must come out exactly as they do one value at a time."""
import math
import struct
from pathlib import Path
from uuid import uuid4

import pytest

from arkparse import AsaSave
from arkparse.logging import ArkSaveLogger
from arkparse.object_model.cryopods.embedded_writer import recorded_name_positions
from arkparse.parsing import _plain_properties
from arkparse.parsing._base_value_parser import is_numbered
from arkparse.parsing.ark_binary_parser import ArkBinaryParser
from arkparse.parsing.ark_property import ArkProperty
from arkparse.parsing.ark_property_container import ArkPropertyContainer
from arkparse.saves.save_context import SaveContext

NAMES = ["None", "Health", "Level", "bIsFemale", "TamedName", "Owner", "Kind", "Colour", "Zone", "Big", "Precise",
         "Small", "Word", "Count", "Nothing", "List", "/Game/Dinos/Rex.Rex_C", "NPCZoneVolume1",
         *_plain_properties._TYPES, "ArrayProperty"]
IDS = {name: i + 1 for i, name in enumerate(NAMES)}


def name(n: str, number: int = 0) -> bytes:
    return struct.pack("<Ii", IDS[n], number)


def prop(key: str, kind: str, body: bytes, size: int = 4, index: int = 0, number: int = 0) -> bytes:
    return name(key, number) + name(kind) + struct.pack("<ii", size, index) + body


def text(value: str) -> bytes:
    raw = value.encode() + b"\0"
    return struct.pack("<i", len(raw)) + raw


END = name("None")
UUID = uuid4()
PLAIN = [
    prop("Health", "FloatProperty", b"\0" + struct.pack("<f", 812.5)),
    prop("Health", "FloatProperty", b"\1" + struct.pack("<if", 3, 1.25)),            # Health[3]
    prop("Level", "IntProperty", b"\0" + struct.pack("<i", -7)),
    prop("bIsFemale", "BoolProperty", b"\x10", size=0),
    prop("bIsFemale", "BoolProperty", b"\0", size=0),
    prop("Colour", "ByteProperty", b"\0" + b"\x2a", size=0),
    prop("Colour", "ByteProperty", b"\1" + struct.pack("<i", 5) + b"\x07", size=0),  # Colour[5]
    prop("Small", "Int8Property", b"\0\xff", size=1),
    prop("Word", "Int16Property", b"\0" + struct.pack("<h", -300), size=2),
    prop("Word", "UInt16Property", b"\0" + struct.pack("<H", 65000), size=2),
    prop("Count", "UInt32Property", b"\0" + struct.pack("<I", 4_000_000_000)),
    prop("Big", "Int64Property", b"\0" + struct.pack("<q", -5_000_000_000), size=8),
    prop("Big", "UInt64Property", b"\0" + struct.pack("<Q", 2**63 + 9), size=8),
    prop("Precise", "DoubleProperty", b"\0" + struct.pack("<d", math.pi), size=8),
    prop("TamedName", "StrProperty", b"\0" + text("Old Faithful"), size=17),
    prop("Owner", "ObjectProperty", b"\0" + struct.pack("<h", 0) + UUID.bytes, size=18),
    prop("Kind", "ObjectProperty", b"\0" + struct.pack("<h", 1) + name("/Game/Dinos/Rex.Rex_C"), size=10),
    prop("Kind", "NameProperty", b"\0" + name("/Game/Dinos/Rex.Rex_C"), size=8),
    prop("Zone", "NameProperty", b"\0" + name("NPCZoneVolume1", 0x1F), size=8),      # the number belongs to the name
]


def reader(data: bytes) -> ArkBinaryParser:
    context = SaveContext()
    context.set_names({i: n for n, i in IDS.items()})
    context.save_version = 14
    return ArkBinaryParser(data, context)


def described(properties):
    """Everything a property holds, so that a difference shows which part differs."""
    def plain(value):
        if isinstance(value, ArkPropertyContainer):
            return described(value.properties)
        if isinstance(value, (list, tuple)):
            return [plain(v) for v in value]
        if isinstance(value, float):
            return repr(value)
        if type(value).__module__.startswith("arkparse") and hasattr(value, "__dict__"):
            return type(value).__name__, {k: plain(v) for k, v in vars(value).items()}
        return value
    return [{k: plain(v) for k, v in vars(p).items()} for p in properties]


@pytest.fixture
def both_ways(monkeypatch):
    """Runs something with and without the quick reader: (with, without)."""
    def run(action):
        quick = action()
        with monkeypatch.context() as patch:
            patch.setattr(_plain_properties, "applies_to", lambda reader: False)
            return quick, action()
    return run


def read(data: bytes, selected=None):
    parser = reader(data)
    container = ArkPropertyContainer()
    container.read_properties(parser, ArkProperty, len(data), selected)
    return described(container.properties), parser.position


@pytest.mark.parametrize("which", range(len(PLAIN)))
def test_every_plain_type_reads_the_same(which, both_ways):
    quick, slow = both_ways(lambda: read(PLAIN[which] + END))
    assert quick == slow
    assert len(quick[0]) == 1


def test_values_and_places():
    data = b"".join(PLAIN) + END
    container = ArkPropertyContainer()
    container.read_properties(reader(data), ArkProperty, len(data))
    values = [(p.name, p.position, p.value) for p in container.properties]
    assert values[:8] == [("Health", 0, 812.5), ("Health", 3, 1.25), ("Level", 0, -7), ("bIsFemale", 0, True),
                          ("bIsFemale", 0, False), ("Colour", 0, 42), ("Colour", 5, 7), ("Small", 0, 255)]
    assert values[14][2] == "Old Faithful" and values[15][2].value == str(UUID)
    assert values[16][2].value == "/Game/Dinos/Rex.Rex_C" and values[18][2].endswith("0x1f")
    assert b"".join(p.bytes for p in container.properties) + END == data
    assert all(data[p.name_position:].startswith(p.bytes) for p in container.properties)


def test_a_whole_list_reads_the_same(both_ways):
    quick, slow = both_ways(lambda: read(b"".join(PLAIN) + END))
    assert quick == slow and len(quick[0]) == len(PLAIN)


def test_what_is_not_plain_is_left_to_the_other_reader(both_ways):
    array = (name("List") + name("ArrayProperty") + struct.pack("<I", 1) + name("IntProperty") + struct.pack("<I", 0)
             + struct.pack("<i", 12) + b"\0" + struct.pack("<iii", 2, 5, 6))
    empty = prop("Nothing", "StrProperty", b"\0" + struct.pack("<i", 0))
    data = PLAIN[0] + array + PLAIN[2] + empty + PLAIN[3] + END
    quick, slow = both_ways(lambda: read(data))
    assert quick == slow
    assert [p["name"] for p in quick[0]] == ["Health", "List", "Level", "Nothing", "bIsFemale"]


def test_only_the_names_that_were_asked_for(both_ways):
    quick, slow = both_ways(lambda: read(b"".join(PLAIN) + END, {"Level", "Owner"}))
    assert quick == slow and [p["name"] for p in quick[0]] == ["Level", "Owner"]


@pytest.mark.parametrize("cut", [3, 12, 25, 27, 60])
def test_cut_off_data_fails_the_same_way(cut, both_ways):
    data = b"".join(PLAIN)

    def failure():
        try:
            return read(data[:-cut])
        except Exception as error:  # noqa: BLE001 - whatever it is, it has to be the same
            return type(error).__name__, str(error)
    quick, slow = both_ways(failure)
    assert quick == slow


def test_a_name_added_later_is_found():
    parser = reader(PLAIN[0])
    _plain_properties.read_plain(parser, [], len(PLAIN[0]), ArkProperty)
    parser.save_context.add_new_name("Stamina", 999)
    data = struct.pack("<Ii", 999, 0) + PLAIN[0][8:]
    later = ArkBinaryParser(data, parser.save_context)
    found = []
    _plain_properties.read_plain(later, found, len(data), ArkProperty)
    assert [p.name for p in found] == ["Stamina"]


def test_whoever_records_names_sees_them_all(both_ways):
    """The cryopod writer collects where names are by following the reader."""
    data = b"".join(PLAIN) + END

    def positions():
        parser = reader(data)
        with recorded_name_positions(parser) as found:
            ArkPropertyContainer().read_properties(parser, ArkProperty, len(data))
        return found
    quick, slow = both_ways(positions)
    assert quick == slow and len(quick) > 2 * len(PLAIN)


def test_numbered_names_are_the_spawn_zones():
    assert is_numbered("NPCZoneVolume_2") and is_numbered("Cave_NPCCountVolume")
    assert not is_numbered("Volume") and not is_numbered("TamedName")


def test_a_real_save_reads_the_same(both_ways):
    path = Path(__file__).parents[3] / "test_data" / "set_5" / "Aberration_WP" / "Aberration_WP.ark"
    if not path.exists():
        pytest.skip("the small Aberration save isn't here")
    save = AsaSave(path)
    ArkSaveLogger.allow_invalid_objects(True)
    try:
        def objects():
            save.reset_caching()
            return {uuid: (obj.blueprint, described(obj.properties)) for uuid, obj in save.get_game_objects().items()}
        quick, slow = both_ways(objects)
        assert len(quick) > 1000 and quick.keys() == slow.keys()
        assert [u for u in quick if quick[u] != slow[u]] == []
    finally:
        ArkSaveLogger.allow_invalid_objects(False)
        save.close()
