"""Answers and events that come twice, late, in half or not at all, and what the client keeps of them (AP-147)."""
import json

import pytest

from arkparse.bridge import BridgeClient, BridgeError, BridgeTimeout, DinoSpec, ItemSpec, Owner, Transform, wire
from arkparse.bridge.testing import FakeMod


class Lines:
    """A server whose answers a test writes by hand: `answers` gets each line sent and gives the lines that come back."""

    def __init__(self, answers=lambda n, req_id: []):
        self.answers, self.sent, self.out = answers, [], []

    def send(self, line):
        self.sent.append(line)
        self.out += self.answers(len(self.sent), wire.parse_request(line)[0])

    def read(self):
        out, self.out = self.out, []
        return out


def _client(server, **kw):
    now = [0.0]

    def sleep(s):
        now[0] += s
    c = BridgeClient(server, clock=lambda: now[0], sleep=sleep, **kw)
    c.t = now
    return c


def _parts(req_id, data):
    lines = wire.reply_line(req_id, data)
    lines = lines if isinstance(lines, list) else [lines]
    if len(lines) == 1:                                  # cut as the mod does
        head = f"[AB] {req_id} "
        body = lines[0][len(head):]
        cut = [body[i:i + 700] for i in range(0, len(body), 700)]
        lines = [f"{head}part {i}/{len(cut)} {text}" for i, text in enumerate(cut, 1)]
    return lines


def _players(n, x):
    return {"players": [{"id": i, "name": f"Survivor {i}", "pos": [x, x, x], "note": "a" * 60} for i in range(n)]}


@pytest.mark.parametrize("lost", [0, 1, 2, 3, 4])
def test_a_read_that_is_asked_again_gives_the_second_answer_whole(lost):
    """A line of the first answer got lost. The second is another one (they walked on): the two must not be mixed."""
    def answers(n, req_id):
        lines = _parts(req_id, _players(24, x=1000 * n))
        assert len(lines) == 5
        return lines[:lost] + lines[lost + 1:] if n == 1 else lines
    c = _client(Lines(answers))
    assert c.call("players", check=False) == _players(24, x=2000)
    assert c._parts == {} and c._replies == {}


def test_parts_read_twice_are_one_answer():
    c = _client(Lines(lambda n, req_id: [line for part in _parts(req_id, _players(24, x=5)) for line in (part, part)]))
    assert c.call("players", check=False) == _players(24, x=5)


def test_nothing_is_kept_of_an_answer_that_comes_twice():
    """The server was slow: asked twice, it answers twice, the second time when the call has long returned."""
    late = []

    def answers(n, req_id):
        lines = _parts(req_id, _players(24, x=n))
        if n % 2:                                       # the first answer is on its way until the line is sent again
            late.extend(lines)
            return []
        first = late[:]
        late[:] = lines
        return first
    server = Lines(answers)
    c = _client(server)
    for _ in range(5):
        assert c.call("players", check=False)
        server.out += late
        late.clear()
        list(c.events())
    assert c._replies == {} and c._parts == {} and c._working == {}


def _in_a_row(others, own):
    """The mod is writing `others` part lines of another long answer, one a read, and gives this client's answer after them (or never)."""
    server = Lines()
    row = [f"[AB] other.1 part {i}/{others} {'x' * 700}" for i in range(1, others + 1)]
    server.answers = lambda n, req_id: (row.extend(_parts(req_id, _players(24, x=n))) if own else None) or []
    server.read = lambda: [row.pop(0)] if row else []
    return server


def test_a_read_waits_its_turn_behind_other_long_answers():
    """AP-296: asked again, it stood in the mod's row twice and everybody behind it waited longer."""
    server = _in_a_row(others=40, own=True)
    c = _client(server, timeout=5, poll=1)
    assert c.call("query", check=False) == _players(24, x=1) and len(server.sent) == 1 and c.t[0] > 40


def test_a_read_that_got_lost_behind_other_answers_is_still_asked_again():
    server = _in_a_row(others=500, own=False)
    c = _client(server, timeout=5, poll=1)
    with pytest.raises(BridgeTimeout):
        c.call("query", check=False)
    assert len(server.sent) == 2 and c.IN_ROW < c.t[0] < c.IN_ROW + 20


