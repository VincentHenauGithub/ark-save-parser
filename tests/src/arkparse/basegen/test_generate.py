import math
from pathlib import Path
from uuid import uuid4

import pytest

from arkparse import AsaSave
from arkparse.basegen import Category, EdgeKind, read_export
from arkparse.basegen.build import kit
from arkparse.basegen.corpus import Piece
from arkparse.basegen.generate import TIERS, generate_main, generate_tower
from arkparse.basegen.geometry import Frame, Quat
from arkparse.basegen.linker import score_links
from arkparse.basegen.sockets import Relation, default_table
from arkparse.basegen.spots import Spot

BASES = Path(__file__).parents[3] / "test_data" / "bases"


def main_spot(yaw=25.0, cells=12):
    return Spot("main", [uuid4()], (10000.0, 20000.0, -500.0), yaw, (cells * 300.0, cells * 300.0))


def tower_spot():
    return Spot("tower", [uuid4()], (15000.0, 20000.0, -500.0), -40.0, (900.0, 900.0))


def test_kit_relations_are_snap_sockets():
    """The offsets the modules build with are sockets of the shipped table."""
    table = default_table(EdgeKind.LINKED)

    def ok(a, b, offset, yaw=0.0):
        rel = Relation(offset, Quat.from_yaw(yaw))
        return table.match(EdgeKind.LINKED, a, b, rel) is not None
    assert ok("Floor_Metal_C", "Floor_Metal_C", (300.0, 0.0, 0.0))
    assert ok("Floor_Metal_C", "Wall_Metal_C", (0.0, -150.0, kit.WALL_ON_FOUNDATION_Z), 90.0)
    assert ok("Floor_Metal_C", "Pillar_Metal_C", (150.0, 150.0, kit.PILLAR_ON_FOUNDATION_Z))
    assert ok("Floor_Metal_C", "Pillar_Metal_C", (150.0, 150.0, kit.PILLAR_UNDER_FOUNDATION_Z))
    assert ok("Wall_Metal_C", "Ceiling_Metal_C", (150.0, 0.0, kit.CEILING_ON_WALL_Z))
    assert ok("Pillar_Thin_Metal_C", "Pillar_Flat_Thin_Metal_C", kit.BEAM_ON_THIN_PILLAR)


@pytest.mark.parametrize("tier", list(TIERS))
def test_main_bases_are_valid_for_every_tier(tier):
    for seed in range(3):
        gen = generate_main(main_spot(), tier, seed=seed)
        assert gen.valid, (tier, seed, gen.problems)
        counts = gen.counts()
        lo, hi = TIERS[tier].turrets
        assert counts["turret"] <= hi and counts["generator"] >= 1 and counts["storage"] == 1


def test_towers_are_valid():
    for tier in ("starter", "medium", "large"):
        for seed in range(3):
            gen = generate_tower(tower_spot(), tier, seed=seed)
            assert gen.valid, (tier, seed, gen.problems)


def test_same_seed_same_base():
    def shape(gen):
        frame = Frame(gen.spot.position, gen.spot.yaw)
        return sorted((p.class_name,) + tuple(round(c, 1) for c in frame.to_local(p.position)) for p in gen.pieces.values())
    spot = main_spot()
    assert shape(generate_main(spot, "medium", seed=4)) == shape(generate_main(spot, "medium", seed=4))
    assert shape(generate_main(spot, "medium", seed=4)) != shape(generate_main(spot, "medium", seed=5))


def test_base_follows_the_marker_heading_and_fits_its_footprint():
    gen = generate_main(main_spot(yaw=25.0, cells=6), "large", seed=0)
    assert gen.valid, gen.problems
    keystone = gen.pieces[gen.keystone]
    assert keystone.rotation.yaw == pytest.approx(25.0, abs=1e-4)
    frame = Frame(gen.spot.position, gen.spot.yaw)
    assert max(abs(frame.to_local(p.position)[0]) for p in gen.pieces.values()) <= 6 * 300 / 2 + 300


def test_turrets_are_powered_by_the_measured_rules():
    gen = generate_main(main_spot(), "large", seed=1)
    # Plant Species X is a turret that needs no power.
    turrets = [u for u, p in gen.pieces.items() if p.category is Category.TURRET and "TurretPlant" not in p.class_name]
    powered = {e.source for e in gen.edges if e.kind is EdgeKind.POWER}
    assert turrets and set(turrets) <= powered
    tek = [u for u in turrets if gen.pieces[u].class_name == "StructureTurretTek_C"]
    for u in tek:
        assert all(e.channel == "TekPower" for e in gen.edges if e.kind is EdgeKind.POWER and e.source == u)


def test_tall_towers_get_generators_up_high():
    """An electric generator on the deck can't reach the top of a tall tower; another goes higher."""
    gen = generate_tower(tower_spot(), "medium", seed=0, style="skeleton", creativity=0.5)
    assert gen.valid, gen.problems
    generators = [p for p in gen.pieces.values() if p.category is Category.GENERATOR]
    if all("ElectricGenerator" in p.class_name for p in generators):
        assert len(generators) >= 2 and max(p.position[2] for p in generators) > min(p.position[2] for p in generators) + 900
    else:  # a tek generator (for tek turrets) reaches the whole tower
        assert generators and gen.raid["generators"] == len(generators)


