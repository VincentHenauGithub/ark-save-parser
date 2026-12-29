"""Defensive layout of generated raid bases: honeycomb, breach route, power, wall turrets,
compounds and star forts, and the raid simulation that scores them."""
import math
import random
import uuid

import numpy as np
import pytest

from arkparse.basegen import defence as df
from arkparse.basegen.arch import STYLES, Massing, build_massing, footprint
from arkparse.basegen.attachments import default_model
from arkparse.basegen.build import Layout, kit
from arkparse.basegen.categories import Category, category_of
from arkparse.basegen.generate import TIERS, generate_main
from arkparse.basegen.genome import Genome, compound, genome_from_picks
from arkparse.basegen.geometry import Frame
from arkparse.basegen.raidsim import TURRET_STATS, c4_cost, simulate, soak
from arkparse.basegen.spots import Spot


def _rect_massing(n: int, h: int = 2) -> Massing:
    cells = {(i, j) for i in range(-(n // 2), n - n // 2) for j in range(-(n // 2), n - n // 2)}
    return Massing(cells, {c: h for c in cells}, "rect", "flat")


def test_depth_map_counts_rings_in_from_the_open():
    m = _rect_massing(5)
    depth = df.depth_map(m)
    assert depth[(2, 0)] == 1 and depth[(1, 0)] == 2 and depth[(0, 0)] == 3
    m.heights[(1, 1)] = 0   # an open yard cell counts as outside
    assert df.depth_map(m)[(0, 0)] == 2


def test_honeycomb_puts_layers_between_the_open_and_the_vault():
    m = _rect_massing(7)
    layout = Layout(Frame((0.0, 0.0, 0.0), 0.0))
    built = build_massing(layout, m, "Metal", STYLES["bunker"], random.Random(1))
    hc = df.honeycomb(layout, m, built, 3, "Metal", random.Random(1), route=False)
    assert hc.layers == 3 and hc.vault == (0, 0)
    assert hc.walls > 0 and not hc.doors
    st = df.mount_style(default_model(), "StorageBox_Huge_C", "Floor_Metal_C", df.Mount.TOP)
    vault = df.mount(layout, "StorageBox_Huge_C", built.deck[hc.vault], st, role="vault")
    report = simulate(layout, built.deck_z, vault)
    # Three layers: the front door and two metal walls at least (or the roof and ceilings).
    assert report.vault is not None and report.vault.pieces >= 3
    assert report.vault.c4 >= c4_cost("Door_Short_Metal_C") + 2 * c4_cost("Wall_Metal_C") - 0.01


def test_breach_route_is_doors_and_cheaper():
    def vault_c4(route: bool) -> float:
        m = _rect_massing(7)
        layout = Layout(Frame((0.0, 0.0, 0.0), 0.0))
        built = build_massing(layout, m, "Metal", STYLES["bunker"], random.Random(2))
        hc = df.honeycomb(layout, m, built, 3, "Metal", random.Random(2), route=route)
        st = df.mount_style(default_model(), "StorageBox_Huge_C", "Floor_Metal_C", df.Mount.TOP)
        vault = df.mount(layout, "StorageBox_Huge_C", built.deck[hc.vault], st, role="vault")
        if route:
            assert hc.doors >= 2 and hc.route[0] == built.door[0] and hc.route[-1] == hc.vault
        return simulate(layout, built.deck_z, vault).vault.c4
    assert vault_c4(True) < vault_c4(False)


def test_an_open_vault_costs_nothing_to_reach():
    layout = Layout(Frame((0.0, 0.0, 0.0), 0.0))
    deck = layout.add("Floor_Metal_C", (0.0, 0.0, 300.0), role="deck")
    layout.keystone = deck
    st = df.mount_style(default_model(), "StorageBox_Huge_C", "Floor_Metal_C", df.Mount.TOP)
    vault = df.mount(layout, "StorageBox_Huge_C", deck, st, role="vault")
    assert simulate(layout, 300.0, vault).vault.c4 < 0.01


def test_c4_costs_follow_material():
    assert c4_cost("Wall_Stone_C") < c4_cost("Wall_Metal_C") < c4_cost("Wall_Tek_C")
    assert c4_cost("Door_Short_Metal_C") < c4_cost("Wall_Metal_C") < c4_cost("Floor_Metal_C")


def test_compound_has_an_open_yard_round_a_taller_keep():
    m = compound(9, 9, 2, 3, Genome(height=0.8), random.Random(3))
    yard = [c for c in m.cells if m.heights[c] == 0]
    ring = [c for c in m.cells if max(abs(c[0]), abs(c[1])) == 4]
    assert yard and ring and all(m.heights[c] > 0 for c in ring)
    assert m.heights[(0, 0)] > max(m.heights[c] for c in ring if not (abs(c[0]) == 4 and abs(c[1]) == 4))


@pytest.mark.parametrize("shape", ["circle", "diamond", "bastion", "star"])
def test_round_and_fort_footprints_are_symmetric(shape):
    cells = footprint(shape, 9, 9, random.Random(0))
    assert (0, 0) in cells and len(cells) >= 9
    assert cells == {(-i, j) for i, j in cells} == {(i, -j) for i, j in cells}


def test_gateway_replaces_two_front_walls():
    m = _rect_massing(5, 1)
    layout = Layout(Frame((0.0, 0.0, 0.0), 0.0))
    built = build_massing(layout, m, "Metal", STYLES["bunker"], random.Random(4), gate=True)
    frames = [p for p in layout.pieces if p.cls == "GateFrame_Metal_C"]
    gates = [p for p in layout.pieces if p.cls == "Gate_Metal_C"]
    assert len(frames) == 1 and len(gates) == 1 and built.gateway is not None
    assert frames[0].position[0] == pytest.approx(2 * 300 + 150, abs=1)   # on the +x face


def test_skirt_follows_the_ground():
    m = _rect_massing(3, 1)
    flat = Layout(Frame((0.0, 0.0, 0.0), 0.0))
    build_massing(flat, m, "Metal", STYLES["bunker"], random.Random(5))
    slope = Layout(Frame((0.0, 0.0, 0.0), 0.0))
    build_massing(slope, m, "Metal", STYLES["bunker"], random.Random(5), ground=lambda x, y: -x * 1.5)
    low = lambda layout: min(p.position[2] for p in layout.pieces if p.role == "skirt")
    assert low(slope) < low(flat) - 500   # reaches down the slope


def test_side_style_turns_turrets_to_face_out_of_the_wall():
    st = df.side_style(default_model(), "StructureTurretBaseBP_Heavy_C", "Wall_Metal_C")
    assert st is not None and st.face == pytest.approx(10, abs=5)
    up = st.rotation.rotate((0.0, 0.0, 1.0))
    assert up[0] > 0.7


def test_power_has_redundancy_and_hides_in_pockets():
    spot = Spot("main", [uuid.uuid4()], (0.0, 0.0, 0.0), 0.0, (4200.0, 4200.0))
    gen = generate_main(spot, "fortress", seed=1, style="vaultkeep")
    assert gen.valid, gen.problems
    gens = [p for p in gen.pieces.values() if p.category is Category.GENERATOR]
    assert len(gens) >= 2 and gen.features["layers"] >= 3
    assert gen.raid["vault c4"] > 10 and gen.raid["difficulty"] > 0
    assert gen.raid["soak hp M"] > 1 and gen.raid["soak time s"] > 0 and gen.raid["coverage avg"] > 0


@pytest.mark.parametrize("tier", ["starter", "large"])
def test_generated_vault_is_behind_walls(tier):
    spot = Spot("main", [uuid.uuid4()], (0.0, 0.0, 0.0), 0.0, (3600.0, 3600.0))
    for seed in range(3):
        gen = generate_main(spot, tier, seed=seed)
        assert gen.valid, gen.problems
        # As many pieces as layers were built (a compound's small keep can hold fewer than the tier asks).
        assert gen.raid["vault c4"] >= 1 and gen.raid["pieces to break"] >= gen.features["layers"]


def test_genomes_from_picks_stay_near_them():
    pick = Genome(yard=1.0, layers=1.0, roundness=0.0).as_dict()
    rng = random.Random(0)
    gs = [genome_from_picks([pick], rng, creativity=0.2) for _ in range(20)]
    assert all(g.yard > 0.85 and g.layers > 0.85 and g.roundness < 0.15 for g in gs)


AUTO, HEAVY, TEK, PLANT = (TURRET_STATS[c] for c in ("StructureTurretBaseBP_C", "StructureTurretBaseBP_Heavy_C",
                                                     "StructureTurretTek_C", "StructureTurretPlant_C"))


def test_turret_stats_follow_the_wiki_and_the_game():
    assert AUTO.dps == pytest.approx(220.22) and PLANT.dps == pytest.approx(53.44)
    assert AUTO.seconds() == pytest.approx(1400 / 2.86)
    assert HEAVY.seconds(400) == pytest.approx(100 / 2.86)   # four bullets a shot
    assert TEK.soak_hp(2) == pytest.approx(900 * 2.2)
    assert PLANT.seconds() == float("inf") and PLANT.soak_hp() == 0


def test_soak_of_turrets_that_cover_each_other():
    # Three autos all seeing the same two spots: soaked at once, never one by one.
    seen = np.ones((3, 2), dtype=bool)
    s = soak(seen, np.ones(2), [AUTO] * 3)
    assert s.soak_steps == 1 and s.soak_time == pytest.approx(AUTO.seconds())
    assert s.one_by_one == 0 and s.pressure == pytest.approx(3 * AUTO.dps)
    assert s.coverage_avg == 3 and s.soak_hp == pytest.approx(3 * AUTO.soak_hp())


def test_soak_of_turrets_that_stand_alone():
    # Each sees only its own spot: soaked one by one, one after the other.
    seen = np.eye(3, dtype=bool)
    s = soak(seen, np.ones(3), [AUTO, HEAVY, TEK], loads=[100, None, None])
    assert s.soak_steps == 3 and s.one_by_one == 1
    assert s.soak_time == pytest.approx(AUTO.seconds(100) + HEAVY.seconds() + TEK.seconds())
    assert s.pressure == pytest.approx((AUTO.dps + HEAVY.dps + TEK.dps) / 3)
    assert s.coverage_avg == 1


def test_plants_and_blind_turrets_add_fire_but_no_soak():
    seen = np.array([[True, False], [True, False], [False, False]])
    s = soak(seen, np.ones(2), [AUTO, PLANT, HEAVY], route=np.array([True, False]))
    assert s.soakable == 1 and s.blind == 1
    assert s.one_by_one == 0   # the plant shoots too
    assert s.route_dps == pytest.approx(AUTO.dps + PLANT.dps)
    assert s.soak_time == pytest.approx(AUTO.seconds())


def test_more_crossfire_is_harder(monkeypatch):
    from dataclasses import replace
    from arkparse.basegen import generate
    # Taken as it is first built: building again for the difficulty band would give another massing.
    monkeypatch.setitem(generate.TIERS, "large", replace(generate.TIERS["large"], band=(0.0, 1e9), min_c4=0.0, budget=10**6))
    spot = Spot("main", [uuid.uuid4()], (0.0, 0.0, 0.0), 0.0, (3600.0, 3600.0))
    a = generate_main(spot, "large", seed=3, style="citadel", turrets=20)
    b = generate_main(spot, "large", seed=3, style="citadel", turrets=50)
    assert a.massing == b.massing                      # the same building, or it says nothing
    assert b.raid["soak hp M"] > a.raid["soak hp M"] and b.raid["coverage avg"] > a.raid["coverage avg"]


def test_upright_bases_turn_pieces_about_z_only():
    spot = Spot("main", [uuid.uuid4()], (0.0, 0.0, 0.0), 0.0, (3600.0, 3600.0))
    gen = generate_main(spot, "large", seed=1, upright=True)
    assert gen.valid, gen.problems
    assert all(p.rotation.tilt < 0.5 for p in gen.pieces.values())