def test_an_acting_command_doesnt_wait_for_others_answers():
    """Its short answer passes the long ones: no answer means that something is wrong."""
    server = _in_a_row(others=500, own=False)
    c = _client(server, timeout=5, poll=1, retries=0)
    with pytest.raises(BridgeTimeout):
        c.call("tp", check=False)
    assert c.t[0] < 10


def test_a_late_answer_is_still_there_and_only_so_many_are_kept():
    server = Lines()
    c = _client(server, retries=0, timeout=1)
    ids = []
    for _ in range(c.KEEP_LATE + 50):
        with pytest.raises(BridgeTimeout) as e:
            c.call("players", check=False)
        ids.append(e.value.req_id)
    server.out += [wire.reply_line(i, {"players": []}) for i in ids]
    list(c.events())
    assert len(c._replies) == c.KEEP_LATE
    assert c.late(ids[0]) is None and c.late(ids[-1]).data == {"players": []}


def test_a_batch_nobody_waits_for_leaves_nothing():
    """`wait=False`, as the maze says "up you go": answers in one line, in parts and `working` lines are dropped alike."""
    server = Lines()
    c = _client(server)
    c.hello = lambda: None
    c.info = type("I", (), {"verbs": ["batch"], "deny": [], "raw": {"queue": True}})()
    for _ in range(20):
        c.batch([("near", {"x": 1}), ("tp", {"player": 1})], wait=False)
        req_id = wire.parse_request(server.sent[-1])[0]
        server.out += [wire.event_line("*", "working", {"id": req_id, "all": 3}), *_parts(f"{req_id}.1", _players(24, x=1)),
                       wire.reply_line(f"{req_id}.2", {"moved": True}), wire.reply_line(req_id, {"n": 2})]
        list(c.events())
    assert c._replies == {} and c._parts == {} and c._working == {} and len(c._unheard) <= c.KEEP_LATE


def test_every_server_start_is_told():
    """The boot line says nothing but the version, so it is the same after each start."""
    server = Lines()
    c = _client(server)
    boot = '[AB] ev * boot {"proto":1,"mod":"0.27.0"}'
    server.out = [f"2026-12-24 06:00:03 {boot}"] * 2                # read twice: one start
    assert len(list(c.events())) == 1
    server.out = [f"2026-12-25 06:00:04 {boot}"]
    assert [e.name for e in c.events()] == ["boot"]


def test_events_nobody_asks_for_do_not_pile_up():
    server = Lines()
    c = _client(server)
    server.out = [f'[AB] ev * pvp_hit {{"n":{i}}}' for i in range(c.KEEP_EVENTS + 500)]
    server.answers = lambda n, req_id: [wire.reply_line(req_id, {"players": []})]
    c.call("players", check=False)
    assert len(c._events) == c.KEEP_EVENTS
    assert [e.data["n"] for e in c.events()][-1] == c.KEEP_EVENTS + 499        # the newest stay


def test_a_batch_keeps_what_its_parts_said():
    """One command that the mod can't do is an error in its place; a line without an answer still tells what the lines before it did."""
    long = "x" * 300
    mod = FakeMod(players=[1])
    c = _client(mod, retries=0, timeout=1)
    c.hello()
    got = c.batch([("notify", {"player": 1, "text": long}), ("structure", {"id": "s1", "pin": 1, "text": long}), ("notify", {"player": 1, "text": long})])
    assert got[0] == {"sent": 1} and isinstance(got[1], BridgeError) and got[1].code == "unsupported" and got[2] == {"sent": 1}

    send = mod.send
    mod.send = lambda line: None if len(mod.players[1]["notes"]) == 3 else send(line)
    with pytest.raises(BridgeTimeout) as e:
        c.batch([("notify", {"player": 1, "text": long}), ("notify", {"player": 1, "text": long})])
    assert e.value.partly == [{"sent": 1}]


