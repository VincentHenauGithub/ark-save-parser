"""Where a generated base stands: on the ground where that is flat, closed down to it where it isn't (AP-159: a floor
3.7 m above flat ground, with triangle foundations open below, seen in the game twice)."""
import math
import pickle
from uuid import uuid4

import pytest

from arkparse.basegen.categories import Category, category_of
from arkparse.basegen.generate import generate_main, generate_tower
from arkparse.basegen.genome import PRESETS
from arkparse.basegen.places import generate_place
from arkparse.basegen.spots import Spot

FRINGED = PRESETS["bunker"].with_(fringe=1.0, stilts=0.0)
GROUNDS = {"flat": lambda x, y: -72.0, "slope": lambda x, y: 0.25 * x - 0.1 * y,
           "bumpy": lambda x, y: 60 * math.sin(x / 170) + 50 * math.cos(y / 230)}


def spot(kind="main", size=1500.0):
    return Spot(kind, [uuid4()], (0.0, 0.0, 0.0), 0.0, (size, size))


def foundations(gen):
    return [p for p in gen.layout.pieces if category_of(p.cls) is Category.FOUNDATION]


def open_sides(gen, ground):
    """The outer sides of foundations a raider could look (or crawl) in under: (foundation class, x, y)."""
    around = {}
    for p in foundations(gen):
        tri = "Tri" in p.cls
        # a triangle's pivot is halfway its height: corners at (130, 0) and (-130, +-150)
        sides = [(-130, 0), (0, 75), (0, -75)] if tri else [(150, 0), (-150, 0), (0, 150), (0, -150)]
        for s in sides:
            off = p.rotation.rotate((*map(float, s), 0.0))
            at = (p.position[0] + off[0], p.position[1] + off[1])
            around.setdefault((round(at[0] / 20), round(at[1] / 20), round(p.position[2])), []).append((p, at))
    walls = [p for p in gen.layout.pieces if p.cls.startswith("Wall_")]
    out = []
    for places in around.values():
        if len(places) > 1:                       # between two foundations: nothing to see
            continue
        p, (x, y) = places[0]
        need = ground(x, y)
        reached = p.position[2] - 50.0
        for w in sorted((w for w in walls if math.dist(w.position[:2], (x, y)) < 12 and w.position[2] < p.position[2]),
                        key=lambda w: -w.position[2]):
            if w.position[2] + 150 >= reached - 5:
                reached = w.position[2] - 150
        if reached > need + 15:
            out.append((p.cls, round(x), round(y)))
    return out


@pytest.mark.parametrize("upright", [False, True])
def test_on_flat_ground_the_floor_lies_on_the_ground(upright):
    for seed in (3, 4):
        gen = generate_main(spot(), "starter", seed=seed, genome=FRINGED, ground=GROUNDS["flat"], upright=upright)
        assert gen.valid, gen.problems
        assert {round(p.position[2]) for p in foundations(gen)} == {-72}
        assert not [p for p in gen.layout.pieces if p.role in ("skirt", "leg")]      # no room under it for anything


def test_the_floor_lies_at_the_marker_without_a_terrain_scan():
    gen = generate_main(spot(), "starter", seed=3, genome=FRINGED)
    assert gen.valid and {round(p.position[2]) for p in foundations(gen)} == {0}


def test_a_tower_stands_on_the_ground():
    gen = generate_tower(spot("tower", 900.0), "starter", seed=1, ground=GROUNDS["flat"])
    assert gen.valid and {round(p.position[2]) for p in foundations(gen)} == {-72}


@pytest.mark.parametrize("name", sorted(GROUNDS))
def test_no_foundation_is_open_below(name):
    gen = generate_main(spot(), "starter", seed=3, genome=FRINGED, ground=GROUNDS[name])
    assert gen.valid, gen.problems
    assert any("TriFoundation" in p.cls for p in foundations(gen))
    assert not open_sides(gen, GROUNDS[name])


