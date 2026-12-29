import pytest

from arkparse.config import gamedata
from arkparse.config.loot import CrateLoot, ItemEntry, ItemSet, parse_override
from arkparse.config.loot.repository import default_repository
from arkparse.config.loot.tools import (add_item, as_append, copy_to, remove_item, scale_quality, scale_quantity,
                                        set_blueprint_chance, simulate, validate)

from .fixtures import USER_CRATE


def crate():
    return CrateLoot("SupplyCrate_Test_C", min_sets=1, max_sets=1, sets_without_replacement=True, sets=[
        ItemSet(name="A", weight=3, min_items=1, max_items=1, items_without_replacement=True, entries=[
            ItemEntry(items=["Stone"], weight=1, min_quantity=10, max_quantity=10, min_quality=1, max_quality=2,
                      blueprint_chance=0.5),
            ItemEntry(items=["Wood", "Thatch"], weights=[1, 3], weight=1)]),
        ItemSet(name="B", weight=1, min_items=2, max_items=2, items_without_replacement=True,
                entries=[ItemEntry(items=["Metal"])]),
    ])


def test_simulator_matches_expected_odds():
    sim = simulate(crate(), n=20000, seed=3)
    rows = {r["item"]: r for r in sim.table()}
    # set A 75%, then Stone or (Wood/Thatch) 50/50, Thatch 3x Wood; set B 25% with 2 Metal rolls
    assert rows["Stone_C"]["chance"] == pytest.approx(0.375, abs=0.02)
    assert rows["Thatch_C"]["chance"] == pytest.approx(0.375 * 0.75, abs=0.02)
    assert rows["Metal_C"]["chance"] == pytest.approx(0.25, abs=0.02)
    # without replacement a one-entry set yields its entry once, even when it asks for 2 items
    assert rows["Metal_C"]["per_crate"] == pytest.approx(0.25, abs=0.02)
    assert rows["Stone_C"]["avg_quantity"] == 10
    assert rows["Stone_C"]["blueprint_share"] == pytest.approx(0.5, abs=0.03)
    assert sim.empty_crates == 0
    assert sim.to_dict()["sets"]["A"] == pytest.approx(0.75, abs=0.02)


def test_simulator_set_count_and_replacement():
    c = crate()
    c.min_sets = c.max_sets = 2
    sim = simulate(c, n=2000)
    assert sim.to_dict()["sets"] == {"A": 1.0, "B": 1.0}  # without replacement: both sets every time
    c.sets_without_replacement = False
    assert simulate(c, n=2000).to_dict()["sets"]["A"] > 1.2  # with replacement A can come twice


def test_operations_do_not_touch_the_input():
    c = crate()
    before = c.to_ini()
    q = scale_quality(c, 2)
    assert q.sets[0].entries[0].max_quality == 4 and c.to_ini() == before
    assert scale_quantity(c, 0.01).sets[0].entries[0].min_quantity == 1
    assert set_blueprint_chance(c, 0.1).sets[0].entries[0].blueprint_chance == 0.1
    assert set_blueprint_chance(c, 0.1).sets[0].entries[1].blueprint_chance == 0.0
    r = remove_item(c, "Wood")
    assert r.sets[0].entries[1].items == ["Thatch_C"] and r.sets[0].entries[1].weights == [3.0]
    assert [s.name for s in remove_item(c, "Metal").sets] == ["A"]
    a = add_item(c, "New", ["PrimalItemArmor_Ghillie"], min_quantity=1)
    assert a.sets[-1].name == "New" and a.sets[-1].entries[0].items == ["PrimalItemArmor_Ghillie_C"]
    ap = as_append(c)
    assert "bAppendItemSets=True" in ap.to_ini()
    assert [x.crate for x in copy_to(c, ["SupplyCrate_Level03", "SupplyCrate_Level15_C"])] == ["SupplyCrate_Level03_C", "SupplyCrate_Level15_C"]


def test_validator():
    assert [p.level for p in validate(parse_override(USER_CRATE))] == []
    c = crate()
    c.min_sets = 3
    c.sets[0].entries[0].weights = [1, 2]
    c.sets[0].name = "Has spaces is fine"
    msgs = [p.message for p in validate(c)]
    assert any("larger than MaxItemSets" in m for m in msgs)
    assert any("1 items but 2 weights" in m for m in msgs)
    assert not any("space" in m for m in msgs)
    assert any(p.level == "error" for p in validate(CrateLoot("X")))


