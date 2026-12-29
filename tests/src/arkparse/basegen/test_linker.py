from pathlib import Path

import pytest

from arkparse.basegen import Category, EdgeKind, read_export
from arkparse.basegen.linker import (GENERATOR_RULES, derive_links, needs_power, power_pairs, score_links,
                                     unpowered)

BASES = Path(__file__).parents[3] / "test_data" / "bases"


@pytest.fixture(scope="module")
def mixed_6():
    return read_export(BASES / "mixed_6")


@pytest.fixture(scope="module")
def derived(mixed_6):
    return derive_links(mixed_6.pieces)


def test_snap_links_from_positions(mixed_6, derived):
    score = score_links(mixed_6.pieces, derived, mixed_6.edges, EdgeKind.LINKED)
    assert score.recall >= 0.98 and score.precision >= 0.98, score


def test_power_links_match_exactly(mixed_6, derived):
    turrets = {u for u, p in mixed_6.pieces.items() if p.category is Category.TURRET}
    score = score_links(mixed_6.pieces, derived, mixed_6.edges, EdgeKind.POWER, only=turrets)
    assert score.recall == 1.0 and score.precision == 1.0, score
    assert unpowered(mixed_6.pieces, derived) == []


def test_every_supported_piece_gets_a_support_nearby(mixed_6, derived):
    real = {e.source: e.target for e in mixed_6.edges_of(EdgeKind.SUPPORT)}
    got = {e.source: e.target for e in derived if e.kind is EdgeKind.SUPPORT}
    neighbours = {}
    for e in mixed_6.edges_of(EdgeKind.LINKED):
        neighbours.setdefault(e.source, set()).add(e.target)
        neighbours.setdefault(e.target, set()).add(e.source)

    def equivalent(g, r):
        # The same piece, or one snapped to it or to the same joint (two beams meeting at a pillar).
        if g is None:
            return False
        ng, nr = neighbours.get(g, set()), neighbours.get(r, set())
        return g == r or g in nr or r in ng or bool(ng & nr)
    ok = sum(1 for u, r in real.items() if equivalent(got.get(u), r))
    assert ok / len(real) >= 0.9
    # Hardly anything gets a support it doesn't have.
    assert len(set(got) - set(real)) <= 0.02 * len(mixed_6.pieces)


def test_power_rules():
    from arkparse.basegen.corpus import Piece
    from arkparse.basegen.geometry import Quat
    from uuid import uuid4

    def piece(cls, x):
        return Piece(uuid4(), f"/Game/X/{cls}.{cls}", Quat().to_transform((x, 0.0, 0.0)))
    gen, tek_gen = piece("ElectricGenerator_C", 0), piece("StorageBox_TekGenerator_C", 0)
    near_heavy, far_heavy = piece("StructureTurretBaseBP_Heavy_C", 2900), piece("StructureTurretBaseBP_Heavy_C", 3100)
    tek, plant = piece("StructureTurretTek_C", 1000), piece("StructureTurretPlant_C", 500)
    pieces = {p.uuid: p for p in (gen, near_heavy, far_heavy, tek, plant)}
    edges = power_pairs(pieces)
    assert {(e.source, e.target, e.channel) for e in edges} == {(near_heavy.uuid, gen.uuid, "Power")}
    assert set(unpowered(pieces, edges)) == {far_heavy.uuid, tek.uuid}
    assert not needs_power(plant)

    pieces = {p.uuid: p for p in (tek_gen, far_heavy, tek)}
    got = {(e.source, e.channel) for e in power_pairs(pieces)}
    assert got == {(far_heavy.uuid, "Power"), (far_heavy.uuid, "TekPower"), (tek.uuid, "TekPower")}
    assert GENERATOR_RULES["StorageBox_TekGenerator_C"].range == 10200.0


def test_a_pillar_rests_on_what_is_under_it():
    """The ceiling on top is the nearest one, but whatever holds the pillar takes it along when it goes."""
    from uuid import uuid4

    from arkparse.basegen.corpus import Piece
    from arkparse.basegen.geometry import Quat

    def stone(kind, x, y, z):
        blueprint = f"/Game/PrimalEarth/Structures/Stone/{kind}/{kind}_Stone.{kind}_Stone_C"
        return Piece(uuid4(), blueprint, Quat.from_yaw(0).to_transform((x, y, z)))
    floor, pillar, ceiling = stone("Floor", 0, 0, 0), stone("Pillar", 150, 150, 200), stone("Ceiling", 300, 300, 350)
    links = derive_links({p.uuid: p for p in (floor, pillar, ceiling)})
    assert [e.target for e in links if e.kind is EdgeKind.SUPPORT and e.source == pillar.uuid] == [floor.uuid]
