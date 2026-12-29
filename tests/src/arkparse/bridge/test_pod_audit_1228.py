"""What the review of bridge 0.33 found on this side: damaged, foreign and very large cryopods, and answers with odd text (AP-212, AP-213)."""
import struct

import pytest

from arkparse.bridge import BridgeClient, DinoSpec, Owner, Transform, pods, wire
from arkparse.bridge._fakepod import archive
from arkparse.bridge.testing import FakeMod
from arkparse.logging import ArkSaveLogger
from arkparse.object_model.cryopods.cryopod import EmbeddedCryopodData
from arkparse.parsing import ArkBinaryParser

RAPTOR = "/Game/PrimalEarth/Dinos/Raptor/Raptor_Character_BP.Raptor_Character_BP_C"
PARSER = ArkSaveLogger.LogTypes.PARSER


def world():
    mod = FakeMod(players=[1], version="0.33")
    c = BridgeClient(mod, timeout=2, poll=0.001)
    return mod, c, c.spawn_dino(DinoSpec(RAPTOR, Transform.at(0, 0, 0), owner=Owner(1_300_000_000))).id


def damaged(change):
    """A dino's archive with `change` made inside it, packed right again: what the checksum doesn't find."""
    raw = archive({"id": "1_2", "bp": RAPTOR, "base_points": {"HEALTH": 12}})
    inside = bytearray(ArkBinaryParser.from_deflated_data(raw).byte_buffer)
    change(inside)
    return ArkBinaryParser.to_deflated_data(bytes(inside), struct.unpack_from("<I", raw, 8)[0])


@pytest.fixture(params=[False, True])
def logs(request):
    was = ArkSaveLogger._log_level_states is not None and ArkSaveLogger._log_level_states.get("parser", False)
    ArkSaveLogger.set_log_level(PARSER, request.param)
    yield request.param
    ArkSaveLogger.set_log_level(PARSER, was)


def test_a_damaged_dino_leaves_the_logging_as_it_was(logs):
    with pytest.raises(Exception):
        pods.dino_of(damaged(lambda b: b.__setitem__(slice(8, 12), b"\xff\xff\xff\x7f")))      # far too many objects
    assert ArkSaveLogger._log_level_states["parser"] is logs


def test_a_damaged_saddle_leaves_the_logging_as_it_was(logs, monkeypatch):
    monkeypatch.setattr(ArkBinaryParser, "store", lambda self, *a, **k: None)
    monkeypatch.setattr(ArkBinaryParser, "structured_print", lambda self, *a, **k: None)
    row = lambda data: type("Row", (), {"data": data})()
    data = type("Data", (), {"byte_arrays": [row(b""), row(struct.pack("<II", 1031, 7) + b"\xff" * 40)]})()
    with pytest.raises(Exception):
        EmbeddedCryopodData(data).get_saddle_obj()
    assert ArkSaveLogger._log_level_states["parser"] is logs


@pytest.mark.parametrize("raw", [b"", b"no archive", b"\x07\x04\x00\x00" + bytes(8), archive({"id": "1_2", "bp": RAPTOR})[:200]])
def test_what_is_no_dino_is_a_value_error_with_the_items_id(raw, monkeypatch):
    _, c, did = world()
    c.cryo(did, player=1)
    item = c.inventory(player=1)[-1]["id"]
    monkeypatch.setattr("arkparse.bridge._fakepod.archive", lambda dino: raw)
    with pytest.raises(ValueError, match=f"cryopod {item}: .*(cryopod|data|dino)"):
        c.pod(item)


def test_a_dino_without_an_id_is_not_told_as_one():
    name = b"DinoID1\0"
    with pytest.raises(ValueError, match="no id"):
        pods.dino_of(damaged(lambda b: b.__setitem__(slice(b.index(name), b.index(name) + 8), b"DinoXX1\0")))


def test_a_pod_the_mod_finds_too_large_says_so():
    with pytest.raises(ValueError, match="500000 bytes"):
        pods.archive_of({"sizes": [500000], "n": 500000})


def test_a_pregnancy_without_points_has_no_level():
    mod, c, did = world()
    mod.breed[did] = {"pregnancy": {"progress": 0.25, "updated_at": 0.0, "time_left": "nan", "base": [], "mutated": [], "colors": [], "traits": [],
                                    "mutations_maternal": 0, "mutations_paternal": 0, "gender_override": 0}}
    p = c.breeding(did)["breeding"]["pregnancy"]
    assert p["level"] is None and p["base_stat_points"] == {} and p["time_left"] is None and p["percentage"] == 25


def test_a_name_with_a_control_character_does_not_lose_the_answer():
    got = wire.parse_line('[AB] x.1 ok {"name":"Re\x0bx"}')
    assert got.data == {"name": "Re\x0bx"}


def test_the_fake_tells_a_live_dinos_mutations_as_the_mod_does():
    _, c, _ = world()
    did = c.spawn_dino(DinoSpec(RAPTOR, Transform.at(0, 0, 0), owner=Owner(1_300_000_000), mutations_female=2, mutations_male=1)).id
    assert c.get(did, kind="dino")["mutations"] == {"female": 2, "male": 1}