def test_omitted_fields_take_the_game_defaults():
    c = parse_override('(SupplyCrateClassString="X_C",ItemSets=((ItemEntries=((ItemClassStrings=("A_C"))))))')
    e, s = c.sets[0].entries[0], c.sets[0]
    assert e.force_blueprint is True and (e.min_quantity, e.max_quantity) == (0, 1) and e.max_quality == 1
    assert s.items_without_replacement is False and c.sets_without_replacement is False
    assert (c.min_sets, c.max_sets) == (0, 0)


def test_repository():
    from arkparse.config.loot.repository import default_repository
    r = default_repository()
    assert len(r) > 300 and len(r.by_kind("dino_drop")) > 150
    lvl3 = r.get("SupplyCrate_Level03")
    assert (lvl3.loot.min_sets, lvl3.loot.max_sets, len(lvl3.loot.sets)) == (2, 3, 4)
    assert lvl3.loot.sets[0].source == "LootItemSet_SupplyDrop_Level03_ASA_C"
    assert any("11 items but 13 weights" in i for i in lvl3.issues)  # official data, flagged not fixed
    assert r.known_item("PrimalItem_WeaponSpear_C") and r.known_item("PrimalItem_NotAThing") is False
    o = lvl3.override()
    assert o.to_ini().startswith('ConfigOverrideSupplyCrateItems=(SupplyCrateClassString="SupplyCrate_Level03_C"')
    assert parse_override(o.to_ini()).to_ini() == o.to_ini()
    assert [p.level for p in validate(o, r)] == ["warning"]
    sim = simulate(o, 2000)
    assert 3 < sim.items_per_crate < 9 and sim.empty_crates == 0
    assert r.sources_with_item("PrimalItem_WeaponSpear")


def test_the_tables_of_dragontopias_dragons_are_there():
    """Read from the DevKit's files (tools/devkit_extract/loot_from_files.py), which gives the 370 older ones as the editor did."""
    repo = default_repository()
    dragons = [s for s in repo.by_kind("dino_drop") if s.area == "Dragontopia"]
    assert len(dragons) == 32 and sum(s.area == "Dragontopia" for s in repo) == 42
    hydra = repo.get("DinoDropInventoryComponent_Dragon_Hydra_C").loot
    assert (hydra.min_sets, hydra.max_sets, hydra.sets_without_replacement) == (3, 6, True)
    scale = hydra.sets[-1]
    assert (scale.name, scale.weight, scale.entries[0].items) == ("Scale", pytest.approx(0.6), ["PrimalItemResource_DragonScale_HydraQuartz_C"])
    assert {f"SupplyCrate_LostLootChest_{t}_C" for t in ("T1", "T2", "T3", "Cave_T1", "Cave_T2", "Cave_T3")} <= {s.name for s in repo if s.area == "LostColony"}


def test_every_item_in_a_table_has_a_name():
    repo = default_repository()
    named = {i for s in repo for st in s.loot.sets for e in st.entries for i in e.items}
    assert not [i for i in named if not repo.known_item(i) or not (gamedata.item(i) and gamedata.item(i).display)]
    assert gamedata.item("PrimalItem_PotionRecipe_Flight_C").display == "Potion of Flight Recipe"


def test_items_no_table_names_are_there():
    """Items a player can hold though no loot table names them: dyes, Dragontopia's potions, eggs of aberrant creatures."""
    known, names = default_repository(), {"PrimalItemDye_Red_4_Red_C": "Red Coloring", "PrimalItem_Potion_Flight_C": "Potion of Flight",
                                          "PrimalItemResource_FracturedGem_C": "Fragmented Green Gem",
                                          "PrimalItemConsumable_Egg_Spino_Fertilized_Aberrant_C": "Fertilized Aberrant Spino Egg"}
    assert {k: gamedata.item(k).display for k in names} == names and all(known.known_item(k) for k in names)
    recipes = [k for k in gamedata.items() if k.startswith("primalitem_potionrecipe_")]
    assert len(recipes) == 36 and all(k.replace("potionrecipe_", "potion_") in gamedata.items() for k in recipes)


def test_an_item_is_found_by_its_words_in_any_order():
    from arkparse.config.gamedata import search_items
    found = [i.name for i in search_items("red dye")]
    assert found and all("Dye_Red" in n for n in found) and found == [i.name for i in search_items("dye red")]
    assert search_items("metal ingot")[0].display == "Metal Ingot" and not search_items("ingot zzz")
