"""`replace_string` on v14+ objects: the string may grow, shrink or change encoding, and
the old one may hold non-ASCII text; afterwards the object still parses, with only that
property changed."""
from pathlib import Path

import pytest

from arkparse import AsaSave
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.parsing import GameObjectReaderConfiguration

SAVE = Path(__file__).parents[3] / "test_data" / "set_2" / "Ragnarok_WP" / "Ragnarok_WP.ark"


@pytest.fixture(scope="module")
def owned():
    """A save and the UUID of a structure with an OwnerName after other properties."""
    if not SAVE.exists():
        pytest.skip(f"{SAVE} not available")
    save = AsaSave(SAVE, read_only=True)
    objects = save.get_game_objects(GameObjectReaderConfiguration(
        blueprint_name_filter=lambda n: n is not None and "/Structures/" in n))
    uuid = next(u for u, o in objects.items()
                if isinstance(o.get_property_value("OwnerName"), str)
                and [p.name for p in o.properties].index("OwnerName") > 0 and len(o.properties) > 6)
    yield save, uuid
    save.close()


def _replace(save, uuid, data: bytes, value: str) -> bytes:
    parser = save.get_parser_for_game_object(uuid)
    parser.byte_buffer = data
    obj = ArkGameObject(uuid=uuid, binary_reader=parser)
    parser.replace_string(obj.find_property("OwnerName"), value)
    return parser.byte_buffer


def _parse(save, uuid, data: bytes) -> ArkGameObject:
    parser = save.get_parser_for_game_object(uuid)
    parser.byte_buffer = data
    return ArkGameObject(uuid=uuid, binary_reader=parser)


def _others(obj: ArkGameObject):
    return [(p.name, repr(p.value)) for p in obj.properties if p.name != "OwnerName"]


@pytest.mark.parametrize("values", [
    ["A much longer tribe name than the one before"],
    ["X"],
    ["Tribu Héraria"],                      # ASCII -> UTF-16
    ["Tribu Héraria", "Back to ASCII"],     # UTF-16 -> ASCII
    ["Tribu Héraria", "Ünïcödé again"],     # UTF-16 -> UTF-16
])
def test_replace_string(owned, values):
    save, uuid = owned
    original = save.get_parser_for_game_object(uuid).byte_buffer
    before = _others(_parse(save, uuid, original))
    data = original
    for value in values:
        data = _replace(save, uuid, data, value)
        after = _parse(save, uuid, data)
        assert after.get_property_value("OwnerName") == value
        assert _others(after) == before


def test_replace_string_with_non_ascii_bytes_in_old_value(owned):
    """A 1-byte string holding a non-ASCII byte (as some servers write tribe names)
    decodes shorter than it is; the replacement must still take all of it."""
    save, uuid = owned
    original = save.get_parser_for_game_object(uuid).byte_buffer
    before = _others(_parse(save, uuid, original))
    data = _replace(save, uuid, original, "H~raria")
    position = _parse(save, uuid, data).find_property("OwnerName").value_position
    data = data[:position + 4 + 1] + b"\xe9" + data[position + 4 + 2:]  # "H\xe9raria", still 1 byte a char
    data = _replace(save, uuid, data, "Reward Hub")
    after = _parse(save, uuid, data)
    assert after.get_property_value("OwnerName") == "Reward Hub"
    assert _others(after) == before
