"""basespec.holders: each building piece held by what physically holds it, so it goes down with that and nothing else."""
from arkparse.bridge.basespec import holders
from arkparse.bridge.client import BridgeClient
from arkparse.bridge.spec import BaseSpec, LinkKind, LinkSpec, StructureSpec, Transform

P = "/Game/PrimalEarth/Structures/Metal/"
FOUND, WALL, CEIL, PILLAR = P + "Floor_Metal.Floor_Metal_C", P + "Wall_Metal.Wall_Metal_C", P + "Ceiling_Metal.Ceiling_Metal_C", \
    P + "Pillar_Metal.Pillar_Metal_C"
TURRET = "/Game/PrimalEarth/Structures/BuildingBases/StructureTurretBaseBP.StructureTurretBaseBP_C"


def piece(key, bp, x, y, z):
    return StructureSpec(bp, Transform(x, y, z, 0, 0, 0, 1), key=key)


def base(pieces, linked=(), support=()):
    links = [LinkSpec(LinkKind.LINKED, a, b) for a, b in linked] + [LinkSpec(LinkKind.SUPPORT, a, b) for a, b in support]
    return BaseSpec(structures=pieces, links=links, keystone=pieces[0].key)


def held_by(b):
    return {k: p for k, _, p in BridgeClient.build_plan(b)}


def test_wall_on_foundation_and_ceiling_on_walls():
    b = base([piece("f1", FOUND, 0, 0, 0), piece("f2", FOUND, 300, 0, 0), piece("w1", WALL, 150, 0, 200),
              piece("c1", CEIL, 150, 150, 350)],
             linked=[("f1", "f2"), ("f1", "w1"), ("f2", "w1"), ("w1", "c1")])
    h = held_by(holders(b))
    assert h["f1"] is None and h["f2"] is None                   # foundations on the ground, not on each other
    assert h["w1"] in ("f1", "f2") and h["c1"] == "w1"


def test_raised_foundation_is_held_by_its_pillars_not_the_other_way():
    # the recorded links say the pillar is held by the foundation (as the game records it): ignored for building pieces
    b = base([piece("f", FOUND, 0, 0, 600), piece("p2", PILLAR, 150, 150, 500), piece("p1", PILLAR, 150, 150, 200),
              piece("w", WALL, 150, 0, 800)],
             linked=[("f", "w")], support=[("p2", "f"), ("p1", "p2"), ("p2", "p1")])
    ground = {"p1": True}
    h = held_by(holders(b, lambda s: ground.get(s.key, False)))
    assert h == {"p1": None, "p2": "p1", "f": "p2", "w": "f"}


def test_foundations_only_hold_themselves_on_the_ground():
    b = base([piece("f", FOUND, 0, 0, 600), piece("w", WALL, 150, 0, 800)], linked=[("f", "w")])
    assert held_by(holders(b, lambda s: False)) == {"f": None, "w": "f"}       # a floating foundation: nothing under it
    on = holders(b, lambda s: s.key == "f")
    assert not any(ln.source == "f" for ln in on.links if ln.kind is LinkKind.SUPPORT)


def test_hung_wall_side_ceiling_and_placed_turret():
    b = base([piece("f", FOUND, 0, 0, 0), piece("w", WALL, 150, 0, 200), piece("c1", CEIL, 0, 150, 350),
              piece("c2", CEIL, 300, 150, 350), piece("hung", WALL, 300, 300, 200), piece("t", TURRET, 300, 150, 360)],
             linked=[("f", "w"), ("w", "c1"), ("c1", "c2"), ("c2", "hung")], support=[("t", "c2")])
    h = held_by(holders(b))
    assert h["c1"] == "w" and h["c2"] == "c1"                    # reaching out from a held ceiling
    assert h["hung"] == "c2"                                     # nothing under it: hung from the ceiling
    assert h["t"] == "c2"                                        # placed-on pieces keep their support


def test_no_loops_and_nothing_held_by_a_side_neighbour_alone():
    b = base([piece("c1", CEIL, 0, 0, 350), piece("c2", CEIL, 300, 0, 350)], linked=[("c1", "c2")])
    assert held_by(holders(b)) == {"c1": None, "c2": None}       # two ceilings in the air hold nothing up


def test_a_pillar_stands_on_the_ceiling_not_on_the_wall_beside_it():
    pieces = [piece("f", FOUND, 0, 0, 0), piece("w", WALL, 150, 0, 200), piece("c", CEIL, 0, 0, 350), piece("half", WALL, 150, 0, 425),
              piece("p", PILLAR, 150, 150, 500)]
    linked = [("f", "w"), ("w", "c"), ("c", "half"), ("half", "p"), ("c", "p")]
    assert held_by(holders(base(pieces, linked=linked)))["p"] == "c"
    assert held_by(holders(base(pieces, linked=linked[:-1])))["p"] == "half"        # nothing better: the wall it is
