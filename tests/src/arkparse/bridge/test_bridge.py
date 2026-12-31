"""arkparse.bridge: specs, the wire format, the client against the fake mod, and the
offline backend writing the same specs into a save."""
import warnings
from pathlib import Path

import pytest

from arkparse import AsaSave
from arkparse.bridge.spec import ItemSpec, StructureSpec
from arkparse.bridge import (BridgeClient, BridgeError, BridgeTimeout, DinoSpec, Ground, LiveBackend, Owner, Placer,
                             SaveBackend, Transform, Unsupported, convert, wire)
from arkparse.bridge import TRACK_STATS
from arkparse.bridge.testing import FakeMod
from arkparse.classes import Classes

RAPTOR = Classes.dinos.raptor
HERE = Transform.at(1000, -2000, 300, yaw=90)
BOX = "/Game/PrimalEarth/Structures/StorageBox_Small.StorageBox_Small_C"
INGOT = "/Game/PrimalEarth/CoreBlueprints/Resources/PrimalItemResource_MetalIngot.PrimalItemResource_MetalIngot_C"
SHIRT = "/Game/PrimalEarth/CoreBlueprints/Items/Armor/Metal/PrimalItemArmor_MetalShirt.PrimalItemArmor_MetalShirt_C"


class _Clock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s


def _client(mod: FakeMod, **kw) -> BridgeClient:
    c = _Clock()
    return BridgeClient(mod, clock=c.now, sleep=c.sleep, **kw)


# -- spec ---------------------------------------------------------------------------------

def test_spec_rules():
    with pytest.raises(ValueError):
        DinoSpec(RAPTOR, HERE, level=10, base_points={"HEALTH": 3})
    with pytest.raises(ValueError):
        DinoSpec(RAPTOR, HERE, name="Rexy")                       # wild dinos have no name
    with pytest.raises(ValueError):
        DinoSpec(RAPTOR, HERE, colors=[1, 2, 3, 4, 5, 6, 7])
    with pytest.raises(ValueError):
        DinoSpec(RAPTOR, HERE, base_points={"LUCK": 3})
    with pytest.raises(ValueError):
        DinoSpec(RAPTOR, HERE, base_points={"HEALTH": 300})
    s = DinoSpec(RAPTOR, HERE, base_points={"health": 10, "MELEE_DAMAGE": 5, "STAMINA": 0},
                 owner=Owner(7), tamed_points={"MELEE_DAMAGE": 4}, mutated_points={"HEALTH": 2})
    assert s.base_points == {"HEALTH": 10, "MELEE_DAMAGE": 5}
    assert s.total_level == 1 + 15 + 4 + 2


def test_transform_yaw():
    assert Transform.at(0, 0, 0, yaw=90).yaw == pytest.approx(90)
    assert Transform.at(0, 0, 0, yaw=-135).yaw == pytest.approx(-135)


def test_spawn_args_fit_one_line():
    s = DinoSpec(RAPTOR, HERE, base_points={k: 20 for k in ("HEALTH", "STAMINA", "OXYGEN", "FOOD", "WEIGHT",
                                                            "MELEE_DAMAGE", "MOVEMENT_SPEED")},
                 colors=[1, 2, 3, 4, 5, 6], is_female=True, owner=Owner(1234567890, 987654321, "Some Player",
                                                                          "A Tribe With Spaces"),
                 name="Big Raptor", tamed_points={"MELEE_DAMAGE": 30}, imprint_pct=100, tag="boss:north")
    line = wire.request("ScriptCommand", "abcd.1", "spawn", s.to_args())
    assert len(line) < wire.MAX_LINE
    req_id, verb, args = wire.parse_request(line)
    assert (req_id, verb) == ("abcd.1", "spawn")
    assert args["tname"] == "A Tribe With Spaces" and args["yaw"] == "90"
    assert args["pts"].startswith("HEALTH:20,")


# -- wire ---------------------------------------------------------------------------------

@pytest.mark.parametrize("value", ["plain", "with space", "a=b", "100%", 'quo"te', "üñí", ""])
def test_values_round_trip(value):
    line = wire.request("", "x.1", "notify", {"text": value})
    assert " " not in line.split(" ", 3)[3] or value == ""
    assert wire.parse_request(line)[2]["text"] == value


def test_an_unreadable_line_does_not_cost_the_others():
    class Lines:
        def send(self, line):
            return None

        def read(self):
            return ['[AB] ev * kill {oops', '[AB] q.1 part x/y z', '[AB] ev * kill {"ts":1,"player":7}']

    c = BridgeClient(Lines())
    assert [e.data["player"] for e in c.events()] == [7] and c.bad_lines == 2


def test_a_line_break_in_a_chat_message_loses_nothing():
    from arkparse.api.rcon_api import RconApi
    api = RconApi("x", 1, "x")
    handle = api.subscribe()
    api.send_cmd = lambda cmd: "2026.12.22_17.00.00: Bob (B): hi\n[SH] ev * order {}\n2026.12.22_17.00.01: [AB] x.1 ok {}\n"
    got = api.get_new_entries(handle)
    assert [e.message for e in got] == ["Bob (B): hi\n[SH] ev * order {}", "[AB] x.1 ok {}"]


@pytest.mark.parametrize("keep", [None, 100])
def test_the_game_log_in_memory_has_a_limit_and_readers_miss_nothing(keep):
    from arkparse.api.rcon_api import RconApi
    api, n = RconApi("x", 1, "x"), [0]
    api.KEEP_LOG = keep

    def fetch(lines):
        api.send_cmd = lambda cmd: "\n".join(f"2026.12.22_17.00.00: [AB] x.{n[0] + i} ok {{}}" for i in range(lines))
        got = [e.message for e in api.get_new_entries(reader)]
        n[0] += lines
        return got
    reader, other, stopped = api.subscribe(), api.subscribe(), api.subscribe()
    seen, seen_other = [], []
    for i in range(60):
        seen += fetch(500 if i == 30 else 7)                       # once far more than is kept
        if i % 5 == 4:
            api.send_cmd = lambda cmd: None
            seen_other += [e.message for e in api.get_new_entries(other)]
    want = [f"[AB] x.{i} ok {{}}" for i in range(n[0])]
    assert seen == want
    api.send_cmd = lambda cmd: None
    late = [e.message for e in api.get_new_entries(stopped)]
    if keep is None:
        assert seen_other == want and late == want and len(api.game_log) == n[0]
    else:
        assert len(api.game_log) <= 125 and late == want[-len(late):] and 100 <= len(late) <= 125
        assert not api.has_new_entries(reader) and not api.has_new_entries(stopped)


def test_parse_replies_and_events():
    r = wire.parse_line('2026.12.10_10.00.00: [AB] ab12.3 ok {"id":"D1"}')
    assert r.kind == "ok" and r.data == {"id": "D1"}
    e = wire.parse_line('[AB] ab12.4 err not_found no actor D9')
    assert (e.code, e.message) == ("not_found", "no actor D9")
    ev = wire.parse_line('[AB] ev s1 death {"id":"D1","killer":"Bob"}')
    assert (ev.sub, ev.name, ev.data["killer"]) == ("s1", "death", "Bob")
    assert wire.parse_line("Player joined") is None
    for forged in ('Bob (Bobby): [AB] ev * kill {"player":1}', '2026.12.10_10.00.00: 123 (Bob): [AB] ev * kill {"player":1}', 'SERVER: [AB] ev * kill {}',
                   '2026-12-10 10:00:00 Bob (Bobby): [AB] x.1 ok {}',
                   '[AB] ev * kill {"ts":1,"a":" (Bobby): ","player":1}'):         # the last: a platform name that is the start of an event
        assert wire.parse_line(forged) is None and wire.tag_of(forged) is None, forged
    assert wire.parse_line('2026-12-10 10:00:00 [AB] ev * kill {"ts":1,"player":1}').data["player"] == 1
    parts = [wire.parse_line('[AB] q.1 part 2/2 "x":1}'), wire.parse_line('[AB] q.1 part 1/2 ok {')]
    assert wire.join_parts(parts).data == {"x": 1}


# -- client against the fake mod ----------------------------------------------------------

def test_hello_and_unsupported():
    client = _client(FakeMod(verbs=["hello", "spawn"]))
    info = client.hello()
    assert info.proto == wire.PROTOCOL and "spawn" in info.verbs
    with pytest.raises(Unsupported):
        client.query(0, 0, 100)


def test_spawn_and_change_a_dino():
    mod = FakeMod()
    client = _client(mod)
    ref = client.spawn_dino(DinoSpec(RAPTOR, HERE, base_points={"HEALTH": 10, "MELEE_DAMAGE": 5},
                                     owner=Owner(7, tribe_name="Raiders"), name="Rip", colors=[3, 4],
                                     tag="boss:1"))
    assert ref.id and ref.raw["level"] == 16 and ref.raw["name"] == "Rip"
    state = client.dino(ref.id, tamed_points={"MELEE_DAMAGE": 9}, mutated_points={"HEALTH": 4},
                        imprint_pct=50, heal=True)
    assert state["total_level"] == 16 + 9 + 4 and state["imprint"] == 50
    state = client.dino(ref.id, wild=True)
    assert (state["team"], state["name"], state["tamed"]) == (0, "", False)
    assert [a.id for a in client.query(1000, -2000, 500)] == [ref.id]
    assert client.destroy(tag="boss:1", dryrun=True) == [ref.id] and ref.id in mod.world
    assert client.destroy(tag="boss:1") == [ref.id] and ref.id not in mod.world


def test_errors_and_lost_replies():
    mod = FakeMod()
    client = _client(mod, timeout=2)
    with pytest.raises(BridgeError) as e:
        client.dino("D404", heal=True)
    assert e.value.code == "not_found"

    mod.drop_first = 1                         # first spawn reply lost: the retry must not spawn twice
    ref = client.spawn_dino(DinoSpec(RAPTOR, HERE, level=30))
    assert len([d for d in mod.world.values() if d["class"] == ref.cls]) == 1

    silent = _client(FakeMod(), timeout=1, retries=0)
    silent.hello()
    silent.transport.drop_first = 5
    with pytest.raises(BridgeTimeout):
        silent.spawn_dino(DinoSpec(RAPTOR, HERE, level=1))


def test_an_older_mod_gets_a_command_that_acts_only_once():
    """2026-12-22: mods before 0.24 run a resent line again, so a lost answer must not lead to a second dino."""
    mod = FakeMod(version="0.23")
    client = _client(mod, timeout=1)
    client.hello()
    mod.drop_first = 1
    with pytest.raises(BridgeTimeout):
        client.spawn_dino(DinoSpec(RAPTOR, HERE, level=30))
    assert len(mod.world) == 1 and sum(" spawn " in line for line in mod.sent) == 1
    mod.drop_first = 1
    assert len(client.query(HERE.x, HERE.y, 1000)) == 1              # looking again does no harm


def test_a_long_command_is_waited_for_as_long_as_the_queue_moves():
    """0.28: a resent line of a command that is still at work hears `working`; it runs once, and only a queue that stands still ends the wait."""
    mod = FakeMod(version="0.28")
    client = _client(mod, timeout=1)
    assert client.has("queue") is True
    mod.slow = {"wall": 6}                                # far more than the two tries of before
    assert client.wall(BOX, [(0, 0, 0, 0), (300, 0, 0, 0)]) == 2
    assert len(mod.world) == 2 and not list(client.events())
    mod.slow = {"wall": 6, "stuck": 1}
    with pytest.raises(BridgeTimeout) as lost:
        client.wall(BOX, [(0, 0, 0, 0)])
    assert len(mod.world) == 3
    mod.slow.clear()
    while client.late(lost.value.req_id) is None:         # it comes after all
        mod.send(mod.sent[-1])
        client._absorb(mod.read())
    assert client.config(queue_ms=0)["queue_ms"] == 0


def test_a_long_batch_is_waited_for_too():
    mod = FakeMod(version="0.28", players=[1])
    client = _client(mod, timeout=1)
    client.hello()
    mod.slow = {"batch": 6}
    tell = [("notify", {"player": 1, "text": str(k)}) for k in range(3)]
    assert [r["sent"] for r in client.batch(tell)] == [1, 1, 1]
    assert len(mod.players[1]["notes"]) == 3                 # done once
    mod.slow["stuck"] = 1
    with pytest.raises(BridgeTimeout):
        client.batch(tell)
    old = FakeMod(version="0.27", players=[1])               # before 0.28 a batch isn't sent again
    client = _client(old, timeout=1)
    client.hello()
    old.drop_first = 1
    with pytest.raises(BridgeTimeout):
        client.batch(tell)
    assert sum(" batch " in ln for ln in old.sent) == 1


def test_the_wait_for_a_queue_that_keeps_moving_ends_too():
    """0.28: past `patience` nobody knows whether it was done: a timeout, never an error, whose late answer can still be asked for."""
    mod = FakeMod(version="0.28", players=[1])
    now = [0.0]
    client = BridgeClient(mod, timeout=1, poll=0.1, clock=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s))
    client.hello()
    assert client.patience == 300
    mod.slow = {"wall": 10_000, "batch": 10_000}

    def lasts(call):
        began = now[0]
        with pytest.raises(BridgeTimeout) as lost:
            call()
        return now[0] - began, lost.value

    secs, lost = lasts(lambda: client.wall(BOX, [(0, 0, 0, 0)]))
    assert 300 <= secs < 302 and "still busy" in str(lost) and len(mod.world) == 1
    mod._jobs[lost.req_id][0] = 1
    mod.send(next(ln for ln in reversed(mod.sent) if lost.req_id in ln))
    client._absorb(mod.read())
    assert client.late(lost.req_id).data == {"placed": 1}
    assert 20 <= lasts(lambda: client.call("wall", {"bp": BOX, "at": "0:0:0:0", "rows": 1}, patience=20))[0] < 22
    with client.waiting(900):
        assert 900 <= lasts(lambda: client.wall(BOX, [(0, 0, 0, 0)]))[0] < 902
    tell = [("notify", {"player": 1, "text": "a"}), ("notify", {"player": 1, "text": "b"})]
    assert client.patience == 300 and 300 <= lasts(lambda: client.batch(tell))[0] < 302
    assert 20 <= lasts(lambda: client.batch(tell, patience=20))[0] < 22


def test_a_batch_that_is_refused_as_a_whole_says_so_for_each_command():
    mod = FakeMod(version="0.28", players=[1])
    client = _client(mod, timeout=1)
    client.config(enabled=False)
    said = client.batch([("players", None), ("notify", {"player": 1, "text": "a"})])
    assert [e.code for e in said] == ["disabled", "disabled"] and [e.verb for e in said] == ["players", "notify"]


def test_destroy_within_a_radius_needs_its_middle():
    client = _client(FakeMod())
    for call in (client.destroy, client.destroy_count):
        with pytest.raises(ValueError):
            call(r=500)


def test_destroying_what_is_gone_is_an_empty_list_like_the_real_mod():
    client = _client(FakeMod())
    assert client.destroy(id="1_2") == [] and client.destroy_count(id="s3", kind="structure") == 0
    with pytest.raises(BridgeError) as e:
        client.call("destroy", {})
    assert e.value.code == "bad_args"


def test_live_placer_reports_what_it_cannot_do():
    from arkparse.bridge import ItemSpec
    placer = Placer(LiveBackend(_client(FakeMod())))
    spec = DinoSpec(RAPTOR, HERE, level=20, gene_traits=["Robust[0]"], owner=Owner(60000),
                    inventory=[ItemSpec(INGOT, custom_name="Named")])       # traits are live since v0.7
    res = placer.place(spec)
    assert res.skipped == {0: ["inventory.custom_name"]} and res.placed[0].id
    assert res.placed[0].raw["traits"] == ["Robust[0]"]


# -- offline backend: the same spec into a save -------------------------------------------

def test_save_backend_round_trip(rag_limited: AsaSave, temp_file_folder: Path):
    copy = temp_file_folder / "bridge_save_backend.db"
    rag_limited.store_db(copy)
    save = AsaSave(path=copy)
    spec = DinoSpec(RAPTOR, HERE, base_points={"HEALTH": 12, "MELEE_DAMAGE": 7}, is_female=True,
                    colors=[10, 20], owner=Owner(1234567890, tribe_name="Bridge Tribe"), name="Offline",
                    tamed_points={"STAMINA": 3}, imprint_pct=40, passive=True)
    res = Placer(SaveBackend(save)).place(spec)
    assert res.skipped == {0: ["passive"]}
    dino = res.placed[0]

    back = convert.dino_spec(dino)
    assert back.blueprint == RAPTOR
    assert back.base_points == spec.base_points
    assert back.tamed_points == spec.tamed_points
    assert back.is_female and back.colors[:2] == [10, 20]
    assert back.owner.team == 1234567890 and back.name == "Offline"
    assert back.transform.position == pytest.approx(HERE.position)
    assert back.transform.yaw == pytest.approx(90, abs=0.01)


