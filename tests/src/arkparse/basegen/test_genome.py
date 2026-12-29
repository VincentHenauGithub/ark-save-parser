import random
from uuid import uuid4

import pytest

from arkparse.basegen.arch import footprint
from arkparse.basegen.generate import generate_main
from arkparse.basegen.genome import PRESETS, Genome, genome_for, plan

SPOT = None


def spot():
    from arkparse.basegen.spots import Spot
    return Spot("main", [uuid4()], (0.0, 0.0, 0.0), 0.0, (3600.0, 3600.0))


def test_genome_round_trips_and_blends():
    g = Genome.random(random.Random(1))
    assert Genome.from_dict(g.as_dict()).as_dict() == g.as_dict()
    assert Genome.from_dict({"size": 7, "nope": 1}).size == 1.0  # clamped, unknown keys ignored
    other = Genome.random(random.Random(2))
    assert g.blend(other, 0).as_dict() == g.as_dict()
    assert g.blend(other, 1).as_dict() == other.as_dict()


def test_creativity_zero_keeps_the_preset():
    name, g = genome_for(random.Random(3), "temple", creativity=0.0)
    assert name == "temple" and g == PRESETS["temple"]
    _, wild = genome_for(random.Random(3), "temple", creativity=1.0)
    assert wild != PRESETS["temple"]


def test_every_shape_holds_the_keystone_cell():
    for shape in ("rect", "L", "T", "U", "plus", "ring", "blob", "twin", "octo", "stair"):
        cells = footprint(shape, 7, 7, random.Random(4))
        assert (0, 0) in cells and len(cells) >= 5, shape


def test_symmetry_mirrors_the_footprint():
    g = PRESETS["chaos"].with_(symmetry=1.0, noise=1.0)
    for seed in range(5):
        m = plan(7, 7, 1, 2, g, random.Random(seed))
        assert all((i, -j) in m.cells for (i, j) in m.cells)
        assert all(m.heights[(i, j)] == m.heights[(i, -j)] for (i, j) in m.cells)


def classes(gen):
    return [p.class_name for p in gen.pieces.values()]


def test_parameters_change_the_build():
    base = PRESETS["bunker"]
    skeleton = generate_main(spot(), "medium", seed=1, genome=base.with_(solidity=0.0, height=1.0))
    walls_up = [p for p in skeleton.layout.pieces if p.role == "wall" and p.position[2] > skeleton.layout.pieces[skeleton.layout.keystone].position[2] + 400]
    assert skeleton.valid and not walls_up

    star = generate_main(spot(), "medium", seed=1, genome=base.with_(fringe=1.0))
    assert star.valid and any(c.startswith("BP_Tri") for c in classes(star))

    stilts = generate_main(spot(), "medium", seed=1, genome=base.with_(stilts=1.0))
    deck = stilts.layout.pieces[stilts.layout.keystone].position[2]
    skirt = [p for p in stilts.layout.pieces if p.role == "skirt" and p.cls.startswith("Wall_")]
    assert stilts.valid and deck >= 900 and all(p.position[2] < deck - 500 for p in skirt)


def test_styles_make_different_bases():
    shapes = {generate_main(spot(), "medium", seed=2, style=s, creativity=0.5).massing for s in PRESETS}
    assert len(shapes) >= 4


def test_generated_bases_record_their_genome():
    gen = generate_main(spot(), "starter", seed=5, style="keep", creativity=0.3)
    assert gen.style == "keep" and isinstance(gen.genome, Genome) and gen.massing
    again = generate_main(spot(), "starter", seed=5, genome=gen.genome)
    assert again.valid


def test_big_rooms_get_interior_turrets():
    g = PRESETS["bunker"].with_(interior=1.0, size=1.0, noise=0.0)
    gen = generate_main(spot(), "large", seed=3, genome=g)
    inside = [p for p in gen.layout.pieces if p.role == "interior turret"]
    assert gen.valid and inside
    # Standing on interior floors or hanging under the ceilings above them, and powered.
    assert {gen.layout.pieces[p.support].role for p in inside} <= {"deck", "roof", "floor"}
    none = generate_main(spot(), "large", seed=3, genome=g.with_(interior=0.0))
    assert not [p for p in none.layout.pieces if p.role == "interior turret"]


def test_only_available_pieces_are_used():
    g = PRESETS["star"].with_(fringe=1.0, battlements=1.0)
    allowed = lambda cls: not cls.startswith("BP_Tri") and "Wall_Half" not in cls
    gen = generate_main(spot(), "medium", seed=4, genome=g, available=allowed)
    assert gen.valid
    assert not [c for c in classes(gen) if c.startswith("BP_Tri") or "Wall_Half" in c]


def test_edge_triangles_stand_on_pillars_down_to_the_ground():
    """The game lets nobody place a foundation in the air (seen floating on a live base, 2026-12-26)."""
    from arkparse.basegen.spots import Spot
    slope = lambda x, y: 0.12 * x
    g = generate_main(Spot("main", [uuid4()], (0.0, 0.0, 0.0), 0.0, (1500.0, 1500.0)), "starter", seed=3,
                      genome=PRESETS["bunker"].with_(fringe=1.0), ground=slope)
    tris = [p for p in g.layout.pieces if "TriFoundation" in p.cls]
    pillars = [p for p in g.layout.pieces if p.cls.startswith("Pillar_Stone") and p.position[2] < tris[0].position[2]]
    assert tris
    standing = 0
    for t in tris:
        off = t.rotation.rotate((130.0, 0.0, 0.0))
        x, y = t.position[0] + off[0], t.position[1] + off[1]
        if slope(x, y) >= t.position[2] - 40:
            continue                                  # it lies on the ground there
        standing += 1
        stack = sorted(p.position[2] for p in pillars if abs(p.position[0] - x) < 12 and abs(p.position[1] - y) < 12)
        assert stack and abs(stack[-1] - (t.position[2] - 100)) < 5 and stack[0] - 150 <= slope(x, y)
    assert standing
