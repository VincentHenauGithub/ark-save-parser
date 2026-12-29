"""Turret towers standing apart from a generated main base."""
import math
import random
import uuid

import pytest

from arkparse.basegen.categories import Category
from arkparse.basegen.corpus import EdgeKind
from arkparse.basegen.generate import TIERS, generate_main, generate_tower
from arkparse.basegen.genome import PRESETS, Genome
from arkparse.basegen.outposts import LEAST_GAP, plan_outposts, room_for
from arkparse.basegen.spots import Spot

SENTINELS = PRESETS["sentinels"]
SIZE = {"starter": 4200.0, "medium": 4800.0, "fortress": 7200.0}


def _spot(size, kind="main"):
    return Spot(kind, [uuid.uuid4()], (0.0, 0.0, 0.0), 0.0, (size, size))


def _parts(gen):
    """The base's pieces by what snaps or stands together."""
    near = {u: set() for u in gen.pieces}
    for e in gen.edges:
        if e.kind in (EdgeKind.LINKED, EdgeKind.SUPPORT):
            near[e.source].add(e.target)
            near[e.target].add(e.source)
    parts, left = [], set(gen.pieces)
    while left:
        part, stack = set(), [next(iter(left))]
        while stack:
            u = stack.pop()
            if u not in part:
                part.add(u)
                stack += near[u] - part
        parts.append(part)
        left -= part
    return parts


@pytest.mark.parametrize("tier", list(SIZE))
def test_towers_stand_apart_armed_and_powered(tier):
    gen = generate_main(_spot(SIZE[tier]), tier, seed=3, genome=SENTINELS)
    assert gen.valid, gen.problems
    lo, hi = TIERS[tier].outposts
    assert 2 <= len(gen.outposts) <= hi and gen.features["outposts"] == len(gen.outposts)
    parts = _parts(gen)
    assert len(parts) == 1 + len(gen.outposts)       # each a structure of its own
    main = next(p for p in parts if gen.keystone in p)
    deck = [gen.pieces[u].position for u in main if gen.pieces[u].category is Category.FOUNDATION]
    for part in parts:
        if part is main:
            continue
        guns = [u for u in part if gen.pieces[u].category is Category.TURRET]
        assert len(guns) >= 2
        mine = [gen.pieces[u].position for u in part if gen.pieces[u].category is Category.FOUNDATION]
        assert min(max(abs(a[0] - b[0]), abs(a[1] - b[1])) for a in mine for b in deck) >= (LEAST_GAP + 1) * 300 - 1
        if TIERS[tier].redundancy > 1:               # its own generator, for when the base goes dark
            assert any(gen.pieces[u].category is Category.GENERATOR for u in part)


def test_towers_follow_their_own_ground():
    gen = generate_main(_spot(4800.0), "medium", seed=2, genome=SENTINELS, ground=lambda x, y: 0.3 * x)
    assert gen.valid, gen.problems
    keys = [gen.pieces[u].position for u in gen.outposts]
    assert keys
    for x, _, z in keys:
        assert 0 < z - 0.3 * x < 900                  # the deck a little above the ground right there


def test_no_towers_without_room_or_wish_or_on_a_tower_spot():
    assert not generate_main(_spot(3000.0), "medium", seed=1, genome=SENTINELS).outposts
    assert not generate_main(_spot(4800.0), "medium", seed=1, genome=SENTINELS.with_(outposts=0.2)).outposts
    assert not generate_tower(_spot(900.0, "tower"), "medium", seed=1, genome=SENTINELS).outposts


def test_plan_and_room():
    rng = random.Random(0)
    assert all(plan_outposts(Genome(outposts=1.0), (2, 4), 2, rng) for _ in range(20))
    assert not any(plan_outposts(Genome(outposts=0.25), (2, 4), 2, rng) for _ in range(20))
    assert room_for(20, 9, 2) == 9 and room_for(14, 9, 1) == 8 and room_for(10, 9, 1) is None
