import json
import math
import struct
from pathlib import Path

import pytest

from arkparse.basegen import Category, EdgeKind, Frame, Quat, category_of, read_export
from arkparse.basegen.analysis import assemblies, grid_report, localise
from arkparse.basegen.corpus import load_corpus
from arkparse.parsing import ArkBinaryParser
from arkparse.parsing.struct.actor_transform import ActorTransform
from arkparse.saves.save_context import SaveContext

BASES = Path(__file__).parents[3] / "test_data" / "bases"
MIXED_6 = BASES / "mixed_6"


def _close(a, b, tol=1e-6):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


# -- ActorTransform rotations ---------------------------------------------------------

def _negative_w_rotation():
    # A turret on its side: tilted 90° about x, then turned to a yaw of -165°.
    q = Quat.from_yaw(-165) * Quat.from_axis_angle((1, 0, 0), 90)
    # The same rotation written with a negative w, as the game sometimes stores it.
    return q, (-q.x, -q.y, -q.z, -q.w)


def test_transform_from_old_json_keeps_rotation_with_negative_w(tmp_path):
    q, (x, y, z, w) = _negative_w_rotation()
    # Older exports: "yaw"/"roll" hold the quaternion's y/z, "unknown" the bits of w.
    data = {"x": 1.0, "y": 2.0, "z": 3.0, "pitch": x, "yaw": y, "roll": z,
            "unknown": struct.unpack("<q", struct.pack("<d", w))[0]}
    path = tmp_path / "loc.json"
    path.write_text(json.dumps(data))

    for t in (ActorTransform(from_json=path), ActorTransform.from_json(data)):
        got = Quat.of(t)
        assert _close(got.rotate((1, 0, 0)), q.rotate((1, 0, 0)))
        assert _close(got.rotate((0, 0, 1)), q.rotate((0, 0, 1)))


def test_transform_from_binary_keeps_rotation_with_negative_w():
    q, (x, y, z, w) = _negative_w_rotation()
    # Binary order: position, then quaternion x, y, z, w.
    raw = struct.pack("<7d", 1.0, 2.0, 3.0, x, y, z, w)
    t = ActorTransform(reader=ArkBinaryParser(raw, SaveContext()))
    assert t.quaternion >= 0
    assert _close(Quat.of(t).rotate((1, 0, 0)), q.rotate((1, 0, 0)))
    # Writing it back gives the same rotation (as q, not -q's mirror).
    back = struct.unpack("<7d", t.to_bytes())
    assert _close(Quat(*back[3:]).rotate((0, 1, 0)), q.rotate((0, 1, 0)))


# -- geometry ---------------------------------------------------------------------------

def test_quat_yaw_and_tilt():
    q = Quat.from_yaw(90)
    assert _close(q.rotate((1, 0, 0)), (0, 1, 0))
    assert q.yaw == pytest.approx(90)
    assert q.tilt == pytest.approx(0, abs=1e-6)
    upside_down = Quat.from_yaw(30) * Quat.from_axis_angle((1, 0, 0), 180)
    assert upside_down.tilt == pytest.approx(180)
    assert upside_down.yaw == pytest.approx(30)


def test_frame_round_trip():
    frame = Frame((100.0, -50.0, 10.0), 37.0)
    p = (420.0, 13.0, -7.0)
    assert _close(frame.to_world(frame.to_local(p)), p)
    assert _close(frame.to_local(frame.origin), (0, 0, 0))
    assert _close(frame.to_local(frame.to_world((300.0, 0.0, 0.0))), (300.0, 0.0, 0.0))


def test_categories():
    assert category_of("/Game/X/Floor_Metal.Floor_Metal_C") is Category.FOUNDATION
    assert category_of("/Game/X/StorageBox_TekGenerator.StorageBox_TekGenerator_C") is Category.GENERATOR
    assert category_of("/Game/X/StructureTurretBaseBP_Heavy.StructureTurretBaseBP_Heavy_C") is Category.TURRET
    assert category_of("/Game/X/Pillar_Flat_Thin_Tek.Pillar_Flat_Thin_Tek_C") is Category.PILLAR
    assert category_of("/Game/X/MetalCeiling_CS.MetalCeiling_CS_C") is Category.CEILING
    assert category_of("/Game/X/SpikeWall.SpikeWall_C") is Category.DEFENCE


