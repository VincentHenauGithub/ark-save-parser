"""Places where the fake mod answered otherwise than the mod's source does (build_bridge.py), found in the audit of AP-147."""
import pytest

from arkparse.bridge import BridgeClient, BridgeError, DinoSpec, ItemSpec, Owner, Transform, Unsupported, wire
from arkparse.bridge.testing import FakeMod

BOX = "/Game/PrimalEarth/Structures/StorageBox_Small.StorageBox_Small_C"
RAPTOR = "/Game/PrimalEarth/Dinos/Raptor/Raptor_Character_BP.Raptor_Character_BP_C"
SHIRT = "/Game/PrimalEarth/CoreBlueprints/Items/Armor/Metal/PrimalItemArmor_MetalShirt.PrimalItemArmor_MetalShirt_C"
INGOT = "/Game/PrimalEarth/CoreBlueprints/Resources/PrimalItemResource_MetalIngot.PrimalItemResource_MetalIngot_C"


@pytest.fixture
def mod():
    return FakeMod(players=[1], version="0.29")


def ask(mod, verb, **args):
    mod.read()
    mod.send(wire.request("", f"t.{len(mod.sent)}", verb, args))
    replies = [r for r in map(wire.parse_line, mod.read()) if isinstance(r, wire.Reply)]
    assert len(replies) == 1
    if replies[0].kind == "err":
        raise BridgeError(verb, replies[0].code, replies[0].message)
    return replies[0].data


def test_a_dead_player_gets_nothing(mod):
    """GetPlayerCharacter has no body for them: no inventory (DoFill, StepFill)."""
    mod.kill_player(1)
    held = list(mod.players[1]["items"])
    for verb, args in (("give", {"items": f"{INGOT},5"}), ("fill", {"items": f"{INGOT},5"}), ("inv", {})):
        assert ask(mod, verb, player=1, **args) == {"targets": [{"id": "p1", "error": "no_inventory"}]}
    assert mod.players[1]["items"] == held


def test_a_dead_player_is_not_moved(mod):
    mod.kill_player(1)
    was = mod.players[1]["pos"]
    assert ask(mod, "tp", player=1, to="9:9:9") == {"player": 1, "moved": False}
    assert mod.players[1]["pos"] == was


def test_a_piece_whose_parent_is_gone_is_not_placed(mod):
    """DoSpawnS from 0.29 on; before, it stood there on nothing."""
    with pytest.raises(BridgeError) as e:
        ask(mod, "spawn", kind="structure", bp=BOX, x=0, y=0, z=0, parent="s999")
    assert e.value.code == "not_found" and not mod.world
    old = FakeMod(players=[1], version="0.28")
    st = ask(old, "spawn", kind="structure", bp=BOX, x=0, y=0, z=0, parent="s999")
    assert "on" not in old.world[st["id"]] and old.world[st["id"]]["links"] == []


def test_every_filter_that_is_given_must_hold(mod):
    """Match in the mod: id, tag, team, class and place together, for every verb that searches."""
    def box(**more):
        return ask(mod, "spawn", kind="structure", bp=BOX, z=0, y=0, **more)["id"]
    near, far, other = box(x=0, tag="a", team=60001), box(x=9000, tag="a", team=60001), box(x=0, tag="b", team=60002)
    rex = ask(mod, "spawn", kind="dino", bp=RAPTOR, x=0, y=0, z=0, team=60001, tag="a")["id"]
    where = {"kind": "structure", "x": 0, "y": 0, "r": 100}
    assert ask(mod, "destroy", dryrun=1, tag="a", **where) == {"ids": [near]}
    assert ask(mod, "destroy", dryrun=1, id=far, **where) == {"ids": []}
    assert ask(mod, "watch", on="destroyed", tag="a", **where)["ids"] == [near]
    assert ask(mod, "watch", on="destroyed", **{"class": "StorageBox_Large_C"}, **where)["ids"] == []
    assert [s["id"] for s in ask(mod, "structure", heal=1, of_team=60002, **where)["structures"]] == [other]
    with pytest.raises(BridgeError, match="not_found"):
        ask(mod, "fill", id=near, kind="structure", tag="b")
    with pytest.raises(BridgeError, match="not_found"):              # tag= is a filter here, it doesn't give the dino a tag
        ask(mod, "dino", id=rex, tag="new", heal=1)


def test_gear_that_finds_no_room_is_named_by_its_path(mod):
    mod.slot_limit["p1"] = 0
    assert ask(mod, "give", player=1, items=f"{SHIRT},1,0,0,0,1:5")["targets"][0]["failed"] == SHIRT


def test_a_dino_is_healed_before_it_is_hurt(mod):
    did = ask(mod, "spawn", kind="dino", bp=RAPTOR, x=0, y=0, z=0)["id"]
    ask(mod, "dino", id=did, damage=600)
    assert ask(mod, "dino", id=did, heal=1, damage=100)["health_pct"] == 90


# -- AP-232 -----------------------------------------------------------------------------------
def client_of(mod):
    return BridgeClient(mod, sleep=lambda s: None)


def rex_of(client, team, **more):
    return client.spawn_dino(DinoSpec(RAPTOR, Transform.at(0, 0, 0), level=5, owner=Owner(team), **more)).id