def test_no_records_about_players():
    """0.34, records=0 (AP-279): no counters, no path, empty rows in the event list; the numbers of the events go on."""
    def run(records):
        mod = FakeMod(version="0.34")
        for pid in (1, 2):
            mod.join(pid)
        c = _client(mod)
        assert c.track_config()["cfg"]["records"] == 1
        c.reset_stats()
        assert c.track_config(records=records)["cfg"]["records"] == records
        was, rows = c.stored_events()["seq"], len(c.history()["rows"])
        for _ in range(8):
            mod.tick(5)
        mod.hit_player(1, 20, by=2)
        mod.hit_player(1, 1000, by=2)
        mod.tick(5)
        got = c.stored_events(since=was)
        return c.stats()["stats"], len(c.history()["rows"]) - rows, got["seq"] - was, got["rows"]

    stats, rows, n, events = run(1)
    assert stats["p2"]["dmg_dealt_player"] > 0 and rows > 0 and "damage" in [e.kind for e in events]
    stats, rows, n_off, events = run(0)
    assert not any(v for s in stats.values() for v in s.values()) and rows == 0 and n_off == n
    assert all((e.kind, e.by, e.to, e.by_tribe, e.to_tribe, e.pos, e.amount) == ("", None, None, 0, 0, None, 0) for e in events)


def test_no_names_or_places_of_death_without_records_and_forget():
    """0.34: records=0 keeps no names and places of death either; forget=1 takes away what was kept before."""
    mod = FakeMod(version="0.34")
    c = _client(mod)
    mod.join(1), mod.join(2), mod.tick(30)
    mod.kill_player(1, by=2)
    seq = c.stored_events()["seq"]
    assert mod.names and mod.death_log and mod.stats and len(mod.ev["who"]) > 1 and c.history()["rows"]
    c.track_config(records=0)
    assert mod.names and mod.death_log                      # only from now on
    c.track_config(forget=True)
    assert not (mod.names or mod.death_log or mod.stats or c.history()["rows"]) and len(mod.ev["who"]) == 1
    got = c.stored_events()
    assert got["seq"] == seq and len(got["rows"]) == seq and all(e.kind == "" and e.by is None and e.to is None for e in got["rows"])
    mod.join(3), mod.tick(30), mod.kill_player(3, by=2)
    assert not (mod.names or mod.death_log or mod.stats) and len(mod.ev["who"]) == 1


def test_an_event_after_a_forget_is_given_to_the_right_player():
    """0.34: also in a client that didn't send the forget, though its table is as long as before; and who is online has a name again."""
    mod = FakeMod(version="0.34")
    c, other = _client(mod), _client(mod)
    mod.join(501, name="Anna")
    assert {w.key: w.name for w in c.stored_who()}["p501"] == "Anna"
    c.stored_events()
    other.track_config(forget=True)
    assert {w.key: w.name for w in other.stored_who(fresh=True)}["p501"] == "Anna"
    mod.leave(501) if hasattr(mod, "leave") else None
    was = c.stored_events()["seq"]
    mod.join(777, name="Bert")
    assert [e.by for e in c.stored_events(since=was)["rows"] if e.kind == "login"] == [777]


def test_records_setting_needs_034():
    from arkparse.bridge import Unsupported
    c = _client(FakeMod(version="0.33"))
    assert "records" not in c.track_config()["cfg"]
    with pytest.raises(Unsupported):
        c.track_config(records=0)
    with pytest.raises(Unsupported):
        c.track_config(forget=True)

@pytest.mark.parametrize("version", ["0.34", "0.35"])
def test_a_dino_the_game_does_not_tame(version):
    mod = FakeMod(players=[1], version=version)
    mod.untameable.add("Raptor_Character_BP_C")
    c = BridgeClient(mod, timeout=5, poll=0.01)
    spec = lambda **k: DinoSpec("/Game/PrimalEarth/Dinos/Raptor/Raptor_Character_BP.Raptor_Character_BP_C", Transform.at(0, 0, 0), level=1, **k)
    owned = spec(owner=Owner(team=1300000001))
    if version == "0.34":                     # it stood there wild, and a cryopod swallowed it
        ref = c.spawn_dino(owned)
        assert ref.raw["tamed"] is False
        c.cryo(ref.id, player=1)
        assert not mod.world and "dino" not in mod.players[1]["items"][-1]
        return
    with pytest.raises(BridgeError) as e:
        c.spawn_dino(owned)
    assert e.value.code == "not_tamed" and not mod.world
    wild = c.spawn_dino(spec())
    n = len(mod.players[1]["items"])
    with pytest.raises(BridgeError) as e:
        c.cryo(wild.id, player=1)
    assert e.value.code == "not_tamed" and wild.id in mod.world and len(mod.players[1]["items"]) == n