def test_generated_base_emits_with_every_link(rag_limited: AsaSave, temp_file_folder: Path):
    from arkparse.basegen.emit import emit, templates_from_exports
    rag_limited.store_db(temp_file_folder / "gen.db")
    save = AsaSave(path=temp_file_folder / "gen.db")
    store = templates_from_exports(BASES, temp_file_folder / "gen_templates")
    gen = generate_main(main_spot(), "starter", seed=0)
    report = emit(save, gen.pieces, gen.edges, store, keystone=gen.keystone)
    assert report.dangling == {}
    placed = report.base.structures
    out = temp_file_folder / "gen_export"
    report.base.store_binary(out)
    back = read_export(out)
    kept = [e for e in gen.edges if e.source in placed and e.target in placed]
    for kind in (EdgeKind.LINKED, EdgeKind.SUPPORT, EdgeKind.POWER):
        score = score_links(back.pieces, back.edges, kept, kind)
        assert score.false_positive == 0 and score.false_negative == 0, (kind, score)


def test_snapper_finds_the_kit_places():
    from arkparse.basegen.build import Layout, Snapper
    layout = Layout(Frame((0.0, 0.0, 0.0), 0.0))
    floor = layout.add("Floor_Metal_C", (0.0, 0.0, 0.0))
    snap = Snapper(layout)
    wall = snap.place(floor, "Wall_Metal_C", (0.0, -140.0, 190.0), yaw=90.0)
    assert wall is not None
    assert layout.pieces[wall].position == pytest.approx((0.0, -150.0, kit.WALL_ON_FOUNDATION_Z), abs=6)
    ceiling = snap.place(wall, "Ceiling_Metal_C", (0.0, 0.0, 350.0))
    assert layout.pieces[ceiling].position == pytest.approx((0.0, 0.0, 350.0), abs=6)
    # A half wall on the ceiling's edge (a battlement) is a socket too...
    assert snap.place(ceiling, "StructureBP_Wall_Half_Metal_C", (150.0, 0.0, 425.0)) is not None
    # ...but not one floating far away, and not the same place twice.
    assert snap.place(ceiling, "StructureBP_Wall_Half_Metal_C", (900.0, 0.0, 425.0)) is None
    assert snap.place(floor, "Wall_Metal_C", (0.0, -140.0, 190.0), yaw=90.0) is None


def test_turrets_cover_sides_and_open_sections_not_just_the_top():
    import random
    import numpy as np
    from arkparse.basegen import coverage as cv
    gen = generate_main(main_spot(yaw=0.0), "large", seed=3, style="keep", creativity=0.5)
    assert gen.valid, gen.problems
    assert gen.features["coverage %"] >= 70
    layout = gen.layout
    turrets = [p for p in layout.pieces if p.role in ("turret", "interior turret")]
    top = max(p.position[2] for p in layout.pieces)
    assert sum(p.position[2] > top - 400 for p in turrets) < 0.5 * len(turrets)
    deck = min(p.position[2] for p in layout.pieces if p.role == "deck")
    grid = cv.build_grid(layout)
    targets = cv.raid_targets(layout, grid, deck, random.Random(1))
    seen = cv.visibility(grid, np.array([(p.position[0], p.position[1], p.position[2] + 60) for p in turrets]), targets.points)
    stats = cv.coverage(seen, targets.kinds)
    assert stats["wall seen"] >= 0.7 and stats.get("courtyard seen", 1.0) >= 0.9 and stats["approach seen"] >= 0.9


def test_sealed_dead_space_is_no_target_and_walls_block_sight():
    import numpy as np
    from arkparse.basegen import coverage as cv
    from arkparse.basegen.build import Layout
    layout = Layout(Frame((0.0, 0.0, 0.0), 0.0))
    for x, y, yaw in ((150, 0, 0), (-150, 0, 0), (0, 150, 90), (0, -150, 90)):   # a closed 1×1 room
        layout.add("Wall_Metal_C", (float(x), float(y), 150.0), yaw=float(yaw))
    grid = cv.build_grid(layout)
    assert not cv.reachable(grid, (0.0, 0.0, 110.0))
    assert cv.reachable(grid, (600.0, 0.0, 110.0))
    seen = cv.visibility(grid, np.array([(1000.0, 0.0, 110.0)]), np.array([(0.0, 0.0, 110.0), (600.0, 600.0, 110.0)]))
    assert seen.tolist() == [[False, True]]


def test_open_stilts_get_beams_to_hang_turrets_under():
    gen = generate_main(main_spot(), "large", seed=1, style="stilts", creativity=0.3)
    assert gen.valid, gen.problems
    assert gen.features.get("stilt beams", 0) > 0