def test_a_tame_with_another_owner_is_told():
    """OwnerSeen: the first look only notes the owner, a later one tells a change; a kill names the owners, newest first."""
    mod = FakeMod(players=[1], version="0.31")
    client = client_of(mod)
    did = rex_of(client, 60000)
    mod.tick()
    client.dino(did, owner=Owner(70000))
    list(client.events())
    mod.tick()
    mod.tick()
    told = [e for e in client.events() if e.name == "tame_owner"]
    assert [(e.sub, e.data["id"], e.data["from"], e.data["to"]) for e in told] == [("*", did, 60000, 70000)]
    client.dino(did, damage=1e6, by_player=1)
    kill = next(e for e in client.events() if e.name == "kill")
    assert [o.split(":")[0] for o in kill.data["victim"]["owners"].split(";")] == ["70000", "60000"]


def test_an_older_mod_says_nothing_of_owners_so_the_client_refuses():
    mod = FakeMod(players=[1], version="0.30")
    client = client_of(mod)
    did = rex_of(client, 60000)
    mod.tick()
    client.dino(did, owner=Owner(70000))
    mod.tick()
    assert not [e for e in client.events() if e.name == "tame_owner"]
    with pytest.raises(Unsupported):
        client.track(["tame_owner"])
    with pytest.raises(Unsupported):
        client.track_config(log=["death", "tame_owner"])
    with pytest.raises(Unsupported):
        client.dino(did, exact_traits=True)
    new = client_of(FakeMod(players=[1], version="0.31"))
    assert new.track(["tame_owner"])["on"] == "tame_owner" and "tame_owner" in new.track_config()["log"]


def test_exact_traits_of_a_dino_that_is_there():
    client = client_of(FakeMod(version="0.31"))
    did = rex_of(client, 60000, gene_traits=["Aggressive[1]", "Swift[0]"])
    assert client.dino(did, exact_traits=True, add_traits=["Robust[0]"])["traits"] == ["Robust[0]"]
    assert not client.dino(did, exact_traits=True).get("traits")


def test_near_puts_what_the_dead_carried_in_a_bag():
    """DoNear, 0.30: a body goes and counts, a tame killed by the same call leaves its goods at once; the bag stays half an hour."""
    for version, bags in (("0.30", 2), ("0.29", 0)):
        mod = FakeMod(players=[1], version=version)
        client = client_of(mod)
        body, tame = rex_of(client, 60000), rex_of(client, 60000)
        for did in (body, tame):
            client.fill(did, [ItemSpec(INGOT, 10)])
        client.dino(body, damage=1e6)
        seen = client.near(0, 0, 0, 1000, kill=500, bodies=500)
        assert [d["id"] for d in seen["dinos"]] == [tame] and seen.get("bodies") == (1 if bags else None)
        assert (body in mod.world) == (not bags)
        found = client.query(0, 0, 1000, kind="structure")
        assert [b.cls for b in found] == ["DeathItemCache_C"] * bags
        assert all(client.inventory(b.id, kind="structure")[0]["qty"] == 10 for b in found)
        mod.tick(1800)
        assert not client.query(0, 0, 1000, kind="structure")


def test_order_keeps_to_the_largest_radius():
    client = client_of(FakeMod(players=[1], version="0.31"))
    rex_of(client, 60000)
    client.config(max_destroy_r=1000)
    assert client.order(area=(0, 0, 900), stay=True)
    with pytest.raises(BridgeError) as error:
        client.order(area=(0, 0, 1100), stay=True)
    assert error.value.code == "limit"


def test_perf_tells_the_queue_and_what_a_restart_cut_off():
    mod = FakeMod(version="0.31")
    assert client_of(mod).perf()["queue"] == 0
    mod.slow["destroy"] = 5
    mod.send(wire.request("", "t.9", "destroy", {"tag": "x"}))
    perf = client_of(mod).perf()
    assert perf["queue"] == 1 and perf["unfinished"] == []
    again = FakeMod(version="0.31", saved=mod.world_save())
    client = client_of(again)
    cut = {"id": "t.9", "verb": "destroy", "done": 0, "of": 1}
    assert [e.data for e in client.events() if e.name == "unfinished"] == [cut]
    assert client.perf()["unfinished"] == [cut] and client.perf()["queue"] == 0
    assert "jobs" not in again.world_save()                    # told once
    assert "queue" not in client_of(FakeMod(version="0.27")).perf()


def test_cheat_is_refused_until_it_is_allowed():
    mod = FakeMod(players=[1])
    client = client_of(mod)
    assert client.hello().deny == ["cheat"] and not client.supports("cheat")
    client.config(deny=[])
    client.cheat(1, "fly")
    assert client_of(FakeMod(store=mod.save())).hello().deny == []        # saved with the settings
    assert client_of(FakeMod(version="0.22")).hello().deny == []


def test_one_trait_more_than_once(mod):
    """Play mode, bridge 0.36: a trait counts whatever its level, how often is up to the trait, and one more is refused without a word."""
    client = client_of(mod)
    rex = rex_of(client, 1_300_000_007)
    has = lambda: client.get(rex, kind="dino").get("traits") or []                        # noqa: E731
    client.dino(rex, add_traits=["Cold[0]", "Cold[0]", "Cold[2]", "Cold[1]"])
    assert has() == ["Cold[0]", "Cold[0]", "Cold[2]"]
    client.dino(rex, remove_traits=["Cold[0]"])
    assert has() == ["Cold[0]", "Cold[2]"]
    client.dino(rex, add_traits=["Aggressive[0]"] * 3)
    assert has()[2:] == ["Aggressive[0]"] * 2