def test_edit_only_names_changed_stats_and_can_zero_them():
    mod = FakeMod()
    client = _client(mod)
    ref = client.spawn_dino(DinoSpec(RAPTOR, HERE, base_points={"HEALTH": 10, "STAMINA": 4}, owner=Owner(7),
                                     tamed_points={"MELEE_DAMAGE": 5}))
    state = client.dino(ref.id, base_points={"STAMINA": 0}, tamed_points={"MELEE_DAMAGE": 0, "HEALTH": 2})
    assert state["base_points"] == {"HEALTH": 10}
    assert state["tamed_points"] == {"HEALTH": 2}
    assert state["total_level"] == 1 + 10 + 2


def test_sex_is_fixed_after_spawn():
    """The game has no setter for bIsFemale: the mod refuses, the client raises Unsupported."""
    client = _client(FakeMod())
    assert "sex" in client.hello().unsupported_edit
    raptor = client.spawn_dino(DinoSpec(RAPTOR, HERE, level=10, is_female=True))
    assert raptor.raw["female"] is True
    with pytest.raises(Unsupported):
        client.dino(raptor.id, is_female=False)


def test_spawn_structures_and_clean_up_by_kind():
    from arkparse.bridge import StructureSpec
    client = _client(FakeMod())
    floor = "/Game/PrimalEarth/Structures/Metal/Floor_Metal.Floor_Metal_C"
    refs = client.spawn_structures([
        StructureSpec(floor, Transform.at(0, 0, 100), owner=Owner(1234567890, 42, "P", "Tribe"), tag="b1"),
        StructureSpec(floor, Transform.at(300, 0, 100, 90), owner=Owner(1234567890), tag="b1")])
    assert [r.raw["kind"] for r in refs] == ["structure", "structure"]
    assert refs[0].raw["tname"] == "Tribe" and refs[1].raw["yaw"] == 90
    assert client.destroy(tag="b1") == []                       # dinos by default, like the mod
    assert sorted(client.destroy(tag="b1", kind="structure")) == sorted(r.id for r in refs)
    with pytest.raises(Unsupported):
        client.spawn_structure(StructureSpec(floor, Transform.at(0, 0, 0), pin=1234), strict=True)


# -- items, structures, players (mod v0.4-0.5) -----------------------------------------------



def test_class_paths_and_item_entries():
    from arkparse.bridge import ItemSpec, class_path
    assert class_path("/Game/A/Rex_BP.Rex_BP") == "/Game/A/Rex_BP.Rex_BP_C"
    assert class_path("/Game/A/Rex_BP") == "/Game/A/Rex_BP.Rex_BP_C"
    assert class_path("/Game/A/Rex_BP.Rex_BP_C") == "/Game/A/Rex_BP.Rex_BP_C"
    e = ItemSpec(INGOT[:-2], quantity=137).to_entry()
    assert e == INGOT + ",137,0,0,0,"
    e = ItemSpec(SHIRT, is_blueprint=True, equipped=True, quality=5, raw_stats={1: 20000, 2: 30000}).to_entry()
    assert e.endswith(",1,5,1,1,1:20000/2:30000")


def test_equipment_stats_round_trip_to_raw():
    """In-game values -> raw ItemStatValues: the inverse of what arkparse reads from a save."""
    from types import SimpleNamespace
    from arkparse.api.json_api import JsonApi
    from arkparse.bridge import ItemSpec
    from arkparse.enums import ArkEquipmentStat
    spec = ItemSpec(SHIRT, stats={"ARMOR": 150.0, ArkEquipmentStat.DURABILITY: 300.0})
    raw = spec.raw()
    obj = SimpleNamespace(blueprint=SHIRT)
    assert JsonApi.get_actual_value(obj, ArkEquipmentStat.ARMOR, raw[1]) == pytest.approx(150.0, abs=0.1)
    assert JsonApi.get_actual_value(obj, ArkEquipmentStat.DURABILITY, raw[2]) == pytest.approx(300.0, abs=0.1)
    assert ItemSpec(SHIRT, stats={"ARMOR": 150.0}, raw_stats={1: 7}).raw() == {1: 7}     # raw wins
    with pytest.raises(ValueError):
        ItemSpec(SHIRT, stats={"SPEED": 1}).raw()


def test_fill_give_and_list_inventories():
    from arkparse.bridge import ItemSpec, StructureSpec
    mod = FakeMod(players=[77])
    client = _client(mod)
    rex = client.spawn_dino(DinoSpec(Classes.dinos.rex, HERE, level=10, owner=Owner(60000),
                                     inventory=[ItemSpec(INGOT, 10)]))
    assert [i["qty"] for i in client.inventory(rex.id)] == [10]
    with pytest.raises(BridgeError):                     # wild dinos have no inventory
        client.spawn_dino(DinoSpec(Classes.dinos.rex, HERE, level=10, inventory=[ItemSpec(INGOT)]))
    box = client.spawn_structure(StructureSpec(BOX, Transform.at(0, 0, 0), owner=Owner(60000),
                                               items=[ItemSpec(INGOT, 137), ItemSpec(SHIRT, raw_stats={1: 5})]))
    items = client.inventory(box.id, kind="structure")
    assert [(i["qty"], i["stats"][1]) for i in items] == [(137, 0), (1, 5)]
    res = client.fill(box.id, [ItemSpec(INGOT, 1), ItemSpec("/Game/Nope.Nope_C")], kind="structure", clear=True)
    assert res[0]["added"] == 1 and res[0]["failed"] == "/Game/Nope.Nope_C"
    assert client.give(77, [ItemSpec(INGOT, 50)])["added"] == 1
    assert client.inventory(player=77)[0]["qty"] == 50
    with pytest.raises(BridgeError):
        client.give(78, [ItemSpec(INGOT)])
    n = len(mod.sent)
    res = client.fill(rex.id, [ItemSpec(SHIRT, raw_stats={1: k + 1}) for k in range(40)])      # > one line: batched
    assert len(mod.sent) - n > 1 and res[0]["added"] == 40
    assert len(client.inventory(rex.id)) == 41


WOOD_ITEM = "/Game/PrimalEarth/CoreBlueprints/Resources/PrimalItemResource_Wood.PrimalItemResource_Wood_C"


def test_items_never_go_over_a_part_stack():
    """Mods before 0.26 write the asked amount over a part stack: 150 ingots, 10 bought, 10 left (seen in the DevKit, 2026-12-23)."""
    from arkparse.bridge import ItemSpec
    mod = FakeMod(players=[77])
    client = _client(mod)
    assert client.give(77, [ItemSpec(INGOT, 100), ItemSpec(INGOT, 50)])["added"] == 2                    # two entries of one kind count as two
    assert [i["qty"] for i in mod.players[77]["items"]] == [150]
    res = client.give(77, [ItemSpec(INGOT, 10), ItemSpec(WOOD_ITEM, 5), ItemSpec(INGOT, 7), ItemSpec(SHIRT, raw_stats={1: 5})])
    assert res["added"] == 2 and res["held"].endswith("MetalIngot_C") and res["failed"].count("MetalIngot_C") == 2
    assert [i["qty"] for i in mod.players[77]["items"]] == [150, 5, 1]
    n = sum("give" in line for line in mod.sent)
    assert client.give(77, [ItemSpec(INGOT, 10)])["added"] == 0 and sum("give" in line for line in mod.sent) == n      # nothing left to send
    assert client.give(77, [ItemSpec(INGOT, 10)], clear=True)["added"] == 1                               # emptied first: nothing to go over
    with pytest.raises(BridgeError):
        client.give(78, [ItemSpec(INGOT, 1)])
    new = FakeMod(players=[77], version="0.26")
    client = _client(new)
    for _ in range(2):
        assert client.give(77, [ItemSpec(INGOT, 10)]).get("held") is None
    assert [i["qty"] for i in new.players[77]["items"]] == [20] and not any(" inv " in line for line in new.sent)


def test_a_lost_answer_says_what_wasnt_sent(monkeypatch):
    """The late answer only knows of what was sent: what was held back must not count as delivered (AP-87)."""
    from arkparse.bridge import BridgeTimeout, ItemSpec
    mod = FakeMod(players=[77])
    client = _client(mod)
    client.give(77, [ItemSpec(INGOT, 100)])
    real, kept = client.call, {}

    def lose(verb, args=None, *a, **k):
        res = real(verb, args, *a, **k)
        if verb == "give":
            kept["data"] = res
            raise BridgeTimeout("lost")
        return res
    monkeypatch.setattr(client, "call", lose)
    with pytest.raises(BridgeTimeout) as e:
        client.give(77, [ItemSpec(INGOT, 10), ItemSpec(WOOD_ITEM, 5), ItemSpec(WOOD_ITEM, 6)])
    known = client.known_items(e.value)[0]
    assert known["added"] == 0 and known["failed"].split(";") == [WOOD_ITEM, INGOT, WOOD_ITEM]
    res = client.late_items(kept["data"], e.value)[0]
    assert res["added"] == 2 and res["held"] == res["failed"] == INGOT


def test_when_the_second_of_three_requests_is_lost_the_others_are_known(monkeypatch):
    from arkparse.bridge import BridgeTimeout, ItemSpec, class_path
    path = "/Game/PrimalEarth/CoreBlueprints/Resources/PrimalItemResource_{0}.PrimalItemResource_{0}_C".format
    items = [ItemSpec(path(f"Kind{n}" + "x" * 60), 5) for n in range(8)]
    client = _client(FakeMod(players=[77]))
    real, sent = client.call, []

    def lose(verb, args=None, *a, **k):
        res = real(verb, args, *a, **k)
        if verb == "give":
            sent.append((len(args["items"].split(";")), res))
            if len(sent) == 2:
                raise BridgeTimeout("lost")
        return res
    monkeypatch.setattr(client, "call", lose)
    with pytest.raises(BridgeTimeout) as e:
        client.give(77, items)
    first, second = sent[0][0], sent[1][0]
    assert first + second < 8
    paths = [class_path(i.blueprint) for i in items]
    for _ in range(2):                                   # asking changes nothing
        known = client.known_items(e.value)[0]
        assert known["added"] == first and known["failed"].split(";") == paths[first:]
    late = client.late_items(sent[1][1], e.value)[0]
    assert late["added"] == first + second and late["failed"].split(";") == paths[first + second:]


def _kinds(n):
    from arkparse.bridge import ItemSpec
    return [ItemSpec(f"/Game/PrimalEarth/CoreBlueprints/Resources/PrimalItemResource_Kind{k}{'x' * 60}.PrimalItemResource_Kind{k}{'x' * 60}_C", 5)
            for k in range(n)]


@pytest.mark.parametrize("how", ["no inventory", "refused"])
def test_a_later_request_that_fails_takes_only_its_own_items(monkeypatch, how):
    """They died between two requests, or the mod refused the second: what the first one brought is there. Two entries of one kind
    were sent as one, and fail as two."""
    from arkparse.bridge import class_path
    client = _client(FakeMod(players=[77]))
    items = _kinds(8)
    items.append(items[-1])
    real, first = client.call, []

    def call(verb, args=None, *a, **k):
        if verb != "give":
            return real(verb, args, *a, **k)
        if first:
            if how == "refused":
                raise BridgeError("give", "limit", "")
            return {"targets": [{"id": "p77", "error": "no_inventory"}]}
        first.append(len(args["items"].split(";")))
        return real(verb, args, *a, **k)
    monkeypatch.setattr(client, "call", call)
    res = client.give(77, items)
    n = first[0]
    paths = [class_path(i.blueprint) for i in items]
    assert "error" not in res and res["added"] == n < 8 and [f for f in res["failed"].split(";") if f in paths] == paths[n:]


def test_nothing_was_sent_when_the_greeting_gets_no_answer(monkeypatch):
    """Not a BridgeTimeout: its late answer, the greeting's, would look like one about the items."""
    client = _client(FakeMod(players=[77]))

    def lost(*a, **k):
        raise BridgeTimeout("no answer")
    monkeypatch.setattr(client, "call", lost)
    with pytest.raises(BridgeError, match="nothing was sent"):
        client.give(77, _kinds(1))


def test_a_refused_look_doesnt_count_as_empty(monkeypatch):
    from arkparse.bridge import ItemSpec
    mod = FakeMod(players=[77])
    client = _client(mod)
    client.give(77, [ItemSpec(INGOT, 100)])

    def denied(*a, **k):
        raise BridgeError("inv", "denied", "")
    monkeypatch.setattr(client, "inventory", denied)
    assert client.give(77, [ItemSpec(INGOT, 10)])["added"] == 0 and mod.players[77]["items"][0]["qty"] == 100


def test_what_a_full_inventory_leaves_out_is_said():
    """From 0.26: 750 ingots into one free slot: 300 are there, and the answer says that 450 aren't."""
    from arkparse.bridge import ItemSpec
    mod = FakeMod(players=[77], version="0.26")
    mod.stack_size, mod.slot_limit["p77"] = 300, 2
    client = _client(mod)
    assert client.give(77, [ItemSpec(INGOT, 150)]).get("short") is None
    res = client.give(77, [ItemSpec(INGOT, 750), ItemSpec(WOOD_ITEM, 5)])
    assert res["added"] == 1 and res["short"] == {INGOT: 300} and "Wood" in res["failed"]
    assert [i["qty"] for i in mod.players[77]["items"]] == [300, 300]


def test_an_inventory_nobody_can_read_counts_as_holding_everything(monkeypatch):
    from arkparse.bridge import BridgeTimeout, ItemSpec
    mod = FakeMod(players=[77])
    client = _client(mod)
    asked = []

    def silent(*a, **k):
        asked.append(1)
        raise BridgeTimeout("inv", "x", 1)
    monkeypatch.setattr(client, "inventory", silent)
    for _ in range(2):
        res = client.give(77, [ItemSpec(INGOT, 10), ItemSpec(SHIRT, raw_stats={1: 5})])
        assert res["added"] == 1 and "MetalIngot" in res["held"]
    assert len(asked) == 1                               # and it isn't asked again at once


def test_structure_edits_teams_and_players():
    from arkparse.bridge import StructureSpec
    mod = FakeMod(players=[77, 88])
    client = _client(mod)
    s = client.spawn_structure(StructureSpec(BOX, Transform.at(0, 0, 0), owner=Owner(60000), tag="b",
                                             max_health=900, health_pct=50), strict=True)
    st = client.structure(s.id)[0]
    assert (st["max_health"], st["health"]) == (900, 450)
    st = client.structure("b", by="tag", owner=Owner(60001, 5, "P", "T"), damage=100)[0]
    assert (st["team"], st["tname"], st["health"]) == (60001, "T", 350)
    with pytest.raises(BridgeError):                     # of_team narrows the area: nothing left
        client.structure(area=(0, 0, 10), of_team=60000)
    with pytest.raises(Unsupported):
        client.structure(s.id, pin=1234)
    # team= on the edit verbs is the new team; of_team narrows an area
    a = client.spawn_dino(DinoSpec(RAPTOR, Transform.at(0, 0, 0), level=5, owner=Owner(60000)))
    b = client.spawn_dino(DinoSpec(RAPTOR, Transform.at(5, 0, 0), level=5, owner=Owner(60009)))
    moved = client.dino(area=(0, 0, 50), of_team=60000, owner=Owner(60002))["dinos"]
    assert [d["id"] for d in moved] == [a.id] and moved[0]["team"] == 60002
    assert client.dino(b.id, damage=200)["health_pct"] < 100
    # players
    assert client.tp(77, (1, 2, 3)) and mod.players[77]["pos"] == [1, 2, 3]
    assert client.notify("hello all") == 2 and client.notify("hi", player=88) == 1
    assert client.buff(77, add="/Game/B/Buff_Beer") and "/Game/B/Buff_Beer.Buff_Beer_C" in mod.players[77]["buffs"]
    assert client.buff(77, remove="/Game/B/Buff_Beer")
    with pytest.raises(BridgeError, match="denied"):       # the mod refuses it until somebody allows it (0.23)
        client.cheat(77, "SetGodMode 1")
    client.config(deny=[])
    client.cheat(77, "SetGodMode 1")
    assert mod.players[77]["cmds"] == ["SetGodMode 1"]
    with pytest.raises(BridgeError):
        client.cheat(99, "SetGodMode 1")


