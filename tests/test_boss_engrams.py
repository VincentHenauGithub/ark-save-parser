from arkparse.classes.boss_engrams import DIFFICULTIES, boss_engrams, bosses_of


def test_each_boss_has_engrams_and_a_harder_one_never_gives_less():
    assert {"Broodmother Lysrix", "Dragon", "Rockwell Prime", "Lost Queen", "Titan Dragon"} <= set(boss_engrams())
    for boss, sets in boss_engrams().items():
        assert sets and set(sets) <= set(DIFFICULTIES), boss
        got = [set(sets.get(d, ())) for d in DIFFICULTIES]
        assert got[0] <= got[1] <= got[2], boss
        assert all(c.startswith("PrimalItem") and c.endswith("_C") for c in got[2]), boss


def test_the_bosses_of_single_maps_are_there():
    astraeos = {"Thodes the Widowmaker", "Natrix the Devious", "Hydraskos the Unbroken", "Abyssalus the Void Beneath", "Shallocis the Void Above"}
    assert astraeos | {"Nunatak", "Grendel", "Moeder", "Desert Titan", "Forest Titan", "Ice Titan", "Lost King"} <= set(boss_engrams())
    assert len(boss_engrams()["Thodes the Widowmaker"]["Alpha"]) == 12
    assert len(boss_engrams()["Forest Titan"]["Gamma"]) == 8             # one difficulty: the same under all three


def test_the_bosses_of_an_engram_with_the_easiest_difficulty():
    assert ("Broodmother Lysrix", "Beta") in bosses_of("PrimalItemArmor_TekBoots_C")
    assert bosses_of("PrimalItemStructure_Campfire_C") == ()
