from pathlib import Path

import pytest

from arkparse.basegen import EdgeKind, Quat, read_export
from arkparse.basegen.attachments import AttachmentModel, Mount
from arkparse.basegen.sockets import (Relation, SocketTable, angle_between, leave_one_out, observations,
                                      shape_key, symmetry)

BASES = Path(__file__).parents[3] / "test_data" / "bases"


@pytest.fixture(scope="module")
def mixed_6():
    return read_export(BASES / "mixed_6")


def _close(a, b, tol=1e-6):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def test_shape_key_drops_the_material():
    assert shape_key("Wall_Metal_C") == shape_key("Wall_Stone_C") == "Wall_*"
    assert shape_key("Pillar_Flat_Thin_Tek_C") == "Pillar_Flat_Thin_*"
    assert shape_key("BP_TriFoundation_Metal_C") == "BP_TriFoundation_*"
    assert shape_key("MetalCeiling_CS_C") == "*Ceiling_CS"
    assert shape_key("StructureTurretBaseBP_Heavy_C") == "StructureTurretBaseBP_Heavy"
    assert symmetry("Floor_*") == (0.0, 90.0, 180.0, 270.0)
    assert symmetry("Wall_*") == (0.0, 180.0)
    assert len(symmetry("BP_TriFoundation_*")) == 3


def test_relation_inverse_and_apply():
    a_pos, a_rot = (100.0, 200.0, 0.0), Quat.from_yaw(30)
    b_pos, b_rot = (400.0, 50.0, 300.0), Quat.from_yaw(120)
    rel = Relation.between(a_pos, a_rot, b_pos, b_rot)
    pos, rot = rel.apply(a_pos, a_rot)
    assert _close(pos, b_pos) and angle_between(rot, b_rot) < 1e-4
    back = rel.inverse()
    pos, rot = back.apply(b_pos, b_rot)
    assert _close(pos, a_pos) and angle_between(rot, a_rot) < 1e-4


def test_symmetric_variants_are_the_same_placement():
    # A wall 150 to the right of a pillar is the same placement seen from the pillar turned 90°.
    rel = Relation((0.0, 150.0, 0.0), Quat.from_yaw(0))
    variants = rel.variants(symmetry("Pillar_*"), symmetry("Wall_*"))
    assert len(variants) == 8
    assert any(_close(v.offset, (150.0, 0.0, 0.0), 1e-6) for v in variants)


def test_learned_sockets_explain_their_own_base(mixed_6):
    table = SocketTable.learn([mixed_6])
    obs = observations(mixed_6)
    assert obs and len(table) < len(obs)  # clustered
    assert all(table.match(k, a, b, rel) is not None for k, a, b, _, rel in obs)
    # Material doesn't matter: a socket learned for metal walls holds for stone walls.
    wall = next((k, a, b, r) for k, a, b, _, r in obs if a.startswith("Wall_") and b.startswith("Pillar_"))
    kind, a, b, rel = wall
    assert table.match(kind, a.replace("Metal", "Stone"), b.replace("Metal", "Stone"), rel) is not None
    # Somewhere else it isn't a socket.
    far = Relation((rel.offset[0] + 40, rel.offset[1], rel.offset[2]), rel.rotation)
    assert table.match(kind, a, b, far) is None


def test_sockets_from_expands_symmetric_variants(mixed_6):
    table = SocketTable.learn([mixed_6])
    floor = next(p.class_name for p in mixed_6.pieces.values() if p.class_name.startswith("Floor_Tek"))
    raw = table.sockets_from(floor, expand=False)
    expanded = table.sockets_from(floor)
    assert raw and len(expanded) >= len(raw)


def test_socket_table_round_trips(mixed_6, tmp_path):
    table = SocketTable.learn([mixed_6], kinds=(EdgeKind.LINKED, EdgeKind.SUPPORT))
    table.save(tmp_path / "sockets.json")
    loaded = SocketTable.load(tmp_path / "sockets.json")
    assert len(loaded) == len(table)
    for k, a, b, _, rel in observations(mixed_6, (EdgeKind.LINKED, EdgeKind.SUPPORT)):
        assert loaded.match(k, a, b, rel) is not None


def test_leave_one_out_with_identical_bases(mixed_6):
    import copy
    twin = copy.copy(mixed_6)
    twin.name = "twin"
    report = leave_one_out([mixed_6, twin])
    assert report["coverage"] == 1.0 and report["novel_pair_relations"] == 0


def test_attachments(mixed_6, tmp_path):
    model = AttachmentModel.learn([mixed_6])
    heavy = "StructureTurretBaseBP_Heavy_C"
    supports = model.supports_for(heavy)
    assert supports
    support = supports.most_common(1)[0][0]
    mounts = model.mounts(heavy, support)
    assert sum(mounts.values()) == supports[support]
    import random
    rel = model.sample(heavy, support, rng=random.Random(1))
    assert rel is not None
    model.save(tmp_path / "attachments.json")
    loaded = AttachmentModel.load(tmp_path / "attachments.json")
    assert loaded.mounts(heavy, support) == mounts
    assert loaded.per_support == model.per_support


def test_pruned_keeps_sockets_seen_in_enough_bases(mixed_6):
    import copy
    twin = copy.copy(mixed_6)
    twin.name = "twin"
    table = SocketTable.learn([mixed_6, twin])
    assert len(table.pruned(2)) == len(table)
    assert len(table.pruned(3)) == 0
    obs = observations(mixed_6)
    k, a, b, _, rel = obs[0]
    assert table.pruned(2).match(k, a, b, rel) is not None


def test_wall_lamps_are_not_walls():
    from arkparse.basegen import Category, category_of
    assert category_of("/Game/X/StructureBP_OilLamp_Wall.StructureBP_OilLamp_Wall_C") is Category.DECOR
    assert category_of("/Game/X/Wall_Metal.Wall_Metal_C") is Category.WALL


def test_shipped_tables_explain_a_raid_base(mixed_6):
    from arkparse.basegen.attachments import default_model
    from arkparse.basegen.sockets import default_table
    linked = default_table(EdgeKind.LINKED)
    assert len(linked) > 1000
    obs = observations(mixed_6)
    found = sum(linked.match(k, a, b, rel) is not None for k, a, b, _, rel in obs)
    assert found / len(obs) >= 0.95
    assert len(default_table(EdgeKind.SUPPORT)) > 100
    model = default_model()
    assert model.mounts("StructureTurretBaseBP_Heavy_C", "Pillar_Flat_Thin_Metal_C")[Mount.TOP] > 0
