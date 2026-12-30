import pytest

from arkparse.bridge import log_events, wire
from arkparse.shop import ShopClient, ShopError
from arkparse.shop.testing import FakeShop


def _client(fake):
    return ShopClient(fake, timeout=1, poll=0, sleep=lambda s: None)


def test_shop_lines_are_not_bridge_lines():
    line = wire.event_line("*", "order", {"player": 7}, "SH")
    assert wire.parse_line(line) is None and wire.parse_line(line, "SH").name == "order"
    assert log_events([line]) == []                   # the bridge's hook helper ignores shop lines


def test_the_sign_of_life_is_sent_and_not_answered():
    fake = FakeShop(players=[7])
    c = _client(fake)
    assert c.supports("alive")
    c.alive()
    assert fake.beats == 1 and fake.read() == []


def test_thin_mod_order_cache_and_outcome():
    fake = FakeShop(players=[7])
    c = _client(fake)
    oid = c.order(7, "item", key="resource|/Game/X.X_C", stacks=2)
    orders = [e for e in c.events() if e.name == "order"]
    assert orders and orders[0].data["order"] == oid and orders[0].data["stacks"] == "2"
    assert c.outcome(oid) is None
    c.push_state(7, points=120, locked=0)
    c.reject(oid, "insufficient", "costs 300")
    assert c.cached_state(7) == {"points": "120", "locked": "0"}              # the mod keeps everything as text
    assert c.outcome(oid) == {"order": oid, "done": False, "reason": "insufficient", "msg": "costs 300"}
    ends = [e.data for e in c.events() if e.name == "order_result"]
    assert [(e["order"], e["done"], e["reason"]) for e in ends] == [(oid, False, "insufficient")] and "ts" in ends[0]


def test_the_fake_answers_as_the_mod_does():
    """As tools/shop_mod/build_shop.py of the workbench builds it (0.13.0)."""
    fake = FakeShop(players=[7])
    c = _client(fake)
    for verb, args, text in (("state", {"points": 1}, "need player"), ("open", {}, "need player (a number)"), ("open", {"player": "Bob"}, "need player (a number)"), ("done", {}, "need order"), ("reject", {"reason": "x"}, "need order"),
                             ("order", {"player": 7}, "need player (a number) and what"), ("order", {"player": "Bob", "what": "kit"}, "need player (a number) and what")):
        with pytest.raises(ShopError) as e:
            c.call(verb, args)
        assert e.value.code == "bad_args" and text in str(e.value)
    oid = c.order(7, "item", order="o1-1", bp=True)                # an order number of the caller's own is ignored
    event, = [e.data for e in c.events() if e.name == "order"]
    assert event["order"] == oid != "o1-1" and event["bp"] == "1" and event["player"] == 7
    assert c.call("state", {"player": 7, "points": 5}) == {"player": "7", "cached": {"points": "5"}}
    c.push_state("cat_kit_1", rows="x" * 300, more="y" * 50)
    for n in range(301):
        c.done(f"o9-{n}")
    assert c.outcome("o9-0") is None and c.outcome("o9-1") == {"order": "o9-1", "done": True, "reason": "", "msg": ""}


def test_a_page_nobody_needs_is_thrown_away():
    c = _client(FakeShop(players=[7]))
    c.push_state("g_ask:rex_1", rows="q~rex;", of=1, ver=3)
    assert c.cached_state("g_ask:rex_1")["rows"] == "q~rex;"
    assert c.push_state("g_ask:rex_1", gone=1) == {"gone": "g_ask:rex_1"} and c.cached_state("g_ask:rex_1") == {}


def test_a_long_answer_comes_in_parts():
    fake = FakeShop()
    fake.cache["cat"] = {"rows": "a" * 1500}
    fake.send(wire.request("", "x1", "cache", {"player": "cat"}, "SH").strip())
    lines = fake.read()
    assert len(lines) == 3 and lines[0].startswith("[SH] x1 part 1/3 ok {")
    assert _client(fake).cached_state("cat") == {"rows": "a" * 1500}