def test_clear_foliage():
    mod = FakeMod()
    mod.foliage = [[float(i), 0.0, 0.0, True] for i in range(1500)] + [[9999.0, 0.0, 0.0, True]]
    client = _client(mod)
    assert client.clear(0, 0, 0, 2000, dryrun=True) == {"found": 1500}
    assert client.clear(0, 0, 0, 2000) == {"found": 1500, "removed": 1000, "remaining": 500}
    assert client.clear(0, 0, 0, 2000)["remaining"] == 0
    assert mod.foliage[-1][3] is True                      # outside the sphere
    assert client.clear(0, 0, 0, 2000, regrow=True)["visible"] == 1500


def test_traits_signs_and_cryopods():
    from arkparse.bridge import ItemSpec, StructureSpec
    mod = FakeMod(players=[77])
    client = _client(mod)
    rex = client.spawn_dino(DinoSpec(Classes.dinos.rex, HERE, level=10, owner=Owner(60000),
                                     gene_traits=["Aggressive[1]", "InheritHealthRobust[2]"]))
    assert rex.raw["traits"] == ["Aggressive[1]", "InheritHealthRobust[2]"]
    assert client.dino(rex.id, remove_traits=["Aggressive[1]"])["traits"] == ["InheritHealthRobust[2]"]
    with pytest.raises(ValueError):
        client.dino(rex.id, add_traits=["Aggressive"])                  # needs Name[tier]
    sign = "/Game/PrimalEarth/Structures/Sign_Small_Metal.Sign_Small_Metal_C"
    s = client.spawn_structure(StructureSpec(sign, Transform.at(0, 0, 0), owner=Owner(60000), sign_text="Hi"),
                               strict=True)
    assert mod.world[s.id]["text"] == "Hi"
    # a live dino into a pod, and a cryopod item made from a spec
    assert client.cryo(rex.id, player=77)["target"] == "p77" and rex.id not in mod.world
    box = client.spawn_structure(StructureSpec(BOX, Transform.at(0, 0, 0), owner=Owner(60000)))
    res = client.fill(box.id, [ItemSpec(INGOT, 3), ItemSpec("pod", cryopod=DinoSpec(RAPTOR, HERE, level=5,
                                                                                     owner=Owner(60000)))],
                      kind="structure")
    assert res[0]["added"] == 2
    pods = [i for i in mod.world[box.id]["items"] if "dino" in i]
    assert len(pods) == 1 and pods[0]["dino"]["class"].startswith("Raptor")
    with pytest.raises(Unsupported):
        client.fill(rex.id, [ItemSpec("pod", cryopod=DinoSpec(RAPTOR, HERE, level=5, owner=Owner(1)))])


def test_only_the_wanted_traits():
    """The game gives most new dinos a trait of its own; v0.31 can take it away, an older mod leaves it."""
    assert DinoSpec(RAPTOR, HERE, exact_traits=True).to_args()["cleartraits"] == "1"
    assert "cleartraits" not in DinoSpec(RAPTOR, HERE).to_args()
    for version, left in (("0.31", ["Robust[0]"]), ("0.30", ["Aggressive[1]", "Robust[0]"])):
        client = _client(FakeMod(players=[77], version=version))
        rex = client.spawn_dino(DinoSpec(Classes.dinos.rex, HERE, level=10, owner=Owner(60000), gene_traits=["Aggressive[1]"]))
        assert client.call("dino", {"id": rex.id, "cleartraits": 1, "traits": "Robust[0]"})["traits"] == left


def test_watch_events():
    from arkparse.bridge import StructureSpec
    client = _client(FakeMod())
    a = client.spawn_dino(DinoSpec(RAPTOR, HERE, level=5, owner=Owner(60000), tag="w"))
    b = client.spawn_dino(DinoSpec(RAPTOR, HERE, level=5, owner=Owner(60000), tag="v"))
    sub = client.watch("w", by="tag", on=["death", "damage", "destroyed"])
    assert sub["ids"] == [a.id]
    client.dino(a.id, damage=100)
    client.dino(a.id, kill=True)
    ev = [(e.sub, e.name, e.data["id"]) for e in client.events()]
    assert ev == [(sub["sub"], "damage", a.id), (sub["sub"], "death", a.id), (sub["sub"], "destroyed", a.id)]
    other = client.watch(b.id, on=["damage"])
    assert client.unwatch(other["sub"]) == 1
    client.dino(b.id, damage=10)
    assert list(client.events()) == []
    box = client.spawn_structure(StructureSpec(BOX, Transform.at(0, 0, 0), owner=Owner(60000), tag="s"))
    s = client.watch("s", by="tag", kind="structure")
    client.destroy(tag="s", kind="structure")
    assert [(e.name, e.data["id"]) for e in client.events()] == [("destroyed", box.id)]
    with pytest.raises(ValueError):
        client.watch(a.id, on=["exploded"])


def _chests(client, n, team=60000, x=0):
    return [client.spawn_structure(StructureSpec(BOX, Transform.at(x + 300 * k, 0, 0), owner=Owner(team), tag="maze")).id for k in range(n)]


def test_a_broken_structure_names_who_did_it():
    """v0.27: two players side by side, each their own chest; dinos; and nothing for what a command takes away."""
    mod = FakeMod(players=[77, 78], version="0.27")
    client = _client(mod)
    a, b, c, d, e, gone, blown = _chests(client, 7)
    sub = client.watch("maze", by="tag", kind="structure", on=["broken"])["sub"]
    mod.break_structure(a, by=77)
    mod.break_structure(b, by=78, weapon="PrimalItem_WeaponSword_C")
    mod.break_structure(c, by=77, dino="Rex_Character_BP_C", dtype="DmgType_Melee_Dino_Carnivore_Large_C")
    mod.break_structure(d, tame_team=1_300_000_078)
    client.structure(e, damage=1e6)                                    # damage by nobody
    client.destroy(id=gone, kind="structure")
    mod.break_structure(blown, c4_of=78)
    got = {ev.data["id"]: ev.data for ev in client.events() if ev.sub == sub and ev.name == "broken"}
    assert list(got) == [a, b, c, d, e, blown]
    c4 = got.pop(blown)
    assert (c4["cause"], c4["player"], c4["tribe"], c4["causer"], c4["weapon"]) == ("structure", 78, 1_300_000_078, "C4Charge_C", "")
    assert [(r["player"], r["cause"], r["dino"]) for r in got.values()] == [
        (77, "player", False), (78, "player", False), (77, "player", True), (None, "tame", True), (None, "env", False)]
    assert got[a]["tribe"] == 1_300_000_077 and got[a]["team"] == 60000 and got[b]["weapon"] == "PrimalItem_WeaponSword_C"
    assert got[c]["weapon"] == "" and got[c]["mount"] == "Rex_Character_BP_C" and got[d]["tribe"] == 1_300_000_078
    assert client.query(0, 0, 9999, kind="structure") == []
    assert next(r for r in client.perf()["rows"] if r["name"] == "event broken")["runs"] == 6


def test_a_hundred_broken_at_once_are_all_told_once_each():
    mod = FakeMod(players=[77], version="0.27")
    client = _client(mod)
    ids = _chests(client, 100)
    client.watch(area=(15000, 0, 20000, 0), kind="structure", on=["broken"], team=60000)
    for sid in ids:
        mod.break_structure(sid, by=77)
    assert [e.data["id"] for e in client.events() if e.name == "broken"] == ids


def test_broken_is_off_unless_asked_and_picked_up_again_by_place_and_team():
    mod = FakeMod(players=[77], version="0.27")
    client = _client(mod)
    first, second, third = _chests(client, 3)
    other = _chests(client, 1, team=70000, x=1500)[0]
    mod.break_structure(first, by=77)                                  # nobody watches
    client.watch("maze", by="tag", kind="structure")
    mod.break_structure(second, by=77)                                 # watched, but not for this
    assert [e.name for e in client.events() if e.sub != "*"] == ["destroyed"]
    mod.watch_sub.clear(), mod.watch_on.clear()                        # a server restart: no subscriptions, no tags
    for st in mod.world.values():
        st.pop("tag", None)
    assert client.watch(area=(0, 0, 5000, 0), kind="structure", on=["broken"], team=60000)["ids"] == [third]
    mod.break_structure(other, by=77)
    mod.break_structure(third, by=77)
    assert [e.data["id"] for e in client.events() if e.sub != "*"] == [third]
    with pytest.raises(ValueError):
        client.watch(third, on=["broken"])                             # dinos have "death"


def test_an_older_mod_is_not_asked_for_broken_or_a_message_to_an_area():
    mod = FakeMod(players=[77], version="0.26")
    client = _client(mod)
    with pytest.raises(Unsupported):
        client.watch("maze", by="tag", kind="structure", on=["broken"])
    with pytest.raises(Unsupported):
        client.notify("Run", area=(0, 0, 500))                         # that mod would tell everybody
    assert mod.players[77]["notes"] == [] and client.notify("Hi") == 1


def test_a_message_to_everybody_in_an_area():
    mod = FakeMod(players=[1, 2, 3, 4], version="0.27")
    client = _client(mod)
    for pid, pos in ((1, [100.0, 0.0, 0.0]), (2, [900.0, 0.0, 0.0]), (3, [0.0, 0.0, 5000.0]), (4, [0.0, 0.0, 0.0])):
        mod.players[pid]["pos"] = pos
    mod.players[4]["dead"] = True
    told = lambda: {pid for pid, p in mod.players.items() if p["notes"] and p["notes"].pop()}
    assert client.notify("maze", area=(0, 0, 500)) == 2 and told() == {1, 3}               # any height
    assert client.notify("maze", area=(0, 0, 500, 0)) == 1 and told() == {1}
    assert client.notify("maze", area=(0, 0, 500, 0), h=6000) == 2 and told() == {1, 3}
    assert client.notify("maze", player=2, area=(0, 0, 500)) == 0 and client.notify("maze", player=2) == 1
    with pytest.raises(BridgeError, match="bad_args"):
        client.call("notify", {"text": "x", "r": 5})
    with pytest.raises(ValueError):
        client.notify("x", h=5)


# -- v0.9: exact damage, unequipped report, players ---------------------------------------------

def test_exact_and_scaled_damage():
    from arkparse.bridge import StructureSpec
    client = _client(FakeMod())
    box = client.spawn_structure(StructureSpec(BOX, Transform.at(0, 0, 0), owner=Owner(60000), tag="d"))
    assert client.structure(box.id, damage=100)[0]["health"] == 900          # exactly 100
    assert client.structure(box.id, damage=100, scaled=True)[0]["health"] == 865   # the game's 35
    a = client.spawn_dino(DinoSpec(RAPTOR, HERE, level=5, owner=Owner(60000)))
    sub = client.watch(a.id, on=["damage"])
    assert client.dino(a.id, damage=100)["health_pct"] == 90
    assert [e.data["amount"] for e in client.events()] == [100.0]
    assert client.unwatch(sub["sub"]) == 1


def test_unequipped_saddle_is_reported():
    import warnings
    from arkparse.bridge import ItemSpec
    client = _client(FakeMod())
    raptor = client.spawn_dino(DinoSpec(RAPTOR, HERE, level=5, owner=Owner(60000)))
    rex_saddle = "/Game/PrimalEarth/CoreBlueprints/Items/Armor/Saddles/PrimalItemArmor_RexSaddle.PrimalItemArmor_RexSaddle_C"
    raptor_saddle = rex_saddle.replace("Rex", "Raptor")
    res = client.fill(raptor.id, [ItemSpec(rex_saddle, equipped=True)], listing=True)[0]
    assert res["unequipped"] == "PrimalItemArmor_RexSaddle_C" and res["added"] == 1
    assert [i["equipped"] for i in res["items"]] == [False]                  # still in the inventory
    res = client.fill(raptor.id, [ItemSpec(raptor_saddle, equipped=True)])[0]
    assert res["unequipped"] == ""
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        client.spawn_dino(DinoSpec(RAPTOR, HERE, level=5, owner=Owner(60000),
                                   inventory=[ItemSpec(rex_saddle, equipped=True)]))
    assert any("not equipped" in str(x.message) for x in w)


def test_players_list():
    client = _client(FakeMod(players=[77]))
    (p,) = client.players()
    assert (p["id"], p["name"], p["tribe"], p["team"]) == (77, "Player 77", "Tribe of Player 77", 1_300_000_077)


# -- v0.10: player tracking -------------------------------------------------------------------

def test_players_with_only_the_fields_asked_for():
    from arkparse.bridge.client import PLAYER_FIELDS
    mod = FakeMod(players=[77, 88])
    client = _client(mod)
    full = client.players()[0]
    groups = {k for keys in PLAYER_FIELDS.values() for k in keys}
    assert groups < set(full) and mod.sent[-1].endswith(" players")
    assert set(client.players(fields=())[0]) == set(full) - groups and "fields=basic" in mod.sent[-1]
    assert set(client.players(fields=["body", "live"])[1]) == set(full) - set(PLAYER_FIELDS["stats"])
    with pytest.raises(ValueError):
        client.players(fields=["inventory"])


@pytest.mark.parametrize("version", ["0.22", "0.23", "0.24"])
def test_older_mods_are_asked_and_answer_as_before(version):
    mod = FakeMod(players=[77], version=version)
    client = _client(mod)
    row = client.players(fields=())[0]
    assert {"stats", "live", "xp"} < set(row) and "fields" not in mod.sent[-1]
    assert ("account" in row) == (version != "0.22")
    assert client.has("once") == client.supports("events") == (version == "0.24") and not client.has("fields")
    with pytest.raises(Unsupported):
        client.perf()


def test_perf_says_what_ran_and_starts_again_after_a_reset():
    mod = FakeMod(players=[77])
    client = _client(mod)
    client.players()
    client.players()
    rows = {r["name"]: r for r in client.perf(reset=True)["rows"]}
    assert rows["cmd players"]["runs"] == 2 and rows["cmd players"]["max_ms"] >= rows["cmd players"]["avg_ms"] > 0
    assert [r["name"] for r in client.perf()["rows"]] == ["cmd perf"]
    mod.drop_first = 1
    assert client.perf()["rows"]                       # only looks: sent again after a lost answer


@pytest.mark.parametrize("version, stays", [("0.24", False), ("0.25", True)])
def test_a_wild_dino_far_from_everybody_does_not_survive_a_move_before_025(version, stays):
    mod = FakeMod(version=version)
    client = _client(mod)
    ref = client.spawn_dino(DinoSpec(RAPTOR, HERE, level=30))
    mod.asleep_far.add(ref.id)
    assert client.dino(ref.id, to=Transform.at(1, 2, 3))["pos"] == [1.0, 2.0, 3.0]
    assert bool(client.query(1, 2, 100)) is stays


def test_player_tracking():
    mod = FakeMod(players=[77, 88])
    client = _client(mod)
    sub = client.track()
    assert sub["on"] == "death,kill"
    dodo = client.spawn_dino(DinoSpec(RAPTOR, HERE, level=5))
    client.dino(dodo.id, damage=100000, by_player=77)                       # 77 kills a wild dino
    mod.kill_player(88, by=77)                                       # and player 88
    evs = [(e.name, e.data) for e in client.events() if e.sub == sub["sub"]]
    assert [n for n, _ in evs] == ["kill", "death", "kill"]
    assert evs[0][1]["victim"]["id"] == dodo.id and evs[1][1]["killer"]["player"] == 77
    assert evs[1][1]["cause"] == "player" and "ts" in evs[1][1]
    me, other = sorted(client.players(), key=lambda p: p["id"])
    assert (me["kills"], me["deaths"], other["deaths"], other["dead"]) == (2, 0, 1, True)
    assert other["last_death"] == [0.0, 0.0, 0.0] and me["riding"] is None and "level" in me
    client.untrack()
    mod.kill_player(77)
    assert [e for e in client.events() if e.sub == sub["sub"]] == []


# ---- v0.11 player stats -------------------------------------------------------------------------

def test_stats_names_match_the_mod():
    from arkparse.bridge import TRACK_STATS
    from arkparse.bridge.testing import PSTATS, CFG
    from arkparse.bridge import TRACK_CFG
    assert TRACK_STATS == PSTATS and set(CFG) == TRACK_CFG


