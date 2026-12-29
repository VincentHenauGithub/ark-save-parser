"""BridgeClient.build (P4, mod v0.17): a base live, pieces placed on their supports."""
from arkparse.bridge import BridgeClient, Owner, StructureSpec, Transform
from arkparse.bridge.spec import BaseSpec, LinkKind, LinkSpec
from arkparse.bridge.testing import FakeMod

M = "/Game/PrimalEarth/Structures/Metal/"


def _client():
    mod = FakeMod(players=[7])
    return mod, BridgeClient(mod, timeout=1, poll=0, sleep=lambda s: None)


def _base():
    S = lambda key, cls, x, y, z, yaw=0: StructureSpec(f"{M}{cls}.{cls}_C", Transform.at(x, y, z, yaw), key=key)
    structures = [S("w1", "Wall_Metal", 150, 0, 200), S("f", "Floor_Metal", 0, 0, 0), S("w2", "Wall_Metal", 0, 150, 200, 90),
                  S("c", "Ceiling_Metal", 0, 0, 350), S("gen", "Generator", 0, 0, 50), S("turret", "Turret", 0, 0, 400)]
    links = [LinkSpec(LinkKind.SUPPORT, "w1", "f"), LinkSpec(LinkKind.SUPPORT, "w2", "f"),
             LinkSpec(LinkKind.SUPPORT, "c", "w1"), LinkSpec(LinkKind.SUPPORT, "gen", "f"),
             LinkSpec(LinkKind.SUPPORT, "turret", "c"), LinkSpec(LinkKind.POWER, "turret", "gen", channel="Power")]
    return BaseSpec(structures=structures, links=links, owner=Owner(1_300_000_007, 7), keystone="f")


def test_build_places_every_piece_on_its_support_in_order():
    mod, c = _client()
    refs = c.build(_base())
    assert set(refs) == {"f", "w1", "w2", "c", "gen", "turret"}
    world = mod.world
    assert world[refs["w1"].id]["on"] == refs["f"].id and world[refs["c"].id]["on"] == refs["w1"].id
    assert "on" not in world[refs["f"].id]
    assert all(world[r.id]["team"] == 1_300_000_007 for r in refs.values())        # the base's owner
    assert refs["gen"].id in world[refs["turret"].id]["links"]                        # power link
    assert sorted(mod.collapse(refs["f"].id)) == sorted(r.id for r in refs.values())  # all of it stands on the foundation


def test_a_support_cycle_is_placed_unsupported_instead_of_hanging():
    mod, c = _client()
    S = lambda key: StructureSpec(f"{M}Wall_Metal.Wall_Metal_C", Transform.at(0, 0, 0), key=key)
    base = BaseSpec(structures=[S("a"), S("b")], links=[LinkSpec(LinkKind.SUPPORT, "a", "b"), LinkSpec(LinkKind.SUPPORT, "b", "a")])
    refs = c.build(base)
    assert len(refs) == 2 and all("on" not in mod.world[r.id] for r in refs.values())


def test_a_generated_base_converts_moves_and_builds():
    import math
    from types import SimpleNamespace as NS
    from uuid import uuid4
    from arkparse.bridge.basespec import from_pieces

    class T:
        def __init__(self, x, y, z, yaw=0.0):
            self.x, self.y, self.z = x, y, z
            h = math.radians(yaw) / 2
            self.q = (0.0, 0.0, math.sin(h), math.cos(h))
        def as_quaternion(self):
            return self.q

    f, w, c = uuid4(), uuid4(), uuid4()
    pieces = [NS(uuid=f, blueprint=f"{M}Floor_Metal.Floor_Metal_C", transform=T(1000, 2000, 50)),
              NS(uuid=w, blueprint=f"{M}Wall_Metal.Wall_Metal_C", transform=T(1150, 2000, 250)),
              NS(uuid=c, blueprint=f"{M}Ceiling_Metal.Ceiling_Metal_C", transform=T(1000, 2000, 400))]
    edges = [NS(kind="support", source=w, target=f, channel=None), NS(kind="support", source=c, target=w, channel=None),
             NS(kind="linked", source=w, target=c, channel=None)]
    base = from_pieces(pieces, edges, f, at=(0, 0, 100), yaw=90, owner=Owner(1_300_000_007, 7))
    wall = [s for s in base.structures if s.key == str(w)][0]
    assert round(wall.transform.x) == 0 and round(wall.transform.y) == 150 and round(wall.transform.z) == 300   # turned 90° about the keystone
    assert len(base.links) == 3 and base.keystone == str(f)
    mod, client = _client()
    refs = client.build(base)
    assert mod.world[refs[str(c)].id]["on"] == refs[str(w)].id


def test_a_failed_build_removes_what_it_spawned():
    import pytest
    from arkparse.bridge import BridgeError
    mod, c = _client()
    base = _base()
    base.structures[-1].blueprint = f"{M}Nope.Nope_C"            # the turret can't be spawned
    before = set(mod.world)
    with pytest.raises(BridgeError):
        c.build(base)
    assert set(mod.world) == before                               # nothing of the half base is left


def test_a_failed_build_can_be_kept_for_inspection():
    import pytest
    from arkparse.bridge import BridgeError
    mod, c = _client()
    base = _base()
    base.structures[-1].blueprint = f"{M}Nope.Nope_C"
    before = set(mod.world)
    with pytest.raises(BridgeError):
        c.build(base, rollback=False)
    assert len(set(mod.world) - before) == 5


def test_dryrun_reports_the_plan_and_spawns_nothing():
    mod, c = _client()
    base = _base()
    base.structures[0].pin = 1234                                  # w1: a pin the mod can't set
    before = set(mod.world)
    report = c.build(base, dryrun=True)
    assert set(mod.world) == before
    assert report["order"][0] == "f" and report["order"].index("c") > report["order"].index("w1")
    assert report["unsupported_fields"] == {"w1": ["pin"]}
    assert report["links"] == [("power", "turret", "gen")] and report["missing_verbs"] == []
    assert report["unsupported_pieces"] == []


def test_a_leaning_piece_is_named_before_anything_is_placed():
    import pytest
    mod, c = _client()
    base = _base()
    base.structures[0].transform.qx, base.structures[0].transform.qw = 0.1, 0.995
    before = set(mod.world)
    assert c.build(base, dryrun=True)["tilted_pieces"] == ["w1"]
    with pytest.raises(ValueError, match="w1"):
        c.build(base, rollback=False)
    assert set(mod.world) == before


def test_build_clears_foliage_around_the_keystone_first():
    mod, c = _client()
    base = _base()
    base.clear_foliage_radius = 3000
    calls = []
    real = c.call
    c.call = lambda verb, args=None, **kw: (calls.append(verb), real(verb, args, **kw))[1]
    c.build(base)
    assert calls[0] == "clear"
