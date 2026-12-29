"""Mod 0.33: how far a dino is with breeding or taming, and the dino in a cryopod (AP-212, AP-213)."""
import base64

import pytest

from arkparse.bridge import BridgeClient, DinoSpec, Owner, Transform, Unsupported, pods
from arkparse.bridge._fakepod import archive, pod_json, real_id
from arkparse.bridge.testing import FakeMod

RAPTOR = "/Game/PrimalEarth/Dinos/Raptor/Raptor_Character_BP.Raptor_Character_BP_C"
TRIBE = 1_300_000_000


def world(version="0.33"):
    mod = FakeMod(players=[1], version=version)
    return mod, BridgeClient(mod, timeout=2, poll=0.001)


def tame(c, **kw):
    return c.spawn_dino(DinoSpec(RAPTOR, Transform.at(0, 0, 0), owner=Owner(TRIBE), **kw)).id


def test_a_tame_with_nothing_going_on():
    _, c = world()
    got = c.breeding(tame(c))
    b = got["breeding"]
    assert got["tamed"] and got["taming"] is None and "stats" not in got and "items" not in got
    assert b["can_mate"] and b["next_mating_time"] is None and b["mating_ready_in"] == 0 and b["pregnancy"] is None
    assert not b["wants_cuddle"] and (b["next_cuddle_time"], b["cuddle_in"], b["cuddle_type"], b["cuddle_food"]) == (None,) * 4


def test_who_can_mate():
    mod, c = world()
    did = tame(c)
    can = lambda: c.breeding(did)["breeding"]["can_mate"]
    mod.breed[did] = {"next_mating_time": mod.now + 50}
    assert not can() and c.breeding(did)["breeding"]["mating_ready_in"] == 50
    mod.now += 60
    assert can() and c.breeding(did)["breeding"]["mating_ready_in"] == 0
    for key, value in (("neutered", True), ("age", 0.4), ("team", 2_000_000_000), ("health_pct", 0.0)):
        was = mod.world[did].get(key)
        mod.world[did][key] = value
        assert not can(), key
        if was is None:
            del mod.world[did][key]
        else:
            mod.world[did][key] = was
    assert can()


def test_a_pregnancy():
    mod, c = world()
    did = tame(c)
    mod.breed[did] = {"pregnancy": {
        "progress": 0.25, "updated_at": 90.0, "time_left": "3600.5", "base": [10, 0, 0, 0, 0, 0, 0, 0, 5, 0, 0, 0], "mutated": [2] + [0] * 11,
        "colors": [1, 2, 3, 4, 5, 6], "traits": ["Robust[1]"], "mutations_maternal": 1, "mutations_paternal": 0, "gender_override": 0}}
    b = c.breeding(did)["breeding"]
    p = b["pregnancy"]
    assert not b["can_mate"]
    assert p["percentage"] == 25 and p["updated_at"] == 90 and p["time_left"] == 3600.5 and p["level"] == 18
    assert p["base_stat_points"] == {"HEALTH": 10, "MELEE_DAMAGE": 5} and p["mutated_stat_points"] == {"HEALTH": 2}
    assert p["color_set_indices"] == [1, 2, 3, 4, 5, 6] and p["mutations_maternal"] == 1 and p["gender_override"] is None
    mod.breed[did]["pregnancy"]["time_left"] = "1h 2m"          # what the game writes there isn't seen yet
    assert c.breeding(did)["breeding"]["pregnancy"]["time_left"] == "1h 2m"


def test_the_next_cuddle_of_a_baby():
    mod, c = world()
    did = tame(c)
    mod.world[did]["age"] = 0.3
    mod.breed[did] = {"next_cuddle_time": mod.now + 30, "cuddle_type": 1, "cuddle_food": "/Game/Kibble.Kibble_C"}
    b = c.breeding(did)["breeding"]
    assert b["cuddle_in"] == 30 and not b["wants_cuddle"] and (b["cuddle_type"], b["cuddle_food"]) == ("FOOD", "/Game/Kibble.Kibble_C")
    mod.now += 31
    mod.breed[did]["cuddle_type"] = 2
    b = c.breeding(did)["breeding"]
    assert b["cuddle_in"] == 0 and b["wants_cuddle"] and (b["cuddle_type"], b["cuddle_food"]) == ("WALK", None)
    mod.breed[did]["next_cuddle_time"] = 0.0                    # wants no more
    b = c.breeding(did)["breeding"]
    assert b["cuddle_in"] is None and b["wants_cuddle"] is False and b["cuddle_type"] is None