def test_damage_taken_by_kind_and_pvp_time():
    mod = FakeMod(players=[1, 2])
    client = _client(mod)
    mod.players[2]["team"] = 1_300_000_099
    mod.hit_player(1, 30, by=2)                       # enemy player
    mod.hit_player(1, 20, tame_team=1_300_000_099)    # enemy tame
    mod.hit_player(1, 5, tame_team=100)               # wild dino
    mod.hit_player(1, 7)                              # environment
    mod.tick(4)
    me = {p["id"]: p for p in client.players()}[1]
    st = me["stats"]
    assert (st["dmg_taken_player"], st["dmg_taken_tame"], st["dmg_taken_wild"], st["dmg_taken_env"]) == (30, 20, 5, 7)
    assert me["live"]["pvp_since"] == 4 and me["live"]["in_combat"] is True and st["fights"] == 1
    other = {p["id"]: p for p in client.players()}[2]
    assert other["stats"]["dmg_dealt_player"] == 30


def test_friendly_fire_and_death_causes_and_streaks():
    mod = FakeMod(players=[1, 2, 3])
    client = _client(mod)
    mod.players[3]["team"] = mod.players[1]["team"]           # 1 and 3 share a tribe
    mod.hit_player(1, 10, by=3)
    mod.kill_player(2, by=1)
    mod.respawn(2)
    mod.kill_player(2, by=1)
    mod.respawn(2)
    mod.kill_player(2, tame_team=100)                         # a wild dino
    mod.kill_player(1, by=3)                                  # a tribe mate
    st = client.stats()["stats"]
    assert st["p1"]["dmg_taken_friendly"] == 10 and st["p3"]["dmg_dealt_friendly"] == 10
    assert (st["p1"]["kills_player"], st["p1"]["best_kill_streak"], st["p1"]["kill_streak"]) == (2, 2, 0)
    assert (st["p2"]["deaths_player"], st["p2"]["deaths_wild"], st["p2"]["worst_death_streak"]) == (2, 1, 3)
    assert st["p1"]["deaths_friendly"] == 1 and st["p3"]["kills_friendly"] == 1 and st["p2"]["respawns"] == 2


def test_play_time_afk_distance_and_history():
    mod = FakeMod(players=[1])
    client = _client(mod)
    client.track_config(afk=30, hist_every=10)
    for step in range(10):                       # 30 s walking 300 per 3 s
        mod.players[1]["pos"] = [300.0 * step, 0.0, 0.0]
        mod.tick(3)
    mod.players[1]["riding"] = {"id": "1_2", "class": "Raptor_Character_BP_C"}
    for step in range(5):
        mod.players[1]["pos"] = [2700.0 + 1000.0 * (step + 1), 0.0, 0.0]
        mod.tick(3)
    for _ in range(20):                          # 60 s standing still
        mod.tick(3)
    p = client.players()[0]
    st = p["stats"]
    assert st["dist_foot"] == 2700 and st["dist_mounted"] == 5000
    assert st["play_total"] == 105 and st["play_afk"] > 0 and st["play_active"] > 0
    assert p["live"]["afk"] is True
    rows = list(client.iter_history(limit=3))
    assert rows[0].player == 1 and rows[0].x == 0 and any("r" in r.flags for r in rows)
    assert [r.seq for r in rows] == sorted(r.seq for r in rows) and len(rows) == mod.hist_seq
    assert client.history(since=rows[-1].seq)["rows"] == []


def test_cheat_flags_teleport_and_nearby_and_log_lines():
    mod = FakeMod(players=[1, 2])
    client = _client(mod)
    mod.players[2]["team"] = 1_300_000_099
    mod.tick(3)
    mod.players[2]["pos"] = [500.0, 0.0, 0.0]         # an enemy walks up
    mod.set_flag(1, "god")
    mod.tick(3)
    mod.players[1]["pos"] = [90000.0, 0.0, 0.0]       # and 1 teleports away
    mod.tick(3)
    lines = mod.read()                                 # what a log hook would see
    st = client.players()[0]["stats"]
    assert st["suspect_god"] == 1 and st["suspect_teleport"] == 1
    from arkparse.bridge import log_events
    names = [e.name for e in log_events(lines)]
    assert "enemy_near" in names and names.count("suspect") == 2 and "session" in names
    assert all("ts" in e.data for e in log_events(lines))
    assert [e.name for e in log_events(lines, ["suspect"])] == ["suspect", "suspect"]


def test_stats_survive_a_restart_through_the_store():
    mod = FakeMod(players=[1, 2])
    client = _client(mod)
    mod.kill_player(2, by=1)
    client.track_config(radius=6000, save=True)
    mod2 = FakeMod(players=[1], store=mod.store, saved=mod.world_save())       # the server restarted
    client2 = _client(mod2)
    st = client2.stats()
    assert st["stats"]["p1"]["kills"] == 1 and st["stats"]["p2"]["deaths"] == 1
    assert st["names"]["p2"]["name"] == "Player 2"
    assert client2.track_config()["cfg"]["radius"] == 6000
    assert client2.reset_stats("p2") > 0 and "p2" not in client2.stats()["stats"]


# ---- v0.12 get ----------------------------------------------------------------------------------

def test_get_by_live_id_and_from_arkparse_objects():
    from types import SimpleNamespace
    from arkparse.bridge import live_ref, u32, StructureSpec, ItemSpec
    mod = FakeMod(players=[7])
    client = _client(mod)
    rex = client.spawn_dino(DinoSpec(RAPTOR, HERE, level=20, owner=Owner(1_300_000_007)))
    got = client.get(rex.id, kind="dino")
    assert got["id"] == rex.id and got["stats"]["HEALTH"][1] > 0 and "mutations" in got and got["items"] == []
    box = client.spawn_structure(StructureSpec(BOX, HERE, owner=Owner(1_300_000_007)))
    client.fill(box.id, [ItemSpec(INGOT, quantity=5)], kind="structure")
    s = client.get(box.id, kind="structure")
    assert s["container"] is True and s["items"][0]["qty"] == 5
    item_id = s["items"][0]["id"]
    it = client.get(item_id, kind="item")
    assert it["owner"] == box.id and it["class"].endswith("_C")
    with pytest.raises(BridgeError):                    # not in any player's inventory
        client.get(item_id, kind="item", where="player")
    me = client.get(7, kind="player")
    assert me["id"] == 7 and me["inventory"] == [] and "stats" in me
    tribe = client.get(1_300_000_007, kind="tribe")
    assert "p7" in tribe["members"]
    # arkparse objects -> live ids (uint32 in the save, int32 in Blueprint)
    dino = SimpleNamespace(id_=SimpleNamespace(id1=12, id2=34))
    assert live_ref(dino) == ("dino", "12_34")
    item = type("InventoryItem", (), {})()
    item.id_ = SimpleNamespace(id1=4294967295, id2=5)
    assert live_ref(item) == ("item", "-1_5") and u32(-1) == 4294967295
    assert live_ref(3_000_000_000, kind="structure") == ("structure", "s-1294967296")
    with pytest.raises(BridgeError):
        client.get("999_999", kind="dino")


def test_pvp_hits_between_player_characters_are_logged():
    from arkparse.bridge import log_events
    mod = FakeMod(players=[1, 2])
    client = _client(mod)
    mod.players[2]["team"] = 1_300_000_099
    mod.hit_player(1, 40, by=2, weapon="PrimalItem_WeaponRifle_C")
    mod.hit_player(1, 30, tame_team=1_300_000_099)          # their tame: not a pvp_hit
    hits = [e.data for e in log_events(mod.read(), ["pvp_hit"])]
    assert len(hits) == 1 and hits[0]["attacker"] == 2 and hits[0]["victim"] == 1
    assert hits[0]["weapon"] == "PrimalItem_WeaponRifle_C" and hits[0]["amount"] == 40 and hits[0]["friendly"] is False
    st = client.stats()["stats"]
    assert st["p2"]["hits_dealt_player"] == 1 and st["p1"]["hits_taken_player"] == 1


def test_rcon_transport_reads_through_the_log_subscription():
    """With RconApi's subscription the transport never calls GetGameLog itself (that would take
    the lines away from the other readers of the log)."""
    from types import SimpleNamespace
    from arkparse.bridge import RconTransport

    class Rcon:
        def __init__(self):
            self.sent, self.log, self.handles = [], [], {}

        def send_cmd(self, cmd):
            self.sent.append(cmd)
            return "Server received, But no response!!"

        def subscribe(self):
            self.handles["h"] = len(self.log)
            return "h"

        def get_new_entries(self, h):
            new = self.log[self.handles[h]:]
            self.handles[h] = len(self.log)
            return new

    rcon = Rcon()
    t = RconTransport(rcon)
    assert t.read() == []
    rcon.log += [SimpleNamespace(time="2026.12.12_14.00.00", message="[AB] x.1 ok {}"),
                 SimpleNamespace(time="2026.12.12_14.00.00", message="Survivor: [AB] x.2 ok {}"),
                 SimpleNamespace(time="2026.12.12_14.00.00", message="[AB] x.3 ok {}", message_prefix="123 (Survivor)", type=2),
                 SimpleNamespace(time="2026.12.12_14.00.01", message="someone joined")]
    assert t.read() == ["2026.12.12_14.00.00 [AB] x.1 ok {}"]
    assert not any(c.lower().startswith("getgamelog") for c in rcon.sent)


def test_respawn_starts_a_new_path_and_deathcaches_find_the_body():
    mod = FakeMod(players=[1])
    client = _client(mod)
    client.track(on=["all"])
    mod.players[1]["pos"] = [1000.0, 2000.0, 100.0]
    mod.tick(10)
    mod.give_items = None
    mod.players[1]["items"] = [{"class": "PrimalItemResource_MetalIngot_C", "qty": 50, "equipped": False}]
    mod.kill_player(1)
    mod.respawn(1, pos=(-50000.0, 0.0, 0.0))
    mod.tick(10)
    names = [e.name for e in client.events() if e.sub != "*"]
    assert "respawn" in names
    rows = list(client.iter_history(player=1))
    assert ["s" in r.flags for r in rows] == [True, True]      # the first body's start, then the respawn
    deaths = client.deathcaches(1)
    assert deaths[0]["pos"] == [1000, 2000, 100] and deaths[0]["bodies"][0]["items"] == 1


def test_an_area_with_a_height_leaves_out_what_is_far_above_or_below():
    for version, found in ("0.25", 2), ("0.26", 1):
        client = _client(FakeMod(version=version))
        here, above = (client.spawn_dino(DinoSpec("/Game/X/Raptor_Character_BP.Raptor_Character_BP", Transform.at(0, 0, z))) for z in (0, 30000))
        assert len(client.query(0, 0, 500)) == 2 and len(client.query(0, 0, 500, z=100)) == found
        assert len(client.destroy(x=0, y=0, z=0, r=500)) == found


def test_a_death_bag_is_listed_and_brought():
    from arkparse.bridge import ItemSpec
    mod = FakeMod(players=[1, 2], version="0.26")
    client = _client(mod)
    mod.players[1]["pos"] = [1000.0, 2000.0, 100.0]
    client.give(1, [ItemSpec(INGOT, quantity=50), ItemSpec(WOOD_ITEM, quantity=5)])
    mod.kill_player(1)
    bag = client.bags(1)[0]
    assert (bag["kind"], bag["items"], bag["left"], bag["pos"]) == ("body", 2, 1800, [1000, 2000, 100]) and client.bags(2) == []
    with pytest.raises(BridgeError):                    # still dead
        client.bring_bag(1, bag["id"])
    mod.respawn(1, pos=(-50000.0, 0.0, 0.0))
    with pytest.raises(BridgeError) as e:               # somebody else's
        client.bring_bag(2, bag["id"])
    assert e.value.code == "no_bag"
    mod.slot_limit["p1"] = 1
    assert client.bring_bag(1, bag["id"])["moved"] == 1 and client.bags(1)[0]["items"] == 1
    del mod.slot_limit["p1"]
    assert client.bring_bag(1, bag["id"])["left"] == 0 and client.bags(1) == []
    assert sorted(i["qty"] for i in client.inventory(player=1)) == [5, 50]


def test_a_batch_nobody_waits_for_is_sent_once_and_its_answers_are_dropped():
    mod = FakeMod(version="0.28", players=[7])
    client = _client(mod)
    client.hello()
    mod.slow = {"batch": 9}
    before = len(mod.sent)
    assert client.batch([("notify", {"player": 7, "text": "x" * 60}) for _ in range(9)], wait=False) == []
    assert len(mod.sent) - before == 3 and len(mod.players[7]["notes"]) == 9
    mod.slow = {}
    client.batch([("notify", {"player": 7, "text": "y"})] * 2, wait=False)
    assert client.players() and not client._replies and len(mod.players[7]["notes"]) == 11


def test_batch_runs_several_commands_in_one_line():
    from arkparse.bridge import ItemSpec
    mod = FakeMod(players=[7])
    client = _client(mod)
    client.hello()
    sent_before = len(mod.sent)
    res = client.batch([("players", None), ("give", {"player": 7, "items": ItemSpec(INGOT, quantity=5).to_entry()}),
                        ("dino", {"id": "nope"})])
    assert len(mod.sent) - sent_before == 1                        # one request line
    assert res[0]["players"][0]["id"] == 7 and res[1]["targets"][0]["added"] == 1
    assert isinstance(res[2], BridgeError) and res[2].code == "not_found"
    many = client.batch([("players", None)] * 40)                 # more than one line holds: split
    assert len(many) == 40 and all("players" in r for r in many)


def test_exact_items_carry_tier_and_rating():
    from arkparse.bridge.spec import exact_item, QUALITY_RATING
    import random
    shirt = "/Game/PrimalEarth/CoreBlueprints/Items/Armor/Metal/PrimalItemArmor_MetalShirt.PrimalItemArmor_MetalShirt_C"
    plain = exact_item(shirt, 0)                      # Primitive: the item as it is crafted, no bonus
    assert not plain.raw_stats and plain.quality_index is None and not plain.quality
    for q in range(1, 6):
        it = exact_item(shirt, q, rng=random.Random(q))
        lo, hi = QUALITY_RATING[q]
        assert lo <= it.rating <= hi and it.quality_index == q
        assert set(it.raw_stats) == {1, 2, 5, 7}
        assert abs(sum(it.raw_stats.values()) / 4 * 0.000760 - it.rating) < 0.001   # arkparse's own rating rule
    mod = FakeMod(players=[7])
    client = _client(mod)
    client.give(7, [exact_item(shirt, 4, rating=8.0)])
    got = mod.players[7]["items"][-1]
    assert got["quality"] == 4 and got["rating"] == 8.0


# -- structures and bases through the Placer ----------------------------------------------

def test_live_placer_spawns_structures_and_bases():
    from arkparse.bridge import StructureSpec
    from arkparse.bridge.spec import BaseSpec, LinkKind, LinkSpec
    mod = FakeMod()
    placer = Placer(LiveBackend(_client(mod)))
    floor = "/Game/PrimalEarth/Structures/Metal/Floor_Metal.Floor_Metal_C"
    wall = "/Game/PrimalEarth/Structures/Metal/Wall_Metal.Wall_Metal_C"
    base = BaseSpec([StructureSpec(floor, HERE, key="f"), StructureSpec(wall, HERE, key="w", pin=1)],
                    links=[LinkSpec(LinkKind.SUPPORT, "w", "f")], keystone="f", owner=Owner(60000))
    res = placer.place([StructureSpec(BOX, HERE, owner=Owner(60000), max_health=5000), base])
    box, refs = res.placed
    assert mod.world[box.id]["kind"] == "structure"
    assert mod.world[refs["w"].id]["on"] == refs["f"].id
    assert res.keys[1] == {"f": refs["f"].id, "w": refs["w"].id}
    assert res.skipped == {1: ["structures.pin"]}