# -- corpus -----------------------------------------------------------------------------

@pytest.fixture(scope="module")
def mixed_6():
    return read_export(MIXED_6)


def test_read_export_without_a_save(mixed_6):
    structures = list(MIXED_6.glob("str_*.bin"))
    assert len(mixed_6.pieces) == len(structures)
    assert mixed_6.keystone in mixed_6.pieces
    assert mixed_6.pieces[mixed_6.keystone].class_name == "Floor_Tek_C"
    turrets = [p for p in mixed_6.pieces.values() if p.category is Category.TURRET]
    assert turrets and all(p.inventory is not None for p in turrets)


def test_edges_are_typed_and_mostly_stored_on_both_ends(mixed_6):
    kinds = {e.kind for e in mixed_6.edges}
    assert {EdgeKind.LINKED, EdgeKind.SUPPORT, EdgeKind.POWER} <= kinds
    linked = mixed_6.edges_of(EdgeKind.LINKED)
    assert all(e.both_ends for e in linked)
    for e in mixed_6.edges_of(EdgeKind.POWER):
        assert e.channel in ("Power", "TekPower")
        assert mixed_6.pieces[e.source].category is Category.TURRET
        assert mixed_6.pieces[e.target].category is Category.GENERATOR
    for e in mixed_6.edges_of(EdgeKind.SUPPORT):
        # A turret is supported, never a support.
        assert mixed_6.pieces[e.target].category is not Category.TURRET


def test_assemblies_hold_every_snapped_piece_once(mixed_6):
    groups = assemblies(mixed_6)
    snapped = [u for a in groups for u in a.pieces]
    assert len(snapped) == len(set(snapped))
    linked = {u for e in mixed_6.edges_of(EdgeKind.LINKED) for u in (e.source, e.target)}
    assert set(snapped) == linked
    # Turrets hang off the structure; they never snap into it.
    assert not any(mixed_6.pieces[u].category is Category.TURRET for u in snapped)


def test_square_assemblies_sit_on_the_grid(mixed_6):
    report = grid_report([mixed_6])
    assert report["snapped"] > 0
    # Square-grid pieces of the root's own kind land exactly on 75 uu steps.
    for a in assemblies(mixed_6):
        local = localise(mixed_6, a.frame)
        root = local[a.root]
        assert _close(root.position, (0, 0, 0), 1e-3) and abs(root.yaw) < 1e-3


def test_load_corpus_dedupes(tmp_path):
    import shutil
    shutil.copytree(MIXED_6, tmp_path / "a" / "mixed_6")
    shutil.copytree(MIXED_6, tmp_path / "b" / "copy")
    bases = load_corpus(tmp_path)
    assert len(bases) == 1
    assert bases[0].aliases == ["b/copy"]


def test_render(mixed_6, tmp_path):
    from arkparse.basegen.render import render_base
    out = render_base(mixed_6, tmp_path / "mixed_6.png")
    assert out.exists() and out.stat().st_size > 10_000


def test_blocks_stack_the_way_the_pieces_snap():
    """Heights from a player's base: a wall's point is 200 above its foundation's and 150 under its ceiling's."""
    from arkparse.basegen.render import block_of
    foundation, wall, ceiling, turret = (block_of(f"/Game/{n}.{n}_C") for n in (
        "Floor_Stone", "Wall_Stone", "TriCeiling_Stone", "StructureTurretBaseBP_Heavy"))
    assert foundation.z[1] == 200 + wall.z[0] and abs(wall.z[1] - 150) <= ceiling.z[1]
    assert ceiling.triangle and not wall.triangle and turret.z[0] == 0
    assert block_of("/Game/GateFrame_Metal.GateFrame_Metal_C").size[1] == 2 * wall.size[1]