def test_a_slope_lifts_the_floor_no_higher_than_its_highest_ground():
    ground = GROUNDS["slope"]
    gen = generate_main(spot(), "starter", seed=3, genome=FRINGED, ground=ground)
    deck = [p for p in gen.layout.pieces if p.role == "deck"]
    top = max(ground(p.position[0] + a, p.position[1] + b) for p in deck for a in (-150, 150) for b in (-150, 150))
    assert deck[0].position[2] == pytest.approx(top, abs=1)


def test_layers_go_down_to_the_ground_on_a_slope():
    """A ring of the honeycomb with room below its foot would let raiders pass under it."""
    from arkparse.basegen.defence import honeycomb
    from arkparse.basegen.arch import STYLES, Massing, build_massing
    from arkparse.basegen.build import Layout
    from arkparse.basegen.geometry import Frame
    import random
    ground = lambda x, y: 0.6 * x
    cells = {(i, j) for i in range(-3, 4) for j in range(-3, 4)}
    layout = Layout(Frame((0.0, 0.0, 0.0), 0.0))
    m = Massing(cells, {c: 2 for c in cells}, "rect", "flat")
    built = build_massing(layout, m, "Metal", STYLES["bunker"], random.Random(1), ground=ground)
    honeycomb(layout, m, built, 3, "Metal", random.Random(1))
    feet = {}
    for p in layout.pieces:
        if p.role == "honeycomb" and p.cls.startswith("Wall_"):
            at = (round(p.position[0]), round(p.position[1]))
            feet[at] = min(feet.get(at, 1e9), p.position[2] - 150)
    assert feet and all(z <= ground(*at) + 15 or built.deck_z - 50 <= ground(*at) + 15 for at, z in feet.items())


def test_a_base_on_stilts_still_stands_up():
    stilts = generate_main(spot(size=3000.0), "medium", seed=1, genome=FRINGED.with_(stilts=1.0), ground=GROUNDS["flat"])
    assert stilts.valid and min(p.position[2] for p in foundations(stilts)) >= 900


@pytest.mark.parametrize("deck", [0.0, 13.0, 25.0, 38.0, 51.0])
def test_a_roof_never_stands_in_its_own_way(deck):
    """Turret spots don't depend on how high the floor lies (a floor on the ground can be at any height)."""
    from arkparse.basegen import coverage as cv
    from arkparse.basegen.build import Layout
    from arkparse.basegen.geometry import Frame
    layout = Layout(Frame((0.0, 0.0, 0.0), 0.0))
    for on, z in ((0.0, 0.0), (1500.0, deck)):                      # the base, and a tower at its own height
        for i in range(2):
            key = layout.add("Floor_Metal_C", (on + 300.0 * i, 0.0, z), role="deck")
            layout.keystone = 0
        layout.add("Ceiling_Metal_C", (on, 0.0, z + 350), role="roof")
    slots = cv.candidate_slots(layout, cv.build_grid(layout), set(), -100.0, under_ok=False)
    assert sorted(s.support for s in slots) == [1, 2, 4, 5]          # the open floors and the roofs, not the rooms


def test_nobody_is_expected_inside_the_hill(monkeypatch):
    """Spots raiders are expected at lie above the ground: on a cliff many lay in the hill behind the wall."""
    from arkparse.basegen import coverage as cv
    seen, real = [], cv.raid_targets
    monkeypatch.setattr(cv, "raid_targets", lambda *a, **k: seen.append((a[0], real(*a, **k))) or seen[-1][1])
    gen = generate_place(spot("cliff", 3000.0), "starter", seed=1)
    assert gen.valid and seen
    pickle.dumps(gen.layout)                      # galleries build in other processes
    for layout, t in seen:
        spots = [p for p, kind in zip(t.points, t.kinds) if kind != "approach"]
        assert spots and all(z >= (0.0 if x < 0 else -1800.0) for x, _, z in spots)