def test_save_backend_places_structures_and_a_whole_base(rag_limited: AsaSave, temp_file_folder: Path):
    from arkparse.basegen import read_export
    from arkparse.basegen.emit import templates_from_exports
    from arkparse.bridge import StructureSpec
    from arkparse.bridge.basespec import from_pieces
    bases = Path(__file__).parents[3] / "test_data" / "bases"
    copy = temp_file_folder / "bridge_save_structures.db"
    rag_limited.store_db(copy)
    save = AsaSave(path=copy)
    store = templates_from_exports(bases, temp_file_folder / "bridge_templates")
    export = read_export(bases / "mixed_6")
    spec = from_pieces(export.pieces.values(), export.edges, export.keystone, at=(5000, 6000, 700), yaw=45,
                       owner=Owner(1_400_000_001, 55, "Placer", "Placer Tribe"))
    one = next(p for p in export.pieces.values() if p.uuid == export.keystone)
    single = StructureSpec(one.blueprint, Transform.at(100, 200, 300), max_health=12345, owner=Owner(1_400_000_002))

    placer = Placer(SaveBackend(save, templates=store))
    assert placer.check(StructureSpec(one.blueprint, HERE, sign_text="hi")) == {0: ["sign_text (not a sign)"]}
    assert placer.check(StructureSpec("/Game/Nope/Nope.Nope_C", HERE)) == {0: ["blueprint (no template)"]}
    res = placer.place([spec, single])
    assert res.ok
    base, structure = res.placed
    assert len(base.structures) == len(export.pieces)
    assert set(res.keys[0]) == {s.key for s in spec.structures}
    assert all(s.owner.tribe_id == 1_400_000_001 for s in base.structures.values())
    keystone = base.structures[res.keys[0][str(export.keystone)]]
    assert (keystone.location.x, keystone.location.y, keystone.location.z) == pytest.approx((5000, 6000, 700))

    back = save.get_game_object_by_id(structure.object.uuid)
    assert back.get_property_value("MaxHealth") == pytest.approx(12345)
    assert back.get_property_value("TargetingTeam") == 1_400_000_002
    assert structure.location.x == pytest.approx(100)


def test_save_backend_needs_a_template_store_for_structures(rag_limited: AsaSave):
    from arkparse.bridge import StructureSpec
    placer = Placer(SaveBackend(rag_limited))
    assert placer.check(StructureSpec(BOX, HERE)) == {0: ["blueprint (no template store)"]}
    with pytest.raises(ValueError, match="template store"):
        placer.place(StructureSpec(BOX, HERE))


# -- mod v0.18 safety settings -----------------------------------------------------------

def test_config_turns_the_bridge_off_and_back_on():
    mod = FakeMod()
    c = _client(mod)
    assert c.config()["enabled"] is True
    c.config(enabled=False)
    with pytest.raises(BridgeError) as e:
        c.spawn_dino(DinoSpec(RAPTOR, HERE, level=5))
    assert e.value.code == "disabled"
    assert c.hello().enabled is False                      # hello still answers
    c.config(enabled=True)
    assert c.spawn_dino(DinoSpec(RAPTOR, HERE, level=5)).id


def test_denied_verbs_are_refused_and_reported_by_hello():
    mod = FakeMod()
    c = _client(mod)
    c.config(deny=["destroy", "cheat"])
    assert c.hello().deny == ["destroy", "cheat"] and not c.supports("destroy") and c.supports("config")
    with pytest.raises(BridgeError) as e:
        c.destroy(id="D1")
    assert e.value.code == "denied"
    fresh = _client(mod)                                   # a client that skips its own check still gets refused
    fresh.hello()
    fresh.info.deny = []
    with pytest.raises(BridgeError) as e:
        fresh.destroy(id="D1")
    assert e.value.code == "denied"
    c.config(deny=[])
    assert c.hello().deny == [] and c.supports("destroy")


def test_radius_and_spawn_rate_limits():
    mod = FakeMod()
    c = _client(mod)
    c.config(max_destroy_r=1000, max_spawns_min=2)
    with pytest.raises(BridgeError) as e:
        c.destroy(x=0, y=0, r=5000)
    assert e.value.code == "limit"
    assert c.destroy(x=0, y=0, r=500) == []
    c.spawn_dino(DinoSpec(RAPTOR, HERE, level=1))
    c.spawn_dino(DinoSpec(RAPTOR, HERE, level=1))
    with pytest.raises(BridgeError) as e:
        c.spawn_dino(DinoSpec(RAPTOR, HERE, level=1))
    assert e.value.code == "limit"
    mod.now += 61                                          # a new minute
    assert c.spawn_dino(DinoSpec(RAPTOR, HERE, level=1)).id


def test_the_cryopod_debuff_times_are_settings():
    c = _client(FakeMod())
    assert (c.config()["cryo_cooldown_s"], c.config()["cryo_sickness_s"]) == (-1, -1)      # the game's own
    assert c.config(cryo_cooldown_s=30)["cryo_cooldown_s"] == 30
    now = c.config(cryo_sickness_s=0)
    assert (now["cryo_cooldown_s"], now["cryo_sickness_s"]) == (30, 0) and now["enabled"]


def test_a_gene_scanner_is_given_with_its_traits():
    mod = FakeMod(players=[77])
    c = _client(mod)
    pid = next(iter(mod.players))
    assert c.gene_scanner(pid, Classes.dinos.rex, ["Robust[0]", "Frail[2]"]) == 2
    it = mod.players[pid]["items"][-1]
    assert it["stored_traits"] == ["Robust[0]", "Frail[2]"] and "Rex" in it["species"]
    for wrong in ([], ["A[0]"] * 11, ["Robust"]):
        with pytest.raises(ValueError):
            c.gene_scanner(pid, Classes.dinos.rex, wrong)


def test_hurt_takes_health_and_kills_when_it_is_enough():
    mod = FakeMod(players=[77])
    c = _client(mod)
    assert c.hurt(77, 50) == {"player": 77, "health": 150.0, "killed": False} and c.players()[0]["health"] == 150
    assert c.hurt(77, 500)["killed"] and c.players()[0]["dead"]
    with pytest.raises(BridgeError, match="dead"):
        c.hurt(77, 1)
    with pytest.raises(ValueError):
        c.hurt(77, 0)


def test_changing_commands_are_audited_and_reads_are_not():
    mod = FakeMod()
    c = _client(mod)
    c.spawn_dino(DinoSpec(RAPTOR, HERE, level=1))
    c.query(0, 0, 100)
    c.players()
    assert [v for _, v in mod.audit] == ["spawn"]


def test_query_filters_are_optional_and_all_must_hold():
    """Like the mod's Match: a class or a team alone searches the whole map, an unknown id finds nothing."""
    mod = FakeMod()
    client = _client(mod)
    rex = "/Game/PrimalEarth/Dinos/Rex/Rex_Character_BP.Rex_Character_BP_C"
    dodo = "/Game/PrimalEarth/Dinos/Dodo/Dodo_Character_BP.Dodo_Character_BP_C"
    near = client.spawn_dino(DinoSpec(rex, Transform.at(0, 0, 0), level=5))
    far = client.spawn_dino(DinoSpec(rex, Transform.at(90_000, 0, 0), level=5))
    client.spawn_dino(DinoSpec(dodo, Transform.at(0, 0, 0), level=5))

    def ids(**args):
        return {a["id"] for a in client.call("query", args)["actors"]}

    assert ids(**{"class": "Rex_Character_BP_C"}) == {near.id, far.id}
    assert ids(**{"class": "Rex_Character_BP_C", "x": 0, "y": 0, "r": 500}) == {near.id}
    assert ids(id=far.id) == {far.id} and ids(id="1_2") == set()
    assert len(ids(limit=2)) == 2


def test_wall_near_and_counted_removal():
    """v0.22, the event-day commands."""
    mod = FakeMod(players=[77, 78])
    c = _client(mod)
    event = Owner(team=1300000555, tribe_name="Event")
    wall = "/Game/PrimalEarth/StructuresPlus/Structures/Walls_L/Stone/BP_LargeWall_Stone.BP_LargeWall_Stone_C"
    assert c.wall(wall, [(k * 300, 0, 600, 90) for k in range(45)], rows=5, step=1200, owner=event, health=1e9) == 225
    assert {s.position[2] for s in c.query(0, 0, 10, kind="structure")} == {600, 1800, 3000, 4200, 5400}
    assert c.destroy_count(x=0, y=0, r=10, kind="structure", team=event.team) == 5
    with pytest.raises(BridgeError, match="bad_class"):
        c.wall("/Game/X/Nope.Nope_C", [(0, 0, 0, 0)])

    mod.players[78]["pos"] = [9000.0, 0.0, 0.0]
    tame = c.spawn_dino(DinoSpec(RAPTOR, Transform.at(100, 0, 0), level=5, owner=Owner(team=1300000777, tribe_name="Foe")))
    wild = c.spawn_dino(DinoSpec(RAPTOR, Transform.at(200, 0, 0), level=5))
    seen = c.near(0, 0, 0, 3000)
    assert [p["id"] for p in seen["players"]] == [77] and [d["id"] for d in seen["dinos"]] == [tame.id]
    assert {d["id"] for d in c.near(0, 0, 0, 3000, kill=1500)["dinos"] if d["killed"]} == {tame.id, wild.id}
    assert c.near(0, 0, 0, 3000)["dinos"] == []


def test_structures_switch_on_and_off():
    mod = FakeMod()
    c = _client(mod)
    torch = c.spawn_structure(StructureSpec("/Game/PrimalEarth/Structures/StandingTorch.StandingTorch_C", HERE))
    c.structure(torch.id, on=True)
    assert mod.world[torch.id]["active"] is True


def _lines(client):
    """Every line the client sends from here on."""
    sent, send = [], client.transport.send
    client.transport.send = lambda line: (sent.append(line), send(line))[1]
    return sent


def test_every_line_fits_what_a_server_takes_over_rcon():
    from arkparse.bridge import ItemSpec
    assert len("ScriptCommand ") + wire.MAX_LINE <= 480          # longer, and a Nitrado server drops the connection
    mod = FakeMod(players=[77])
    client = _client(mod)
    client.hello()
    sent = _lines(client)
    giga = "/Game/PrimalEarth/Dinos/Giganotosaurus/Gigant_Character_BP.Gigant_Character_BP"
    spec = lambda k: DinoSpec(giga, Transform.at(-123456.78 + k, 234567.89, -14321.5), level=150,
                              owner=Owner(1300000001, 598918094, "Survivor", "Tribe of Survivor")).to_args()
    made = client.batch([("spawn", spec(k)) for k in range(3)])
    assert [m["level"] for m in made] == [150] * 3
    client.give(77, [ItemSpec(INGOT, 100 + k) for k in range(12)])
    stone = "/Game/PrimalEarth/StructuresPlus/Structures/Walls_L/Large_Wall/Stone/BP_LargeWall_Stone.BP_LargeWall_Stone"
    assert client.wall(stone, [(-300000 + 300 * k, -412345, -14000, 270) for k in range(50)], rows=5, step=1200,
                       owner=Owner(1999000002, tribe_name="Event"), health=1e9, tag="wall") == 250
    assert sent and max(map(len, sent)) <= wire.MAX_LINE


def test_no_two_clients_begin_their_ids_with_the_same():
    """The answers to earlier clients are still in the game log (AP-263)."""
    import re
    ids = {BridgeClient(FakeMod()).session for _ in range(1000)}
    assert len(ids) == 1000 and all(re.fullmatch("[0-9a-z]{6}", i) for i in ids)          # small letters: the mod's lists don't tell capitals apart


def test_an_answer_to_an_earlier_client_is_not_taken_for_ones_own():
    mod = FakeMod(players=[77])
    before, now = _client(mod), _client(mod)
    before.call("events", {"since": 0, "limit": 1}, check=False)                          # its line 1; the log keeps the answer
    mod._out += mod._done[f"{before.session}.1"]
    assert "limits" in now.call("hello") and "who_n" in now.late(f"{before.session}.1").data      # both were read, each stays what it is


def test_lines_still_fit_after_millions_of_commands():
    client = _client(FakeMod(players=[77], version="0.32"))
    client.hello()
    client._n = 9_000_000
    sent = _lines(client)
    client.give(77, [ItemSpec(INGOT, 100 + k) for k in range(40)])
    client.repair(77, items=[f"-{k}_-{k}" for k in range(1_900_000_000, 1_900_000_060)])
    for n in range(300, 460):                                                             # a batch of every length
        client.batch([("notify", {"player": 77, "msg": "x" * (n - 60)}), ("players", {})])
    assert wire.MAX_LINE - 2 <= max(map(len, sent)) <= wire.MAX_LINE


def test_a_spawn_too_long_for_one_line_gets_the_rest_afterwards():
    mod = FakeMod()
    client = _client(mod)
    client.hello()
    sent = _lines(client)
    stats = {s: 45 for s in ("HEALTH", "STAMINA", "OXYGEN", "FOOD", "WEIGHT", "MELEE_DAMAGE")}
    ref = client.spawn_dino(DinoSpec(RAPTOR, Transform.at(-123456.78, 234567.89, -14321.5), base_points=stats, tamed_points=stats,
                                     mutated_points={"HEALTH": 40}, owner=Owner(1300000001, 598918094, "Survivor", "Tribe of Survivor"),
                                     name="A rather long name, with spaces", colors=[12, 34, 56, 78, 90, 21], tag="t_long",
                                     gene_traits=["Robust[2]", "FrenziedMating[1]", "Vampiric[2]"]))
    assert [line.split()[2] for line in sent] == ["spawn", "dino"] and max(map(len, sent)) <= wire.MAX_LINE
    assert ref.raw["name"].startswith("A rather") and ref.raw["traits"][0] == "Robust[2]" and ref.raw["tamed_points"]["HEALTH"] == 45
    assert len(mod.world) == 1


def test_a_dino_field_the_mod_never_reads_is_named_and_not_sent():
    """Until 2026-12-22 these went out and were ignored without a word."""
    spec = DinoSpec("/Game/X/Dodo_Character_BP.Dodo_Character_BP", Transform.at(1, 2, 3), level=5,
                    mutations_male=3, mutations_female=0, boss=True, ground=Ground.SNAP)
    assert spec.live_unsupported() == ["boss", "ground"]
    assert spec.to_args()["mutm"] == "3" and not {"boss", "passive", "ground", "q"} & set(spec.to_args())
    assert Placer(LiveBackend(None)).check(spec) == {0: spec.live_unsupported()}
    with pytest.raises(Unsupported):
        BridgeClient(FakeMod()).spawn_dino(spec, strict=True)
    with pytest.warns(UserWarning, match=r"can't set \['boss', 'ground'\]"):
        BridgeClient(FakeMod()).spawn_dino(spec)


def test_what_the_mod_cannot_set_on_structures_and_items_is_told_once():
    client = BridgeClient(FakeMod())
    box = StructureSpec("/Game/X/Box.Box", Transform.at(0, 0, 0), pin=1234, ground=Ground.SNAP,
                        items=[ItemSpec("/Game/X/Sword.Sword", custom_name="Excalibur")])
    assert box.p1_unsupported() == ["pin", "ground", "items.custom_name"]
    with pytest.warns(UserWarning) as told:
        client.spawn_structure(box)
    assert [str(w.message) for w in told] == ["The live mod can't set ['pin', 'ground']: left out",
                                              "The live mod can't set ['custom_name'] of items: left out"]
    with pytest.raises(Unsupported):
        client.spawn_structure(box, strict=True)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        client.spawn_structure(StructureSpec("/Game/X/Box.Box", Transform.at(0, 0, 0), items=[ItemSpec("/Game/X/Sword.Sword")]))


def test_seen_events_stay_bounded_and_a_quick_repeat_is_still_dropped():
    """AP-78: every event line was kept to recognise repeats, so a busy evening of PvP hits only ever grew."""
    batches = []

    class Lines:
        def send(self, line):
            return None

        def read(self):
            return batches.pop(0) if batches else []

    c = BridgeClient(Lines())
    hits = [f'[AB] ev * pvp_hit {{"n":{i}}}' for i in range(c.SEEN_EVENTS * 2)]
    batches += [hits, hits[-10:]]                        # the last lines read a second time, right after
    got = [e.data["n"] for e in c.events()] + [e.data["n"] for e in c.events()]
    assert got == list(range(c.SEEN_EVENTS * 2))
    assert len(c._seen_events) == c.SEEN_EVENTS