def test_a_dino_that_gets_no_pod_doesnt_stay_behind():
    """It was only made for the pod: refused, it goes again (AP-324)."""
    mod = FakeMod(players=[1], version="0.35")
    c = BridgeClient(mod, timeout=5, poll=0.01)
    pod = lambda owner: ItemSpec("pod", cryopod=DinoSpec("/Game/PrimalEarth/Dinos/Raptor/Raptor_Character_BP.Raptor_Character_BP_C", Transform.at(0, 0, 0), level=5, owner=owner))
    with pytest.raises(ValueError):
        c.give(1, [pod(None)])                      # nothing is sent
    with pytest.raises(BridgeError) as e:
        c.give(1, [pod(Owner(1))])                  # no team of a player: it stays wild
    assert e.value.code == "not_tamed" and not mod.world and not mod.players[1]["items"]
    assert c.give(1, [pod(Owner(60000))])["added"] == 1 and not mod.world and "dino" in mod.players[1]["items"][-1]


def test_why_there_is_no_pod_counts_more_than_the_dino_that_stayed(monkeypatch):
    c = BridgeClient(FakeMod(players=[1], version="0.35"), timeout=5, poll=0.01)

    def gone(**kw):
        raise BridgeTimeout("destroy", "no answer")
    monkeypatch.setattr(c, "destroy", gone)
    with pytest.raises(BridgeError) as e:
        c.give(1, [ItemSpec("pod", cryopod=DinoSpec("/Game/PrimalEarth/Dinos/Raptor/Raptor_Character_BP.Raptor_Character_BP_C", Transform.at(0, 0, 0), level=5, owner=Owner(1)))])
    assert e.value.code == "not_tamed"


@pytest.mark.parametrize("path", ["Resources/PrimalItemResource_MetalIngot", "Items/Armor/Metal/PrimalItemArmor_MetalHelmet"])
def test_none_of_an_item_is_a_failure(path):
    mod = FakeMod(players=[1], version="0.35")
    name = path.rsplit("/", 1)[-1]
    got = BridgeClient(mod, timeout=5, poll=0.01).call("give", {"player": 1, "items": f"/Game/PrimalEarth/CoreBlueprints/{path}.{name}_C,0,0,0,0,"})["targets"][0]
    assert got["added"] == 0 and name in got["failed"] and not mod.players[1]["items"]


def test_no_pod_for_a_dead_player():
    mod = FakeMod(players=[1], version="0.35")
    c = BridgeClient(mod, timeout=5, poll=0.01)
    rex = c.spawn_dino(DinoSpec("/Game/PrimalEarth/Dinos/Rex/Rex_Character_BP.Rex_Character_BP_C", Transform.at(0, 0, 0), level=5, owner=Owner(60000)))
    mod.players[1]["dead"] = True
    with pytest.raises(BridgeError) as e:
        c.cryo(rex.id, player=1)
    assert e.value.code == "no_inventory" and rex.id in mod.world


@pytest.mark.parametrize("version, short", [("0.34", False), ("0.35", True)])
def test_short_rows(version, short):
    mod = FakeMod(players=[1], version=version)
    c = BridgeClient(mod, timeout=5, poll=0.01)
    for i in range(5):
        c.spawn_dino(DinoSpec("/Game/PrimalEarth/Dinos/Raptor/Raptor_Character_BP.Raptor_Character_BP_C", Transform.at(i, 0, 0), level=5))
    for rows in (list(c.find(page=2, short=True)), c.query(0, 0, 100, short=True)):
        assert len(rows) == 5 and all(("level" not in r.raw) == short and r.cls and r.position for r in rows)
    assert all("level" in r.raw for r in c.find(page=2))