def test_taming_of_a_wild_one():
    mod, c = world()
    did = c.spawn_dino(DinoSpec(RAPTOR, Transform.at(0, 0, 0), level=5)).id
    mod.breed[did] = {"taming": {"affinity": 300.0, "required": 1200.0}}
    got = c.breeding(did)
    assert got["taming"] == {"affinity": 300.0, "required": 1200.0, "percentage": 25.0} and not got["breeding"]["can_mate"]
    mod.breed[did] = {"taming": {"affinity": 0.0, "required": 0.0}}
    assert c.breeding(did)["taming"]["percentage"] == 0


def podded(c, did):
    c.cryo(did, player=1)
    return next(i["id"] for i in c.inventory(player=1) if "Cryopod" in i["class"])


def test_the_dino_in_a_pod_is_the_one_that_went_in():
    mod, c = world()
    did = tame(c, name="Zoë", is_female=True, base_points={"HEALTH": 40, "MELEE_DAMAGE": 31}, tamed_points={"WEIGHT": 7}, mutated_points={"HEALTH": 4},
               colors=[7, 0, 3, 200, 0, 14], imprint_pct=80, imprinter_name="Bob", gene_traits=["Robust[1]"])
    mod.world[did].update(neutered=True, mutf=3, mutm=1)
    mod.breed[did] = {"next_mating_time": mod.now + 500}
    was = c.dino(did)
    got = c.pod(podded(c, did), where="player")
    d = got["dino"]
    assert got["owner"] == "p1" and got["saddle"] is False
    assert (d["id"], d["bp"], d["name"], d["female"], d["neutered"]) == (real_id(did), RAPTOR, "Zoë", True, True)
    assert d["base_points"] == was["base_points"] and d["tamed_points"] == {"WEIGHT": 7} and d["mutated_points"] == {"HEALTH": 4}
    assert (d["level"], d["total_level"]) == (72, 83) and d["colors"] == [7, 0, 3, 200, 0, 14] and d["traits"] == ["Robust[1]"]
    assert d["imprint"] == pytest.approx(80) and d["mutations"] == {"female": 3, "male": 1} and d["baby_age"] == 1
    assert 480 < d["mating_ready_in"] <= 500


def test_an_empty_pod_and_no_pod():
    mod, c = world()
    item = podded(c, tame(c))
    held = next(i for i in mod.players[1]["items"] if i["id"] == item)
    del held["dino"]
    assert c.pod(item) == {"id": item, "class": held["class"], "owner": "p1", "dino": None, "saddle": False}


def test_a_pod_that_cannot_be_read(monkeypatch):
    mod, c = world()
    item = podded(c, tame(c))
    monkeypatch.setattr("arkparse.bridge._fakepod.archive", lambda dino: b"no archive")
    with pytest.raises(ValueError, match=item):
        c.pod(item)


def test_every_length_comes_through_whole():
    lengths = set()
    for n in range(1, 13):
        dino = {"id": "5_6", "bp": RAPTOR, "name": "abcdefghijkl"[:n]}
        pod, raw = pod_json(dino), archive(dino)
        assert pod["b64"].endswith("=") is False and len(pod["b64"]) % 4 == 0
        assert len(pods.archive_of(pod)) == pod["n"] and pods.dino_of(pods.archive_of(pod))["name"] == dino["name"]
        lengths.add(pod["n"] % 3)
    assert lengths == {0, 1, 2}
    with pytest.raises(ValueError):
        pods.archive_of({"n": 9, "b64": base64.b64encode(b"123456").decode()})
    assert pods.has_saddle(pod_json(dino, saddle=True))


def test_an_older_mod_refuses_and_says_which_version():
    mod, c = world("0.32")
    did = tame(c)
    for ask in (lambda: c.breeding(did), lambda: c.pod("1_2")):
        with pytest.raises(Unsupported, match="0.33"):
            ask()
    assert not c.has("breeding") and not c.has("pods")
    assert "breeding" not in c.call("get", {"kind": "dino", "id": did, "fields": "breeding"})        # it ignores the word


def test_a_plain_get_is_what_it_was():
    (_, new), (_, old) = world("0.33"), world("0.32")
    a, b = new.get(tame(new), kind="dino"), old.get(tame(old), kind="dino")
    assert a.keys() == b.keys() and "stats" in a and "breeding" not in a
    item = podded(new, a["id"])
    assert "pod" not in new.get(item, kind="item")
