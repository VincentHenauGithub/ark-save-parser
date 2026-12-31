"""The `loot` command (mod 0.33): a loot table goes over in several lines and comes out the same."""
import pytest

from arkparse.bridge import BridgeClient, wire
from arkparse.bridge import loot as L
from arkparse.bridge.client import BridgeError, Unsupported
from arkparse.bridge.testing import FakeMod
from arkparse.config.loot.model import CrateLoot, ItemEntry, ItemSet
from arkparse.config.loot.repository import default_repository

REPO = default_repository()
DILO, DILO_CLASS = "/Game/PrimalEarth/Dinos/Dilo/Dilo_Character_BP", "DinoDropInventoryComponent_Carnivore_Small_Dilo_C"
WOOD, FLINT, PEARL, SHIRT = "PrimalItemResource_Wood_C", "PrimalItemResource_Flint_C", "PrimalItemResource_BlackPearl_C", "PrimalItemArmor_ChitinShirt_C"
FITS = lambda a: 22 + sum(len(k) + 2 + len(wire.enc(v)) for k, v in a.items()) <= wire.MAX_LINE


def rows(table):
    """What counts of a table, entry by entry, with an entry that may be a blueprint as the two the mod gets."""
    out = []
    for s in table.sets:
        if not any(e.items for e in s.entries):
            continue
        out.append(("set", s.weight, s.min_items, s.max_items, s.items_power, s.items_without_replacement))
        for e in s.entries:
            if not e.items:
                continue
            c = 1.0 if e.force_blueprint else e.blueprint_chance
            for bp, share in ((False, 1 - c), (True, c)):
                if share > 0:
                    out.append((bp, round(e.weight * share, 3), sorted((i.lower(), round(w, 3)) for i, w in zip(e.items, e.item_weights())), round(e.min_quantity, 3), round(e.max_quantity, 3),
                                round(e.quantity_power, 3), round(e.min_quality, 3), round(e.max_quality, 3), e.apply_quantity_to_single_item, round(float(e.extra.get("ChanceToActuallyGiveItem", 1)), 3)))
    return out


def test_every_table_of_the_game_that_can_go_comes_back_the_same():
    gone, refused = 0, []
    for s in REPO:
        try:
            sent = L.lines(s.loot, s.path.split(".")[0], FITS)
        except ValueError as e:
            refused.append(str(e))
            continue
        assert all(FITS(a) for a in sent)
        back = L.read(sent)
        assert (back.min_sets, back.max_sets) == (pytest.approx(s.loot.min_sets, abs=1e-4), pytest.approx(s.loot.max_sets, abs=1e-4))
        assert rows(back) == rows(s.loot), s.name
        gone += 1
    assert gone > 400 and all("can't set" in r for r in refused)


def test_a_table_goes_live_and_back():
    mod = FakeMod(version="0.33")
    b = BridgeClient(mod, timeout=2, poll=0.001)
    table = CrateLoot(DILO_CLASS, [ItemSet([ItemEntry([PEARL, WOOD, FLINT], [1, 1, 0.5], min_quantity=5, max_quantity=10), ItemEntry([SHIRT], blueprint_chance=0.25)])], append=True)
    got = b.set_loot(table)
    assert got["mark"] == L.mark(table)
    own, live = REPO.get(DILO_CLASS).loot, mod.loot_tables[got["class"]]["table"]
    assert len(live.sets) == len(own.sets) + 1 and live.max_sets == own.max_sets + 1       # it adds to the game's own
    assert [e.force_blueprint for e in live.sets[-1].entries] == [False, False, True]
    assert [e.weight for e in live.sets[-1].entries] == [1, 0.75, 0.25]
    assert b.set_bag_chance(DILO, 0.5)["value"] == 0.5
    assert [t["mark"] for t in b.loot()["tables"]] == [L.mark(table)] and len(b.loot()["chances"]) == 1
    assert b.reset_loot() == 2 and b.loot()["tables"] == b.loot()["chances"] == []


def test_what_cannot_go_is_said_before_anything_is_sent():
    mod = FakeMod(version="0.33")
    b = BridgeClient(mod, timeout=2, poll=0.001)
    with pytest.raises(ValueError, match="NoSuchThing"):
        b.set_loot(CrateLoot(DILO_CLASS, [ItemSet([ItemEntry(["PrimalItem_NoSuchThing_C"])])]))
    with pytest.raises(ValueError, match="ItemStatClampsMultiplier"):
        b.set_loot(CrateLoot(DILO_CLASS, [ItemSet([ItemEntry([WOOD], stat_clamps_multiplier=2.0)])]))
    with pytest.raises(ValueError, match="no path"):
        b.set_loot(CrateLoot("SupplyCrate_OfSomeMod_C", [ItemSet([ItemEntry([WOOD])])]))
    assert not getattr(mod, "loot_tables", {})
    path = "/Game/Mods/Some/SupplyCrate_OfSomeMod"
    assert b.set_loot(CrateLoot("SupplyCrate_OfSomeMod_C", [ItemSet([ItemEntry([WOOD])])]), path)["class"] == path + ".SupplyCrate_OfSomeMod_C"


def test_a_table_that_lost_a_line_changes_nothing():
    b = BridgeClient(FakeMod(version="0.33"), timeout=2, poll=0.001)
    sent = L.lines(REPO.get("SupplyCrate_Level03_C").loot, "/Game/X/SupplyCrate_Level03", FITS)
    for a in sent[:2] + sent[3:-1]:
        b.call("loot", a)
    with pytest.raises(BridgeError) as e:
        b.call("loot", sent[-1])
    assert e.value.code == "incomplete" and b.loot()["tables"] == []


def test_the_shared_sets_of_a_hexagon_crate():
    """Known by their path alone, and only by a mod from 0.38."""
    path = "/Game/Genesis/CoreBlueprints/LootSets/LootItemSets_LootCrate_lvl1"
    table = CrateLoot("LootItemSets_LootCrate_lvl1_C", [ItemSet([ItemEntry(["PrimalItemResource_BlackPearl_C"], min_quantity=7, max_quantity=7)])])
    old = FakeMod(version="0.37")
    with pytest.raises(Unsupported):
        BridgeClient(old, timeout=2, poll=0.001).set_loot(table, path=path)
    assert not old.__dict__.get("loot_tables")
    b = BridgeClient(FakeMod(version="0.38"), timeout=2, poll=0.001)
    b.set_loot(table, path=path)
    assert [(t["mark"], t["crate"]) for t in b.loot()["tables"]] == [(L.mark(table), False)]
    assert b.reset_loot(path) == 1 and not b.loot()["tables"]