def test_the_safe_holds_what_nobody_carries():
    from arkparse.bridge import ItemSpec
    mod = FakeMod(players=[1, 2], version="0.26")
    client = _client(mod)
    client.give(1, [ItemSpec(INGOT, quantity=80), ItemSpec(WOOD_ITEM, quantity=5)])
    ingot, wood = sorted(client.inventory(player=1), key=lambda i: -i["qty"])
    part, whole = client.safe_put(1, ingot["id"], 50), client.safe_put(1, wood["id"])
    assert (part["n"], whole["n"]) == (50, 5) and [i["qty"] for i in client.inventory(player=1)] == [30]
    for item, n, code in ((wood["id"], None, "no_item"), (ingot["id"], 31, "bad_amount"), (ingot["id"], 0, "bad_amount")):
        with pytest.raises(BridgeError) as e:
            client.safe_put(1, item, n)
        assert e.value.code == code
    assert [(r["key"], r["who"], r["n"]) for r in client.safe_list(page=1)["rows"]] == [(part["key"], 1, 50), (whole["key"], 1, 5)]
    mod.slot_limit["p2"] = 0
    with pytest.raises(BridgeError) as e:
        client.safe_give(2, part["key"])
    assert e.value.code == "full" and len(client.safe_list()["rows"]) == 2
    del mod.slot_limit["p2"]
    client.safe_give(2, part["key"])
    assert [i["qty"] for i in client.inventory(player=2)] == [50] and client.safe_list()["gone"] == {part["key"]: 2}
    with pytest.raises(BridgeError) as e:
        client.safe_give(2, part["key"])
    assert e.value.code == "no_key"
    back = _client(FakeMod(players=[1, 2], version="0.26", saved=mod.world_save())).safe_list()        # the world save holds it
    assert back == client.safe_list() and [r["key"] for r in back["rows"]] == [whole["key"]]


@pytest.mark.parametrize("when", [2, 3, 4])
def test_a_long_safe_asks_the_hand_overs_twice_and_still_sees_one_between_any_pages(when):
    """The key handed out has another put after it, so the number of rows says nothing."""
    from arkparse.bridge import ItemSpec
    mod = FakeMod(players=[1, 2], version="0.26")
    client = _client(mod)
    client.give(1, [ItemSpec(INGOT, quantity=100)])
    item = client.inventory(player=1)[0]["id"]
    keys = [client.safe_put(1, item, 10)["key"] for _ in range(8)]
    call, asked = client.call, []

    def meanwhile(verb, args=None, **more):
        asked.append(args)
        if len(asked) == when:
            call("safe", {"player": 2, "give": keys[0]})
            keys.append(call("safe", {"player": 1, "put": item, "n": 10})["key"])
        return call(verb, args, **more)
    client.call = meanwhile
    got = client.safe_list(page=2)
    assert [r["key"] for r in got["rows"]] == keys[1:] and got["gone"] == {keys[0]: 2}
    before = len(asked)
    assert client.safe_list(page=2) == got and [a["gone"] for a in asked[before:]] == [1, None, None, 1]


@pytest.mark.parametrize("had, got", [(0, [50]), (30, [80]), (290, [300, 40]), (300, [300, 50])])
def test_what_the_safe_gives_goes_onto_a_part_stack_first(had, got):
    from arkparse.bridge import ItemSpec
    mod = FakeMod(players=[1, 2], version="0.26")
    mod.stack_size = 300
    client = _client(mod)
    client.give(1, [ItemSpec(INGOT, quantity=50)])
    key = client.safe_put(1, client.inventory(player=1)[0]["id"])["key"]
    if had:
        client.give(2, [ItemSpec(INGOT, quantity=had)])
    client.safe_give(2, key)
    assert [i["qty"] for i in client.inventory(player=2)] == got and not client.safe_list()["rows"]


def test_the_safe_takes_nothing_that_spoils_and_no_implant():
    from arkparse.bridge import ItemSpec
    mod = FakeMod(players=[1], version="0.26")
    client = _client(mod)
    client.give(1, [ItemSpec(INGOT, quantity=5)])
    item = mod.players[1]["items"][0]
    for change in ({"spoils": True}, {"class": "PrimalItem_StartingNote_C", "spoils": False}):
        item.update(change)
        with pytest.raises(BridgeError) as e:
            client.safe_put(1, item["id"])
        assert e.value.code == "spoils" and len(client.inventory(player=1)) == 1 and not mod.safe


def test_a_hand_over_between_two_pages_of_the_safe_hides_nothing():
    from arkparse.bridge import ItemSpec
    mod = FakeMod(players=[1, 2], version="0.26")
    client = _client(mod)
    client.give(1, [ItemSpec(INGOT, quantity=40)])
    keys = [client.safe_put(1, client.inventory(player=1)[0]["id"], 10)["key"] for _ in range(4)]
    call, asked = client.call, []

    def meanwhile(verb, args=None, **more):
        asked.append(verb)
        if len(asked) == 2:
            call("safe", {"player": 2, "give": keys[0]})
        return call(verb, args, **more)
    client.call = meanwhile
    got = client.safe_list(page=2)
    assert [r["key"] for r in got["rows"]] == keys[1:] and got["gone"] == {keys[0]: 2}


TURRET = "/Game/PrimalEarth/Structures/BuildingBases/StructureTurretBaseBP.StructureTurretBaseBP_C"
GENERATOR = "/Game/PrimalEarth/Structures/PowerGenerator.PowerGenerator_C"


def test_a_raid_gives_one_clear_series_of_events():
    """v0.29: the hits of one attacker on one structure as one line, all of them told before it breaks."""
    mod = FakeMod(players=[77, 78], version="0.29")
    client = _client(mod)
    a, b = _chests(client, 2)
    sub = client.watch(everywhere=True, team=60000, kind="structure", on=["damaged", "broken"], every=5)["sub"]
    for _ in range(3):
        mod.hit_structure(a, 100, by=77)
    mod.hit_structure(a, 50, by=78)
    client.structure(b, damage=10)
    assert [(e.name, e.data) for e in client.events() if e.sub == sub] == [("watching", {"n": 2})]
    mod.tick(6)
    got = [e.data for e in client.events() if e.sub == sub]
    assert [(r["id"], r["player"], r["hits"], r["amount"], r["health"]) for r in got] == [(a, 77, 3, 300, 700), (a, 78, 1, 50, 650), (b, None, 1, 10, 990)]
    mod.hit_structure(a, 600, by=77)
    mod.hit_structure(a, 600, by=78)                                   # more than it had left
    told = [(e.name, e.data["player"], e.data.get("amount")) for e in client.events() if e.sub == sub]
    assert told == [("damaged", 77, 600), ("damaged", 78, 50), ("broken", 78, None)]
    mod.tick(60)
    assert not [e for e in client.events() if e.sub == sub]


def test_a_standing_watch_finds_what_is_built_later_and_is_replaced_by_the_next():
    mod = FakeMod(players=[77], version="0.29")
    client = _client(mod)
    _chests(client, 1)
    other = client.spawn_structure(StructureSpec(BOX, Transform.at(0, 9000, 0), owner=Owner(70000))).id
    first = client.watch(everywhere=True, team=60000, kind="structure", on=["broken"], renew=60)["sub"]
    new = _chests(client, 1)[0]
    mod.tick(61)
    assert [e.data for e in client.events() if e.name == "watching"] == [{"n": 1}, {"n": 2}]
    second = client.watch(everywhere=True, team=60000, kind="structure", on=["broken"])
    assert second["replaced"] == first and second["pending"]
    mod.break_structure(new, by=77)
    mod.break_structure(other, by=77)
    assert [(e.sub, e.data["id"]) for e in client.events() if e.name == "broken"] == [(second["sub"], new)]
    assert client.unwatch(second["sub"]) == 1
    mod.tick(301)
    assert not [e for e in client.events() if e.sub != "*"] and not mod.watch_wide


def test_a_dead_tame_is_told_once_whatever_killed_it():
    mod = FakeMod(players=[77], version="0.29")
    client = _client(mod)

    def tame(team=60000):
        return client.spawn_dino(DinoSpec(RAPTOR, Transform.at(0, 0, 0), owner=Owner(team) if team else None)).id
    wild, mine, fell, eaten, away, hurt = tame(0), tame(), tame(), tame(), tame(), tame()
    client.track(["tame_death"])
    mod.kill_dino(wild, by=77)
    mod.kill_dino(mine, by=77)
    client.dino(fell, kill=True)
    mod.kill_dino(eaten, tame_team=0)
    client.destroy(id=away)
    for _ in range(2):
        client.dino(hurt, damage=1e6)
    got = [e.data for e in client.events() if e.name == "tame_death"]
    assert [(r["id"], r["cause"], r["player"]) for r in got] == [(mine, "player", 77), (fell, "env", None), (eaten, "wild", None), (hurt, "env", None)]
    assert got[0]["team"] == 60000 and got[0]["class"] == "Raptor_Character_BP_C"


def test_taking_fifty_of_eighty_leaves_thirty():
    from arkparse.bridge import ItemSpec
    mod = FakeMod(players=[1], version="0.29")
    mod.stack_size = 45
    client = _client(mod)
    client.give(1, [ItemSpec(INGOT, quantity=80)])
    items = mod.players[1]["items"]
    items.append({**items[0], "id": "9_9", "bp": True, "qty": 1})       # a blueprint of it is something else
    assert client.take(INGOT, 50, player=1) == 50
    assert sorted((i["bp"], i["qty"]) for i in items) == [(False, 30), (True, 1)]
    with pytest.raises(BridgeError) as e:
        client.take(INGOT, 31, player=1)
    assert (e.value.code, e.value.message) == ("short", "30") and sum(i["qty"] for i in items) == 31
    assert client.take(INGOT, 31, player=1, part=True) == 30
    assert client.take("9_9", 1, player=1) == 1 and items == []
    box = _chests(client, 1)[0]
    client.fill(box, [ItemSpec(INGOT, quantity=5)], kind="structure")
    assert client.take(INGOT, 5, structure=box) == 5
    for wrong in (dict(player=1, dino="D1"), {}):
        with pytest.raises(ValueError):
            client.take(INGOT, 1, **wrong)


def test_a_lost_answer_to_take_takes_once():
    from arkparse.bridge import ItemSpec
    mod = FakeMod(players=[1], version="0.29")
    client = _client(mod)
    client.give(1, [ItemSpec(INGOT, quantity=80)])
    mod.drop_first = 1
    assert client.take(INGOT, 50, player=1) == 50 and mod.players[1]["items"][0]["qty"] == 30


@pytest.mark.parametrize("bp", ["/Game/PrimalEarth/Structures/BuildingBases/StructureTurretBallistaBaseBP.StructureTurretBallistaBaseBP_C",
                                "/Game/PrimalEarth/Structures/StructureTurretPlant.StructureTurretPlant_C"])
def test_a_turret_that_needs_no_power_only_lacks_ammo(bp):
    mod = FakeMod(version="0.29")
    client = _client(mod)
    full, empty = (client.spawn_structure(StructureSpec(bp, Transform.at(x, 0, 0), owner=Owner(60000), tag="base")).id for x in (0, 300))
    mod.world[full]["items"] = [{"class": "PrimalItemAmmo_BallistaArrow_C", "qty": 3}]
    got = {r["id"]: r for r in client.state(area=(0, 0, 5000), team=60000)}
    assert (got[full]["ammo"], got[full]["ready"], got[empty]["ammo"], got[empty]["ready"]) == (3, True, 0, False)
    assert not any("powered" in r for r in got.values())


def test_a_base_says_whether_it_can_defend_itself():
    mod = FakeMod(version="0.29")
    client = _client(mod)

    def put(bp, x):
        return client.spawn_structure(StructureSpec(bp, Transform.at(x, 0, 0), owner=Owner(60000), tag="base")).id
    gen, *guns = put(GENERATOR, 0), *(put(TURRET, 300 * k) for k in range(1, 4))
    _chests(client, 1)
    for g in guns[:2]:
        client.link(gen, g)
    mod.world[guns[0]]["items"] = mod.world[guns[2]]["items"] = [{"class": "PrimalItemAmmo_AdvancedRifleBullet_C", "qty": 40}]

    def look():
        return {r["id"]: r for r in client.state(area=(0, 0, 5000), team=60000, page=2)}
    assert len(look()) == 4 and not any(r.get("powered") for r in look().values())
    mod.world[gen]["items"] = [{"class": "PrimalItemResource_Gasoline_C", "qty": 1}]
    client.structure(gen, on=True)
    got = look()
    assert got[gen]["on"] and got[gen]["fuel"]
    assert [(got[g]["powered"], got[g]["ammo"], got[g]["ready"]) for g in guns] == [(True, 40, True), (True, 0, False), (False, 40, False)]
    assert all((look()[g]["range"], look()[g]["targets"]) == (2, 1) for g in guns)             # a new turret, as in the game
    client.structure("base", by="tag", targets=5)                                                # the last of the game's list
    assert all(look()[g]["targets"] == 5 for g in guns)
    client.structure("base", by="tag", range_=0, targets=0)
    assert all((look()[g]["range"], look()[g]["targets"]) == (0, 0) for g in guns)
    for wrong in (dict(range=3), dict(range=1, targets=-1), dict(range=1, targets=6)):                                    # the game would take them, the mod doesn't
        with pytest.raises(BridgeError) as e:
            client.call("structure", {"tag": "base", **wrong})
        assert e.value.code == "bad_args"
    for wrong in (dict(range_=3), dict(targets=-1), dict(targets=6)):
        with pytest.raises(ValueError):
            client.structure("base", by="tag", **wrong)
    assert all((look()[g]["range"], look()[g]["targets"]) == (0, 0) for g in guns)


def test_an_older_mod_is_not_asked_what_it_would_ignore():
    client = _client(FakeMod(players=[1], version="0.28"))
    for ask in (lambda: client.watch(everywhere=True, kind="structure", on=["broken"]), lambda: client.watch("x", kind="structure", on=["damaged"]),
                lambda: client.track(["tame_death"]), lambda: client.track_config(log=["death", "tame_death"]), lambda: client.take(INGOT, 1, player=1),
                lambda: client.state("x"), lambda: client.structure("x", range_=1)):
        with pytest.raises(Unsupported):
            ask()


def _of(client, sub):
    return [(e.name, e.data.get("player"), e.data.get("why")) for e in client.events() if e.sub == sub]


def test_a_zone_tells_who_comes_and_goes():
    mod = FakeMod(players=[1, 2, 3], version="0.29")
    client = _client(mod)
    mod.players[2]["pos"] = [5000.0, 0.0, 0.0]
    mod.players[3]["pos"] = [0.0, 0.0, 9000.0]                          # above it
    got = client.zone("arena", (0, 0, 1000), height=(0, 500))
    assert got["inside"] == [1]
    mod.tick(1)
    assert _of(client, got["sub"]) == []                                 # who was there is no news
    mod.players[2]["pos"], mod.players[3]["pos"] = [100.0, 0.0, 0.0], [0.0, 0.0, 400.0]
    mod.tick(1)
    assert _of(client, got["sub"]) == [("enter", 2, None), ("enter", 3, None)]
    mod.players[1]["pos"] = [1001.0, 0.0, 0.0]
    mod.kill_player(2)
    mod.logout(3)
    mod.tick(1)
    assert _of(client, got["sub"]) == [("leave", 1, "moved"), ("leave", 2, "died"), ("leave", 3, "logout")]
    mod.respawn(2)
    mod.tick(1)
    assert _of(client, got["sub"]) == [("enter", 2, None)]
    assert client.zones()[0]["inside"] == [2] and client.zone_off("arena") == 1 and client.zones() == []


def test_a_zone_with_corners_and_its_rules():
    mod = FakeMod(players=[1, 2], version="0.29")
    client = _client(mod)
    old = mod.player_builds(1, BOX, (100, 100, 0))
    mod.tick(1)
    wild = client.spawn_dino(DinoSpec(RAPTOR, Transform.at(200, 200, 0))).id
    tame = client.spawn_dino(DinoSpec(RAPTOR, Transform.at(200, 200, 0), owner=Owner(60000))).id
    corners = [(0, 0), (4000, 0), (4000, 1000), (1000, 1000), (1000, 4000), (0, 4000)]       # an L
    sub = client.zone("L", corners=corners, no_building=True, no_wild=True, free=[1_300_000_002])["sub"]
    taken, outside, theirs = (mod.player_builds(p, BOX, at) for p, at in ((1, (3000, 500, 0)), (1, (3000, 3000, 0)), (2, (500, 3000, 0))))
    ours = client.spawn_structure(StructureSpec(BOX, Transform.at(500, 500, 0), owner=Owner(1_300_000_001))).id
    mod.tick(1)
    assert set(mod.world) == {old, tame, outside, theirs, ours} and wild not in mod.world
    built = [e.data for e in client.events() if e.name == "built"]
    assert [(e["id"], e["player"], e["zone"]) for e in built] == [(taken, 1, "L")]
    zone = client.zones()[0]
    assert (zone["sub"], zone["built"], zone["wild"]) == (sub, 1, 1)
    for wrong in (dict(), dict(area=(0, 0, 1), corners=corners), dict(corners=corners[:2])):
        with pytest.raises(ValueError):
            client.zone("x", **wrong)


