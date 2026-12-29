"""More kinds of places for raid bases (arkparse.basegen.places): cliff, outpost, vault, wall run, and towers on
range rings round a main base."""
import math
import uuid

import pytest

from arkparse.basegen.build import CELL, LEVEL
from arkparse.basegen.categories import Category
from arkparse.basegen.coverage import RANGE
from arkparse.basegen.generate import TIERS
from arkparse.basegen.geometry import Frame
from arkparse.basegen.places import PLACE_KINDS, compound_spots, generate_place
from arkparse.basegen.spots import Spot


def _spot(kind, size, at=(1000.0, -2000.0, 500.0), yaw=30.0):
    if kind == "wall_run":
        a = math.radians(yaw)
        half = size / 2
        ends = tuple((at[0] + s * half * math.cos(a), at[1] + s * half * math.sin(a), at[2]) for s in (-1, 1))
        return Spot(kind, [uuid.uuid4(), uuid.uuid4()], at, yaw, (size, CELL), ends)
    return Spot(kind, [uuid.uuid4()], at, yaw, (size, size))


SIZES = {"cliff": 1800, "outpost": 1500, "vault": 600, "wall_run": 5400}


@pytest.mark.parametrize("kind", PLACE_KINDS)
def test_every_kind_makes_a_valid_base(kind):
    gen = generate_place(_spot(kind, SIZES[kind]), "starter", seed=2)
    assert gen.valid, gen.problems
    assert gen.features["kind"] == kind and gen.massing.startswith(kind)
    assert gen.counts().get("turret", 0) >= 4
    assert any("StorageBox_Huge" in p.class_name for p in gen.pieces.values())


def _local(gen):
    f = Frame(gen.spot.position, gen.spot.yaw)
    return {u: f.to_local(p.position) for u, p in gen.pieces.items()}


def test_water_is_no_kind_any_more():
    """The user dropped it on 27 December 2026."""
    with pytest.raises(ValueError):
        generate_place(_spot("water", 1800), "starter", seed=1)


def test_a_cliff_walls_in_the_part_over_the_drop():
    gen = generate_place(_spot("cliff", 1800), "medium", seed=4, drop=1500)
    local = _local(gen)
    face = [u for u, p in gen.pieces.items() if p.category is Category.WALL and local[u][0] > 0 and local[u][2] < -LEVEL]
    assert face and gen.valid, gen.problems


def test_seeds_give_different_bases_not_one_block():
    shapes = {generate_place(_spot("outpost", 1500), "starter", seed=s).massing for s in range(4)}
    assert len(shapes) >= 2


def test_a_wall_run_reaches_its_ends_with_turrets_on_both_sides():
    gen = generate_place(_spot("wall_run", 6000), "starter", seed=3)
    local = _local(gen)
    xs = [x for x, _, _ in local.values()]
    assert min(xs) <= -3000 + 2 * CELL and max(xs) >= 3000 - 2 * CELL
    sides = {y > 0 for u, (x, y, z) in local.items() if gen.pieces[u].category is Category.TURRET and abs(y) > 10}
    assert sides == {True, False}


@pytest.mark.parametrize("tier, seed, layers", [("starter", 1, 2), ("medium", 1, 3), ("large", 1, 4), ("fortress", 1, 5)])
def test_the_loot_of_a_wall_run_lies_deep_and_takes_the_charges(tier, seed, layers):
    """It lay in a gatehouse one cell wide: two layers at most, and 0.5 C4 on starter seed 1, 2.8 on large seed 1."""
    gen = generate_place(_spot("wall_run", 6000), tier, seed=seed)
    assert gen.valid, gen.problems
    assert gen.features["layers"] >= layers
    assert gen.raid["vault c4"] >= TIERS[tier].min_c4 * (1.5 if tier == "fortress" else 2)


def test_towers_on_range_rings_overlap_and_walls_join_the_outer_ring():
    main = _spot("main", 3600)
    spots = compound_spots(main, rings=("low", "high"))
    towers = [s for s in spots if s.spot_type == "tower"]
    walls = [s for s in spots if s.spot_type == "wall_run"]
    radii = sorted({round(math.dist(s.position[:2], main.position[:2])) for s in towers})
    assert len(radii) == 2
    for r in radii:
        ring = sorted((s for s in towers if round(math.dist(s.position[:2], main.position[:2])) == r),
                      key=lambda s: math.atan2(s.position[1] - main.position[1], s.position[0] - main.position[0]))
        gaps = [math.dist(a.position[:2], b.position[:2]) for a, b in zip(ring, ring[1:] + ring[:1])]
        assert max(gaps) <= 0.8 * RANGE + 1
    outer = [s for s in towers if round(math.dist(s.position[:2], main.position[:2])) == radii[-1]]
    assert len(walls) == len(outer) and all(w.ends and w.footprint[0] > 0 for w in walls)
