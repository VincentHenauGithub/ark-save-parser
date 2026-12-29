"""Tribe admins and the tribe log as data (AP-210). The lines have the shapes found in real saves, the names are made up."""
import json
from datetime import time
from pathlib import Path

import pytest

from arkparse import AsaSave
from arkparse.api import PlayerApi
from arkparse.tribe_log import TribeEvent, TribeLogEntry

SAVES = Path(__file__).parents[2] / "test_data"
E = TribeEvent


def _colored(text, color="1, 0, 0, 1"):
    return f'<RichColor Color="{color}">{text}</>'


@pytest.mark.parametrize("text, event, who, what", [
    ("Tribemember Ann - Lvl 5 was killed!", E.KILLED, None, "Ann - Lvl 5"),
    ("Tribemember Ann - Lvl 5 was killed by a Raptor - Lvl 30!", E.KILLED, "Raptor - Lvl 30", "Ann - Lvl 5"),
    ("Your Dot - Lvl 7 (Dodo) was killed by Bob - Lvl 9 (Tribe of Bob)!", E.KILLED, "Bob - Lvl 9 (Tribe of Bob)", "Dot - Lvl 7 (Dodo)"),
    ("Your Tribe killed Rexy - Lvl 9 (Rex) (Others)!", E.KILL, None, "Rexy - Lvl 9 (Rex) (Others)"),
    ("Dot - Lvl 7 (Dodo) starved to death!", E.STARVED, None, "Dot - Lvl 7 (Dodo)"),
    ("Ann's 'Dot - Lvl 7 (Dodo)' died in a Cryopod!", E.DIED_IN_CRYOPOD, "Ann", "Dot - Lvl 7 (Dodo)"),
    ("'s 'Dot - Lvl 7 (Dodo)' died in a Cryopod!", E.DIED_IN_CRYOPOD, None, "Dot - Lvl 7 (Dodo)"),
    ("Your Dot - Lvl 7 (Dodo) was ground up.", E.GROUND_UP, None, "Dot - Lvl 7 (Dodo)"),
    ("Bob - Lvl 9 destroyed your 'Stone Wall'!", E.DESTROYED, "Bob - Lvl 9", "Stone Wall"),
    ("Your 'Storage Box (Locked) ' was destroyed!", E.DESTROYED, None, "Storage Box (Locked)"),
    ("Your 'Stone Wall' was auto-decay destroyed!", E.DECAYED, None, "Stone Wall"),
    ("Your Raft at 10.5 20.1 has been auto-decay destroyed.", E.DECAYED, None, "Raft"),
    ("Ann demolished a 'Stone Wall'!", E.DEMOLISHED, "Ann", "Stone Wall"),
    ("Ann demolished a 'Stone Wall' at -10 20 -30 -1.5 2.5!", E.DEMOLISHED, "Ann", "Stone Wall"),
    ("Ann Tamed an Argentavis - Lvl 12 (Argentavis)!", E.TAMED, "Ann", "Argentavis - Lvl 12 (Argentavis)"),
    ("Your Tribe Tamed a Rex - Lvl 12 (Rex)!", E.TAMED, "Your Tribe", "Rex - Lvl 12 (Rex)"),
    ("Ann claimed 'Baby Rex - Lvl 12 (Rex)'!", E.CLAIMED, "Ann", "Baby Rex - Lvl 12 (Rex)"),
    ("Ann unclaimed 'Rex - Lvl 12 (Rex)'!", E.UNCLAIMED, "Ann", "Rex - Lvl 12 (Rex)"),
    ("Ann froze Dot - Lvl 7 (Dodo)", E.FROZE, "Ann", "Dot - Lvl 7 (Dodo)"),
    ("Ann was added to the Tribe!", E.JOINED, None, "Ann"),
    ("Ann with ID 12 was added to the Tribe by Bob with ID 34!", E.JOINED, "Bob", "Ann"),
    ("Ann with ID 12 was removed from the Tribe!", E.LEFT, None, "Ann"),
    # names that look like a part of a line
    ("Ann froze was killed by - Lvl 7 (Dodo)", E.FROZE, "Ann", "was killed by - Lvl 7 (Dodo)"),
    ("Tribemember X froze Y - Lvl 5 was killed!", E.KILLED, None, "X froze Y - Lvl 5"),
    ("Ann demolished a 'Bob Tamed a wall'!", E.DEMOLISHED, "Ann", "Bob Tamed a wall"),
    ("Ann claimed 'Ann froze - Lvl 3 (Rex)'!", E.CLAIMED, "Ann", "Ann froze - Lvl 3 (Rex)"),
    ("Your Bob claimed 'x' - Lvl 3 (Rex) was killed!", E.KILLED, None, "Bob claimed 'x' - Lvl 3 (Rex)"),
    # not recognised
    ("Tribe Friends was merged in by Ann!", None, None, None),
    ("Ann a été ajouté à la tribu !", None, None, None),
    ("", None, None, None),
])
def test_events(text, event, who, what):
    entry = TribeLogEntry.parse("Day 9, 23:04:08: " + _colored(text))
    assert (entry.event, entry.who, entry.what) == (event, who, what)
    assert (entry.day, entry.time, entry.text, entry.color) == (9, time(23, 4, 8), text, (1.0, 0.0, 0.0, 1.0))