def test_what_no_building_leaves_alone():
    mod = FakeMod(players=[1], version="0.29")
    client = _client(mod)
    client.zone("Z", (0, 0, 1000), no_building=True)
    mod.tick(1)
    raft = mod.player_builds(1, BOX, (5000, 0, 0))                       # built elsewhere, comes in later
    nobody, bag = (mod.player_builds(1, BOX, (0, 0, 0)) for _ in range(2))
    mod.world[nobody]["team"], mod.world[bag]["class"] = 0, "DeathItemCache_PlayerDeath_C"
    mod.tick(2)
    mod.world[raft]["pos"] = [0, 0, 0]
    mod.tick(2)
    client.config(enabled=False)
    meanwhile = mod.player_builds(1, BOX, (0, 0, 0))
    mod.tick(2)
    client.config(enabled=True)
    mod.tick(2)
    late = mod.player_builds(1, BOX, (0, 0, 0))
    mod.tick(2)
    assert set(mod.world) == {raft, nobody, bag, meanwhile}
    assert [e.data["id"] for e in client.events() if e.name == "built"] == [late]


def test_the_rules_of_zones_have_a_time_of_their_own():
    mod = FakeMod(players=[1], version="0.29")
    client = _client(mod)
    assert client.config()["zone_rules_s"] == 2
    sub = client.zone("Z", (0, 0, 1000), no_building=True, every=0.2)["sub"]
    mod.tick(0.5)                                                        # its first look
    box = mod.player_builds(1, BOX, (0, 0, 0))
    mod.players[1]["pos"] = [5000.0, 0.0, 0.0]
    mod.tick(1)
    assert _of(client, sub) == [("leave", 1, "moved")] and box in mod.world           # players go by `every`
    mod.tick(1)
    assert box not in mod.world and [e.name for e in client.events()] == ["built"]
    assert client.config(zone_rules_s=0.1)["zone_rules_s"] == 0.1        # kept as given, used as 0.5
    box = mod.player_builds(1, BOX, (0, 0, 0))
    mod.tick(0.3)
    assert box in mod.world
    mod.tick(0.3)
    assert box not in mod.world
    old = _client(FakeMod(version="0.28"))
    assert "zone_rules_s" not in old.config(zone_rules_s=5)


def test_pages_are_refused_in_a_batch_that_cannot_wait():
    client = _client(FakeMod(version="0.29"))
    page = ("query", {"page": 10})
    assert [r["n"] for r in client.batch([page, page])] == [0, 0]
    client.config(queue_ms=0)
    assert [r.code for r in client.batch([page, page])] == ["unsupported"] * 2 and client.call(*page)["n"] == 0


def test_orders_go_to_tames_only_and_all_or_nothing():
    mod = FakeMod(players=[1], version="0.29")
    client = _client(mod)
    wild = client.spawn_dino(DinoSpec(RAPTOR, Transform.at(0, 0, 0))).id
    a, b = (client.spawn_dino(DinoSpec(RAPTOR, Transform.at(0, 0, 0), owner=Owner(60000))).id for _ in range(2))
    assert client.order(area=(0, 0, 100), follow=1, stance="passive") == [{"id": i, "follow": 1, "stance": "passive", "attack": None} for i in (a, b)]
    assert client.order(a, stay=True, attack=wild) == [{"id": a, "follow": None, "stance": None, "attack": wild}]      # the game's "attack my target"
    assert client.order(a, stance="aggressive", attack=wild) == [{"id": a, "follow": None, "stance": "aggressive", "attack": wild}]
    assert client.order(b, attack=1)[0]["attack"] == "p1"
    c = client.spawn_dino(DinoSpec(RAPTOR, Transform.at(900, 0, 0), owner=Owner(60000))).id
    assert client.order(c, stay=True)[0]["stance"] is None                                  # a new tame has one without a name
    far = client.spawn_dino(DinoSpec(RAPTOR, Transform.at(20_000, 0, 0))).id                 # wild, over 150 m away; a tame may be anywhere
    away = client.spawn_dino(DinoSpec(RAPTOR, Transform.at(20_000, 0, 0), owner=Owner(60001))).id
    assert client.order(b, attack=away)[0]["attack"] == away
    for word in ("neutral", "flee", "aggressive"):
        assert client.order(a, stance=word)[0]["stance"] == word
    for wrong in (dict(target=wild, stay=True), dict(target=a, follow=9, stance="passive"), dict(target=a, attack="D9"), dict(target=a, stay=True, attack=far)):
        with pytest.raises(BridgeError) as e:
            client.order(**wrong)
        assert e.value.code == "not_found"
    assert mod.world[a]["order"] == {"follow": None, "stance": "aggressive", "attack": wild}


def test_the_game_drops_a_follow_order_for_another_tribe():
    mod = FakeMod(players=[1], version="0.29")
    client = _client(mod)
    own, other = (client.spawn_dino(DinoSpec(RAPTOR, Transform.at(0, 0, 0), owner=Owner(team))).id for team in (mod.players[1]["team"], 60000))
    assert [r["follow"] for r in client.order(area=(0, 0, 100), follow=1)] == [1, 1]
    mod.tick(7)
    assert [mod.world[i]["order"]["follow"] for i in (own, other)] == [1, None]


def test_a_search_in_pages_gives_each_once_while_dinos_come_and_go():
    mod = FakeMod(version="0.29")
    client = _client(mod)
    ids = [client.spawn_dino(DinoSpec(RAPTOR, Transform.at(k, 0, 0))).id for k in range(25)]
    got = []
    for ref in client.find(cls="Raptor_Character_BP_C", page=10):
        got.append(ref.id)
        if len(got) == 3:
            client.destroy(id=ids[0])
            client.destroy(id=ids[15])
            client.spawn_dino(DinoSpec(RAPTOR, Transform.at(0, 0, 0)))
    assert got == [i for i in ids if i != ids[15]]
    first = client.call("query", {"page": 10})
    mod.tick(61)
    with pytest.raises(BridgeError) as e:
        client.call("query", {"cursor": first["next"]})
    assert e.value.code == "expired"
    old = _client(FakeMod(version="0.28"))
    with pytest.raises(Unsupported):
        list(old.find())


class _Slow:
    """The mod writes the parts of a long answer one by one (0.29): `every` seconds between two, and none after `stops`."""
    def __init__(self, clock, n, every, stops=None):
        self.clock, self.n, self.every, self.stops, self.sent = clock, n, every, stops or n, []

    def send(self, line):
        self.sent.append(line)
        if len(self.sent) == 1:
            self.id, self.from_, self.told = line.split()[-2], self.clock.t, 0

    def read(self):
        due = min(self.stops, int((self.clock.t - self.from_) / self.every))
        text = 'ok {"rows":"' + "x" * (self.n * 10 - 14) + '"}'
        out = [f"[AB] {self.id} part {i + 1}/{self.n} {text[i * 10:(i + 1) * 10]}" for i in range(self.told, due)]
        self.told = due
        return out


def test_a_long_answer_may_take_longer_than_the_timeout_while_its_parts_come():
    clock = _Clock()
    slow = _Slow(clock, 40, 0.5)
    client = BridgeClient(slow, timeout=5, clock=clock.now, sleep=clock.sleep)
    assert len(client.call("players", check=False)["rows"]) == 386
    assert len(slow.sent) == 1 and clock.t >= 20            # not asked again


def test_half_a_long_answer_is_no_answer():
    clock = _Clock()
    client = BridgeClient(_Slow(clock, 40, 0.5, stops=20), timeout=5, clock=clock.now, sleep=clock.sleep)
    with pytest.raises(BridgeTimeout):
        client.call("players", check=False)
    assert clock.t < 25


def test_a_counter_the_mod_leaves_out_is_a_zero():
    """0.29 doesn't write zeros. A counter that went back to 0 (an older save) must not look like one that didn't change."""
    mod = FakeMod(players=[1], version="0.29")
    client = _client(mod)
    mod.stats["p1|kills_wild"] = 5.0
    row = client.players()[0]
    assert row["stats"]["kills_wild"] == 5 and list(row["stats"]) == TRACK_STATS and set(row["tribe_stats"].values()) == {0}
    mod.stats["p1|kills_wild"] = 0.0
    assert client.players()[0]["stats"]["kills_wild"] == 0 and client.get(1, kind="player")["stats"]["kills_wild"] == 0
    assert "stats" not in client.players(fields=["live"])[0]
    assert "kills_wild" not in mod._counters("p1", TRACK_STATS)


# -- mod v0.30: was this ever made? (AP-143) ----------------------------------------------------


def _rex(tag="shop_7", **kw):
    return DinoSpec("/Game/X/Rex.Rex", Transform.at(0, 0, 0), level=10, tag=tag, **kw)


def test_a_kept_tag_makes_one_dino_for_good():
    mod = FakeMod(version="0.30")
    client = _client(mod)
    client.hello()
    assert client.made("shop_7")["row"] is None
    ref = client.spawn_dino(_rex(), keep=True)
    again = client.spawn_dino(_rex(), keep=True)
    assert (again.id, again.existed, ref.existed, len(mod.world)) == (ref.id, True, False, 1)
    mod.world.pop(ref.id)                                 # into a cryopod, or dead: the row stays
    assert client.made("shop_7")["row"] == {"tag": "shop_7", "id": ref.id, "ts": int(mod.clock), "removed": None}
    assert client.spawn_dino(_rex(), keep=True).existed and not mod.world
    client.spawn_dino(_rex("other"))                      # without keep nothing is remembered
    assert client.made("other")["row"] is None


@pytest.mark.parametrize("how", ["destroy", "area", "dino"])
def test_what_the_bridge_took_back_reads_removed_and_its_tag_stays_used(how):
    mod = FakeMod(version="0.30")
    client = _client(mod)
    client.hello()
    ref = client.spawn_dino(_rex(), keep=True)
    mod.clock += 50
    {"destroy": lambda: client.destroy(tag="shop_7"), "area": lambda: client.destroy(x=0, y=0, r=500), "dino": lambda: client.dino(ref.id, destroy=True)}[how]()
    assert client.made("shop_7")["row"]["removed"] == int(mod.clock)
    assert client.spawn_dino(_rex(), keep=True).raw["removed"] and not mod.world


def test_killed_is_not_taken_back():
    mod = FakeMod(version="0.30")
    client = _client(mod)
    client.hello()
    client.dino(client.spawn_dino(_rex(), keep=True).id, kill=True)
    assert client.made("shop_7")["row"]["removed"] is None


def test_a_dino_that_is_there_already_can_be_registered():
    mod = FakeMod(version="0.30")
    client = _client(mod)
    client.hello()
    a, b = client.spawn_dino(_rex("x")).id, client.spawn_dino(_rex("y")).id
    row = client.keep_dino(a, "shop_7_old")
    mod.clock += 9
    assert client.keep_dino(a, "shop_7_old") == row and row["id"] == a
    for target, code in ((b, "exists"), ("D1", "exists")):
        with pytest.raises(BridgeError) as e:
            client.keep_dino(target, "shop_7_old")
        assert e.value.code == code
    with pytest.raises(BridgeError) as e:
        client.keep_dino("D1", "shop_8_old")
    assert e.value.code == "not_found" and client.made("shop_8_old")["row"] is None
    client.destroy(id=a)
    assert client.keep_dino(a, "shop_7_old")["removed"] == int(mod.clock)      # asked again after a lost answer


def test_the_list_goes_back_with_the_world_and_says_since_when_it_is_complete(monkeypatch):
    monkeypatch.setattr("arkparse.bridge.testing.MADE_CAP", 2)
    mod = FakeMod(version="0.30")
    client = _client(mod)
    client.hello()
    since = client.made("a")["since"]
    client.spawn_dino(_rex("a"), keep=True)
    saved = mod.world_save()
    client.spawn_dino(_rex("b"), keep=True)
    back = _client(FakeMod(version="0.30", saved=saved, clock=mod.clock + 500))
    assert back.made("a")["row"] and back.made("b") == {"row": None, "since": since, "now": int(mod.clock) + 500, "pending": False}
    mod.clock += 60
    client.spawn_dino(_rex("c"), keep=True)
    assert client.made("a") == {"row": None, "since": int(mod.clock) - 60, "now": int(mod.clock), "pending": False}      # dropped
    old = FakeMod(version="0.29").world_save()                                  # a world from before the list
    assert _client(FakeMod(version="0.30", saved=old, clock=mod.clock)).made("a")["since"] == int(mod.clock)


def test_a_batch_with_a_spawn_that_still_waits_reads_pending():
    mod = FakeMod(version="0.30")
    client = _client(mod)
    client.hello()
    mod.slow = {"batch": 3, "destroy": 3}
    mod.send("AB q1 batch cmds=" + wire.enc("destroy tag=x"))
    assert not client.made("t")["pending"]
    mod.send("AB q2 batch cmds=" + wire.enc("spawn kind=dino bp=/Game/X/Rex.Rex x=0 y=0 z=0"))
    assert client.made("t")["pending"]


def test_an_older_mod_is_not_asked_to_remember():
    mod = FakeMod(version="0.29")
    client = _client(mod)
    client.hello()
    for ask in (lambda: client.spawn_dino(_rex(), keep=True), lambda: client.made("a"), lambda: client.keep_dino("D1", "a")):
        with pytest.raises(Unsupported):
            ask()
    assert not mod.world
    with pytest.raises(ValueError):
        client.spawn_dino(_rex(None), keep=True)


def test_the_player_list_tells_the_clock_of_the_world_and_the_start():
    """After a crash the clock is that of the save that was loaded; after a stop that saved it goes on (AP-154)."""
    from arkparse.bridge.testing import FakeMod
    mod = FakeMod(players=[7])
    client = BridgeClient(mod, timeout=1, poll=0, sleep=lambda s: None)
    assert client.world_clock is None
    client.players(())
    assert client.world_clock == {"day": 1, "time": "Day 1, 12:00:00", "boot": mod.boot}
    saved = mod.world_save()
    mod.tick(3600 * 24 / 13)
    client.players()
    assert client.world_clock["day"] == 2 and client.world_clock["time"].startswith("Day 2, 1")
    back = FakeMod(players=[7], saved=saved)
    client = BridgeClient(back, timeout=1, poll=0, sleep=lambda s: None)
    client.players(())
    assert client.world_clock["time"] == "Day 1, 12:00:00" and client.world_clock["boot"] == back.boot != mod.boot


def test_only_what_a_player_can_part_with():
    """Engrams, the account's skins and worn things made a listing of 329 log lines for 19 items (mod 0.32: goods=1)."""
    for version, listed in (("0.31", 5), ("0.32", 1)):
        mod = FakeMod(version=version)
        mod.join(7, name="Ann")
        client = _client(mod)
        client.give(7, [ItemSpec(f"/Game/x/{c}.{c}_C") for c in ("PrimalItemResource_Wood", "PrimalItem_StartingNote", "PrimalItemSkin_Hat", "PrimalItemArmor_ClothShirt", "PrimalItemStructure_Torch")])
        mod.account_skins(7, "PrimalItemSkin_Hat_C")
        items = {i["class"]: i for i in mod.players[7]["items"]}
        items["PrimalItemArmor_ClothShirt_C"]["equipped"] = items["PrimalItemStructure_Torch_C"]["engram"] = True
        assert len(client.inventory(player=7)) == 5
        assert len(client.inventory(player=7, goods=True)) == listed


def test_an_unclaimed_dino_is_no_other_tribes():
    """Hit by its former owner it began a fight "with another tribe" (AP-179)."""
    for version, fights, kind in (("0.31", 1, "tame"), ("0.32", 0, "other")):
        mod = FakeMod(version=version)
        mod.join(7, name="Ann")
        mod._dealt(7, {"team": 2_000_000_000}, 50.0)
        mod.hit_player(7, 5.0, tame_team=2_000_000_000)
        assert mod._sget("p7", "fights") == fights and mod._sget("p7", f"dmg_dealt_{kind}") == 50.0
        mod._dealt(7, {"team": 1_500_000_000}, 50.0)      # a real other tribe's
        assert mod._sget("p7", "fights") == 1


