"""The bridge's events in the world save (v0.24): packed rows, the live form of a stored event, and what a restart keeps."""
from arkparse.bridge import BridgeClient, evstore
from arkparse.bridge.testing import FakeMod

A, V = 7, 9


def _client(mod):
    t = [0.0]
    return BridgeClient(mod, timeout=1, clock=lambda: t[0], sleep=lambda s: t.__setitem__(0, t[0] + s))


def test_pack_and_unpack_keep_everything():
    who = {1: evstore.Who(1, "p7", "Ann"), 40000: evstore.Who(40000, "p9", "Bob"), 3: evstore.Who(3, "t1300000001"), 65535: evstore.Who(65535, "t51000")}
    row = evstore.pack(12, 1_800_000_000, "death", 1, 40000, 3, 65535, "structure", True, True, 105, 1023, [-912000.0, 1035200.0, 285199.0], 3600, 2)
    # the game's Blueprint ints are signed: a big number comes back below zero
    row = ",".join(str(int(v) - (1 << 32) if int(v) >= 1 << 31 else int(v)) for v in row.split(","))
    e = evstore.unpack(row, who, {2: "Turret_C"})
    assert (e.seq, e.kind, e.by, e.to, e.by_tribe, e.to_tribe) == (12, "death", 7, 9, 1300000001, 51000)
    assert (e.cause, e.friendly, e.afk, e.by_level, e.to_level, e.amount, e.cls) == ("structure", True, True, 105, 1023, 3600, "Turret_C")
    assert e.pos == (-912000.0, 1035200.0, 285200.0)
    row = evstore.pack(1, 1, "damage", 1, 40000, 0, 0, "player", False, False, 1, 1, [0, 0, 1e9], 5, 65535)
    assert max(map(int, row.split(",")[7:])) < 1 << 31               # the last number never gets a sign
    e = evstore.unpack(row, who, {})
    assert e.hits == 65535 and e.pos == (0.0, 0.0, 1638300.0)
    assert evstore.unpack(evstore.pack(1, 1, "boot", 0, 0, 0, 0, "env", False, False, 0, 0, None, 5, 0), who, {}).pos is None


def test_stored_events_say_what_the_log_said():
    mod = FakeMod(players=[A, V])
    client = _client(mod)
    mod.players[V]["pos"] = [100.0, 200.0, 26000.0]
    mod.hit_player(V, 40, by=A)
    mod.hit_player(V, 35, by=A)
    mod.kill_player(V, by=A)
    mod.knock_out(A)
    seen = [e for e in client.events() if "n" in e.data]
    rows = list(client.iter_stored_events(limit=2))
    assert [e.kind for e in rows] == ["boot", "login", "login", "damage", "death", "ko"]
    assert (rows[3].amount, rows[3].hits) == (75, 2)                 # two hits, one row
    assert rows[3].pos == (100.0, 200.0, 26000.0)                    # which grew without losing its height
    stored = {(name, d["n"]): d for e in rows for name, d in e.live()}
    for e in seen:                                                   # the same names, players and times
        d = stored[(e.name, e.data["n"])]
        for k in ("ts", "player", "attacker", "victim", "friendly", "cause", "sum", "life"):
            if k in e.data and not (k == "victim" and isinstance(d.get(k), dict)) and e.data.get("hits") != 1:
                assert d[k] == e.data[k], (e.name, k)
    assert {n for n, _ in stored} == {"session", "pvp_hit", "death", "kill", "ko"}


def test_a_restart_keeps_the_store_and_a_new_world_starts_empty():
    mod = FakeMod(players=[A], store={"Stats": {"p7|kills": 4.0}})
    assert mod._sget("p7", "kills") == 4                             # the counters of the older mod came along
    mod.kill_player(A)
    after = FakeMod(players=[A], store=mod.save(), saved=mod.world_save())
    assert after._sget("p7", "deaths") == 1 and after._sget("p7", "kills") == 4
    page = _client(after).stored_events()
    assert [e.kind for e in page["rows"]] == ["boot", "login", "death", "boot", "login"] and len(page["boots"]) == 2
    wiped = FakeMod(players=[A], store=after.save())
    assert wiped._sget("p7", "kills") == 0 and wiped._sget("p7", "deaths") == 0


def test_the_ring_forgets_the_oldest():
    mod = FakeMod(players=[A])
    client = _client(mod)
    client.call("events", {"cap": 1000})
    for _ in range(1500):
        mod._ev("ko", "", "p7")
    page = client.stored_events(limit=1000)
    assert page["seq"] == 1502 and page["oldest"] == 503 and page["rows"][0].seq == 503 and page["next"] == 1502


def test_tables_are_read_again_after_a_start():
    mod = FakeMod(players=[A])
    client = _client(mod)
    old = mod.world_save()
    mod.join(V, name="Vera")
    assert {w.key for w in client.stored_who()} >= {"p7", "p9"}
    back = FakeMod(players=[A], saved=old)                           # an older save: row numbers are used again
    back.join(11, name="Eve")
    client.transport = back
    names = [e.names.get(e.by) for e in client.iter_stored_events() if e.kind == "login"]
    assert names[-1] == "Eve"