@pytest.mark.parametrize("line", ["", "Hello", "Day x, 1:2:3: Hello", "Day 1, 99:00:00: Hello", '<RichColor Color="red">Hello</>'])
def test_a_line_of_another_shape_is_plain_text(line):
    entry = TribeLogEntry.parse(line)
    assert (entry.raw, entry.day, entry.time, entry.event, entry.color) == (line, None, None, None, None)
    assert "RichColor" not in entry.text


def test_colors_inside_a_line():
    entry = TribeLogEntry.parse("Day 1, 00:00:01: Tribe A was changed to " + _colored("B") + "!")
    assert (entry.text, entry.color) == ("Tribe A was changed to B!", None)
    assert str(entry) == "Day 1, 00:00:01: Tribe A was changed to B!"


@pytest.fixture(scope="module", params=["LostColony", "Valguero"])
def tribes(request):
    save = AsaSave(SAVES / "set_1" / f"{request.param}_WP" / f"{request.param}_WP.ark")
    yield request.param, PlayerApi(save, no_pawns=True).tribes
    save.close()


def test_tribes_of_a_real_save(tribes):
    name, tribes = tribes
    with_admins = [t for t in tribes if t.admin_ids]
    assert with_admins and all(set(t.admin_ids) <= set(t.member_ids) for t in with_admins)
    for tribe in tribes:
        assert all(tribe.tribe_id in alliance.member_ids for alliance in tribe.alliances)
        data = json.loads(tribe.to_json_str())
        assert data["TribeAdmins"] == tribe.admin_ids
        assert len(data["TribeRankGroups"]) == len(tribe.rank_groups)
    if name == "LostColony":
        ranked = [t for t in tribes if t.rank_groups]
        assert ranked and all(len(t.member_ranks) == len(t.member_ids) for t in ranked)
    else:
        assert any(t.alliances for t in tribes)


def test_log_of_a_real_save(tribes):
    entries = [e for t in tribes[1] for e in t.log]
    assert len(entries) == sum(len(t.tribe_log) for t in tribes[1])
    assert all(e.day is not None and "RichColor" not in e.text for e in entries)
    assert sum(e.event is not None for e in entries) > 0.95 * len(entries)
    assert all(e.what for e in entries if e.event is not None)
    red = (1.0, 0.0, 0.0, 1.0)      # the game's own mark for a loss
    assert all(e.color == red for e in entries if e.event in (E.KILLED, E.DESTROYED, E.DECAYED))


def test_search(tribes):
    tribe = max(tribes[1], key=lambda t: len(t.search_log(E.KILLED)))
    killed = tribe.search_log(E.KILLED)
    day = killed[len(killed) // 2].day
    recent = tribe.search_log(E.KILLED, since_day=day)
    assert recent == [e for e in tribe.log if e.event is E.KILLED and e.day >= day]
    assert tribe.search_log(text="WAS KILLED") and not tribe.search_log(text="no line says this")