def test_gear_lists_what_is_damaged_and_repairs_it():
    from arkparse.bridge import ItemSpec
    mod = FakeMod(players=[1], version="0.32")
    client = _client(mod)
    base = "/Game/PrimalEarth/CoreBlueprints/"
    client.give(1, [ItemSpec(f"{base}Items/Armor/Metal/PrimalItemArmor_Metal{n}.PrimalItemArmor_Metal{n}") for n in ("Shirt", "Pants", "Boots")] + [ItemSpec(INGOT, quantity=5)])
    shirt, pants, boots, ingots = mod.players[1]["items"]
    shirt.update(durability=0.0, equipped=True)
    pants["durability"] = ingots["durability"] = 40.0
    assert [(r["class"], r["dur"], r["max"], r["worn"]) for r in client.gear(1)] == [("PrimalItemArmor_MetalShirt_C", 0.0, 100.0, True), ("PrimalItemArmor_MetalPants_C", 40.0, 100.0, False)]
    assert client.repair(1)["repaired"] == 1 and [r["id"] for r in client.gear(1)] == [pants["id"]]
    boots["durability"] = 10.0
    assert client.repair(1, items=[pants["id"]])["repaired"] == 1 and [r["id"] for r in client.gear(1)] == [boots["id"]] and client.repair(1, items=[])["repaired"] == 0
    many = [pants["id"], "1_2"] + [f"{k}_{10**9}" for k in range(10**9, 10**9 + 40)] + [boots["id"]]      # more than fit in a line
    mod.sent.clear()
    assert client.repair(1, items=many)["repaired"] == 1 and len(mod.sent) > 1 and max(map(len, mod.sent)) <= wire.MAX_LINE
    boots["durability"] = 10.0
    assert client.repair(1, everything=True)["repaired"] == 1 and client.gear(1) == [] and client.repair(1, everything=True)["repaired"] == 0
    mod.players[1]["dead"] = True
    with pytest.raises(BridgeError) as e:
        client.gear(1)
    assert e.value.code == "not_found"


def test_a_players_numbers_are_read_and_changed():
    mod = FakeMod(players=[1], version="0.37")
    client = _client(mod)
    was = client.character(1)
    assert was["level"] == was["extra"] + 1 and len(was["points"]) == len(was["now"]) == len(was["max"]) == 12
    got = client.set_character(1, extra=60, points=[30, 10, 0, 0, 0, 0, 0, 5, 0, 0, 0, 0], xp=5000, engram_points=12, hexagons=700, now={"HEALTH": 9999, "FOOD": 40})
    assert (got["level"], got["spend"], got["xp"], got["now"][0], got["max"][0], got["now"][4]) == (61, 15, 5000, 400, 400, 40) and (mod.players[1]["engram_points"], got["hexagons"]) == (12, 700)
    assert client.character(1) == got and client.set_character(1, extra=60) == got                # nothing more the second time
    client.craft_points(1, True)
    with pytest.raises(BridgeError) as e:
        client.set_character(1, points=[1] + [0] * 11)
    assert e.value.code == "bad_args" and client.character(1)["craft"]
    with pytest.raises(ValueError):
        client.set_character(1, points=[1, 2])
    mod.players[1]["dead"] = True
    with pytest.raises(BridgeError) as e:
        client.set_character(1, now={"HEALTH": 1})
    assert e.value.code == "not_found"


def test_stat_points_go_into_crafting_and_back():
    mod = FakeMod(players=[1], version="0.32")
    client, mod.players[1]["points"] = _client(mod), [10, 0, 0, 0, 0, 0, 0, 5, 0, 0, 0, 2]
    on = client.craft_points(1, True)
    assert on["on"] and on["moved"] == 15 and on["points"] == [0] * 11 + [17] and on["max"][0] == 100
    assert client.craft_points(1, True) == on
    mod.players[1]["points"][1] = 3                                                    # spent while it was on
    off = client.craft_points(1, False)
    assert not off["on"] and off["points"] == [10, 3, 0, 0, 0, 0, 0, 5, 0, 0, 0, 2] and client.craft_points(1, False) == off
    client.craft_points(1, True)
    mod.players[1]["points"][:] = [4] + [0] * 11                                       # a mindwipe
    assert client.craft_points(1, False)["points"] == [4] + [0] * 11 and not client.stat_points(1)["on"]
    mod.players[1]["points"][0] = 255
    with pytest.raises(BridgeError) as e:
        client.craft_points(1, True)
    assert e.value.code == "too_many"


def test_the_crafting_switch_gives_back_what_it_cut_off_and_no_more():
    mod = FakeMod(players=[1], version="0.32")
    client, p = _client(mod), mod.players[1]
    p["points"], p["now"] = [50] + [0] * 11, [600.0] + [100.0] * 11
    client.craft_points(1, True)
    assert p["now"][0] == 100
    client.craft_points(1, False)
    assert p["now"][0] == 600
    p["now"][0] = 60.0
    client.craft_points(1, True)
    p["now"][0] += 40
    client.craft_points(1, False)
    assert p["now"][0] == 100


def test_crafting_points_after_a_death_are_the_games_own_again():
    """The new body has the old division back: nothing may be added to it, also when there was a lot in crafting already."""
    mod = FakeMod(players=[1], version="0.32")
    client, mod.players[1]["points"] = _client(mod), [10] + [0] * 10 + [20]
    assert client.craft_points(1, True)["points"][11] == 30
    mod.players[1]["points"][:] = [10] + [0] * 10 + [20]
    assert not client.stat_points(1)["on"] and client.craft_points(1, False)["points"] == [10] + [0] * 10 + [20]


def test_chibi_xp_moves_whole_and_never_grows():
    from arkparse.bridge import ItemSpec
    mod = FakeMod(players=[1], version="0.32")
    client = _client(mod)
    base = "/Game/PrimalEarth/CoreBlueprints/Items/Armor/Skin/ChibiDinos/PrimalItemSkin_ChibiDino_Rex"
    client.give(1, [ItemSpec(f"{base}.PrimalItemSkin_ChibiDino_Rex"), ItemSpec(f"{base}_Bone.PrimalItemSkin_ChibiDino_Rex_Bone"), ItemSpec(INGOT, quantity=5)])
    a, b = (c["id"] for c in client.chibis(1))
    ingots = next(i["id"] for i in mod.players[1]["items"] if "Metal" in i["class"])
    seen = lambda rows: [(c["level"], c["xp"]) for c in rows]
    assert seen(client.set_chibi_xp(1, a, 600_000)) == [(3, 600_000), (0, 0)]
    assert seen(client.move_chibi_xp(1, a, b)) == [(0, 0), (3, 600_000)] == seen(client.move_chibi_xp(1, a, b))
    client.set_chibi_xp(1, a, 2_000_000)
    assert seen(client.move_chibi_xp(1, a, b)) == [(3, 575_000), (5, 2_025_000)]
    for source, target, code in ((a, a, "bad_args"), (a, ingots, "no_item"), ("1_2", b, "no_item")):
        with pytest.raises(BridgeError) as e:
            client.move_chibi_xp(1, source, target)
        assert e.value.code == code


def test_a_player_has_one_chibi_of_their_own_and_never_two():
    from arkparse.bridge import ItemSpec
    mod = FakeMod(players=[1, 2], version="0.32")
    client, bag, other = _client(mod), mod.players[1]["items"], mod.players[2]["items"]
    base = "/Game/PrimalEarth/CoreBlueprints/Items/Armor/Skin/ChibiDinos/PrimalItemSkin_ChibiDino_Rex"
    client.give(1, [ItemSpec(f"{base}.PrimalItemSkin_ChibiDino_Rex"), ItemSpec(f"{base}_Bone.PrimalItemSkin_ChibiDino_Rex_Bone")])
    a, b = (c["id"] for c in client.chibis(1))

    def refused(code, fn, *args):
        with pytest.raises(BridgeError) as e:
            fn(*args)
        assert e.value.code == code

    refused("none_marked", client.bring_chibi, 1)
    refused("no_item", client.mark_chibi, 1, "1_2")
    assert client.my_chibi(1) is None and [c["mine"] for c in client.mark_chibi(1, a)["chibis"]] == [True, False]
    refused("with_you", client.bring_chibi, 1)
    client.set_chibi_xp(1, a, 600_000)
    old = next(i for i in bag if i["id"] == a)
    bag.remove(old), other.append(old)                       # to a friend, who may neither claim nor sell it
    refused("taken", client.mark_chibi, 2, a)
    refused("taken", client.safe_put, 2, a)
    client.set_chibi_xp(2, a, 700_000)                       # what it earns there counts
    back = client.bring_chibi(1)
    assert back["mine"]["xp"] == 700_000 and [(c["xp"], c["mine"]) for c in back["chibis"]] == [(0, False), (700_000, True)]
    assert client.chibis(2) == [] and client.chibis(1) == back["chibis"]
    new = back["chibis"][1]["id"]
    client.move_chibi_xp(1, new, b)                          # XP that left it doesn't come back with it
    bag[:] = [i for i in bag if i["id"] != new]
    assert [c["xp"] for c in client.bring_chibi(1)["chibis"]] == [700_000, 0]
    client.mark_chibi(1, b)
    client.safe_put(1, b)                                    # sold: it is the buyer's
    assert client.my_chibi(1) is None


def test_engrams_are_read_in_parts_and_unlocked_by_the_rules_or_forced():
    path = lambda n: f"/Game/x/PrimalItemStructure_{n}.PrimalItemStructure_{n}_C"
    name = lambda n: f"PrimalItemStructure_{n}_C"
    mod = FakeMod(players=[1], version="0.36")
    client = BridgeClient(mod, timeout=5, poll=0.01)
    mod.players[1]["engrams"] = [name(k) for k in range(450)]
    assert client.engrams(1) == [name(k) for k in range(450)]
    mod.players[1]["engrams"] = []
    mod.engram_levels = {name("Forge"): mod.players[1]["level"] + 1}
    assert client.engrams(1) == []
    got = client.unlock_engrams(1, [path("Campfire"), path("Forge"), "nonsense"])
    assert got == {"player": 1, "done": [name("Campfire")], "had": [], "refused": [name("Forge"), "nonsense"]}
    assert client.unlock_engrams(1, [path("Campfire")])["had"] == [name("Campfire")]
    assert client.unlock_engrams(1, [path("Forge")], force=True)["done"] == [name("Forge")]
    assert client.engrams(1) == [name("Campfire"), name("Forge")]
    many = [path(f"Thing{k}") for k in range(25)]      # more than one command holds
    assert len(client.unlock_engrams(1, many)["done"]) == 25 and len(client.engrams(1)) == 27


def test_engrams_are_taken_away():
    path = lambda n: f"/Game/PrimalEarth/CoreBlueprints/Items/Structures/Misc/PrimalItemStructure_{n}.PrimalItemStructure_{n}_C"
    name = lambda n: f"PrimalItemStructure_{n}_C"
    mod = FakeMod(players=[1], version="0.38")
    client = BridgeClient(mod, timeout=5, poll=0.01)
    mod.players[1]["engrams"] = [name(f"Thing{k}") for k in range(30)]
    got = client.drop_engrams(1, [path("Thing3"), path("Forge"), "nonsense"])
    assert got == {"player": 1, "taken": [name("Thing3")], "without": [name("Forge")], "refused": ["nonsense"], "left": 29}
    got = client.drop_engrams(1, [path(f"Thing{k}") for k in range(5, 30)])        # more than one command holds
    assert len(got["taken"]) == 25 and got["left"] == 4 and client.engrams(1) == [name(f"Thing{k}") for k in (0, 1, 2, 4)]
    with pytest.raises(Unsupported):
        BridgeClient(FakeMod(players=[1], version="0.37")).drop_engrams(1, [path("Forge")])


def test_engrams_are_hidden_for_the_whole_server():
    mod = FakeMod(players=[1], version="0.37")
    client = BridgeClient(mod)
    many = [f"Some_Engram_With_A_Long_Name_{k}" for k in range(90)]
    mod.engram_names = ["Campfire", "Forge", *many]
    assert client.hide_engrams(["EngramEntry_Campfire_C", "Forge", "Nonsense"]) == {"hidden": 2, "unknown": ["Nonsense"]}
    assert client.hidden_engrams() == mod.engrams_shown == ["Campfire", "Forge"] and client.engrams_now()["used"]
    assert client.hide_engrams(many) == {"hidden": 90, "unknown": []}       # several lines, and what was hidden before is back
    assert mod.engrams_shown == many
    assert client.hide_engrams([]) == {"hidden": 0, "unknown": []} and mod.engrams_shown == []
    with pytest.raises(Unsupported):
        BridgeClient(FakeMod(version="0.36")).hide_engrams(["Campfire"])


def test_a_list_of_hidden_engrams_counts_whole_or_not_at_all():
    mod = FakeMod(version="0.37")
    client = BridgeClient(mod, timeout=0.2)
    old, new = ([f"{word}_Engram_With_A_Long_Name_{k}" for k in range(90)] for word in ("Some", "Other"))
    assert client.engrams_now() == {"hidden": [], "used": False}
    mod.engram_names = [*old, *new]
    client.hide_engrams(["Nonsense"])                                         # nothing the mod knows: Game.ini's list stays
    assert not client.engrams_now()["used"]
    client.hide_engrams(old)
    ask, lines = client.call, []

    def third_is_lost(verb, args=None, **more):
        lines.append(dict(args))
        if len(lines) == 3:
            raise BridgeTimeout("No reply")
        return ask(verb, args, **more)
    client.call = third_is_lost
    with pytest.raises(BridgeTimeout):
        client.hide_engrams(new)
    client.call = ask
    assert client.hidden_engrams() == mod.engrams_shown == old
    assert client.hide_engrams(new)["hidden"] == 90 and mod.engrams_shown == new
    with pytest.raises(BridgeError, match="no_set"):
        client.call("engram", lines[1])                                       # its beginning is gone: another list came since
    with pytest.raises(BridgeError, match="bad_args"):
        client.call("engram", {"hide": old[0], "more": 1})
    assert mod.engrams_shown == new


def test_eggs_on_the_ground():
    mod = FakeMod(version="0.37")
    client = BridgeClient(mod)
    mod.eggs_laid = [{"pos": [100, 0, 0], "base": [3, 0, 2] + [0] * 9, "mutated": [2] + [0] * 11}, {"class": "PrimalItemConsumable_Egg_Rex_Fertilized_C", "pos": [9000, 0, 0], "team": 60001, "by": "Ann"}]
    assert [(e["level"], e["by"]) for e in client.eggs()] == [(8, ""), (1, "Ann")]
    assert len(client.eggs(area=(0, 0, 500))) == len(client.eggs(team=60001)) == len(client.eggs(cls=mod.eggs_laid[1]["class"])) == len(client.eggs(limit=1)) == len(client.eggs(wild=True)) == 1
    assert client.eggs(limit=1).total == 2 and client.eggs(wild=True)[0]["by"] == ""
    with pytest.raises(Unsupported):
        BridgeClient(FakeMod(version="0.36")).eggs()


def test_the_imprinter_is_a_name_and_an_account():
    mod = FakeMod(version="0.37")
    client = BridgeClient(mod)
    rex = client.spawn_dino(DinoSpec(Classes.dinos.rex, Transform.at(0, 0, 0), owner=Owner(60001), imprint_pct=100, imprinter_name="Ann", imprinter_id="0002abc"))
    assert client.get(rex.id, "dino")["imprinter_id"] == "0002abc" == client.breeding(rex.id)["imprinter_id"] and client.has("imprinter_id")
    client.dino(rex.id, imprinter_name="Bob", imprinter_id="0002def")
    client.dino(rex.id, imprinter_id="")
    assert client.breeding(rex.id)["imprinter_id"] == ""
    client.dino(rex.id, imprinter_id="0002def")
    assert (client.get(rex.id, "dino")["imprinter_name"], client.get(rex.id, "dino")["imprinter_id"]) == ("Bob", "0002def")
    with pytest.raises(Unsupported):
        BridgeClient(FakeMod(version="0.36")).spawn_dino(DinoSpec(Classes.dinos.rex, Transform.at(0, 0, 0), owner=Owner(60001), imprinter_id="0002abc"), strict=True)
    with pytest.raises(Unsupported):
        BridgeClient(FakeMod(version="0.36")).dino("1_2", imprinter_id="x")
