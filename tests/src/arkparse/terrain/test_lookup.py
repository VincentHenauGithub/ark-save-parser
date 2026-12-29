"""arkparse.terrain: lookups over synthetic tiles, in both formats."""
import json

import numpy as np
import pytest

from arkparse.terrain import Terrain, map_dir, open_map
from arkparse.terrain import zsp


def _scan(root, name="testmap"):
    """Two 4x4 tiles side by side, 400 cm cells: a ramp (z = 100 * column) with a bridge over
    tile 1 at z 5000, an invisible blocker over the first column, and a steep cell."""
    grid = root / f"{name}_4m_grid"
    grid.mkdir()
    for t in range(2):
        cols = []
        for j in range(4):
            row = []
            for i in range(4):
                gi = t * 4 + i
                col = [(100 * gi, 1.0, 0)]
                if t == 1:
                    col.insert(0, (5000, 1.0, 1))
                if gi == 0:
                    col.insert(0, (9000, 1.0, 3))
                if gi == 7 and j == 3:
                    col = [(700, 0.2, 0)]
                row.append(col)
            cols.append(row)
        zsp.write_zmp(grid / f"tile_{t:02d}_00.zmp", t * 1600.0, 0.0, 4, 4, 400.0, cols)
    (root / f"{name}_water.json").write_text(json.dumps([{"water": True, "x0": 0, "y0": 0, "z0": -500, "x1": 800, "y1": 800, "z1": 250}]))
    return grid


def test_ground_bilinear_bridge_and_blocker(tmp_path):
    t = Terrain(_scan(tmp_path))
    assert t.ground_z(1000, 600) == pytest.approx(200)          # cells 2/3 at 200/300, x 1000 -> 2.0
    assert t.ground_z(1100, 600) == pytest.approx(225)          # bilinear between them
    assert t.ground_z(200, 200) == 0                            # the blocker is never ground
    assert t.ground_z(2000, 600) == 5000                        # the bridge on tile 1
    assert t.ground_z(2000, 600, below=4000) == pytest.approx(450)   # cells 4/5 at 400/500
    assert t.ground_z(9999, 600) is None
    assert t.floors(2000, 600) == [(5000, 1.0, 1), (500, 1.0, 0)]
    assert t.floors(3000, 1400) == [(700, pytest.approx(0.2, abs=0.01), 0)]


def test_open_map_prefers_a_complete_store_and_reads_water(tmp_path):
    grid = _scan(tmp_path)
    assert map_dir("testmap", tmp_path) == grid
    store = tmp_path / "simplified" / "store" / grid.name
    store.mkdir(parents=True)
    for p in grid.glob("*.zmp"):
        (store / (p.stem + ".zsp")).write_bytes(zsp.encode(zsp.Tile(p), 5)[0])
    assert map_dir("testmap", tmp_path) == store
    t = open_map("testmap", tmp_path)
    assert t.folder == store
    assert t.ground_z(1100, 600) == pytest.approx(225, abs=5)
    assert t.water_z(100, 100) == 250
    assert t.water_z(2000, 100) is None
    assert t.spawn_z(1000, 600, "Raptor_Character_BP_C") == pytest.approx(301, abs=5)
    assert t.spawn_z(1000, 600) == pytest.approx(300, abs=5)
    with pytest.raises(FileNotFoundError):
        open_map("nothere", tmp_path)


def test_batch_lookups_match_single_and_probe_verdicts(tmp_path):
    import numpy as np
    t = Terrain(_scan(tmp_path))
    xs = np.array([1000, 1100, 200, 2000, 2000, 9999, 2200])
    ys = np.array([600, 600, 200, 600, 600, 600, 600])
    single = [t.ground_z(x, y) for x, y in zip(xs, ys)]
    many = t.ground_z_many(xs, ys)
    assert [None if np.isnan(v) else pytest.approx(v) for v in many] == single
    below = np.array([4000.0] * len(xs))
    assert t.ground_z_many(xs[3:4], ys[3:4], below=below[3:4])[0] == pytest.approx(t.ground_z(2000, 600, below=4000))
    # ok on the ramp, in the air, under the blocker (fine: ground below), on the bridge, below everything
    # (nothing under it: a scan gap, not "under the map"), off the scan, under the bridge
    zs = np.array([300, 2000, 100, 5100, -1000, 0, 600])
    p = t.probe(xs, ys, zs)
    assert p["verdict"].tolist() == [0, 1, 0, 0, 3, 3, 0]
    assert p["agl"][0] == pytest.approx(100)
    # wedged between the bridge and the ramp, far from both: under the map / in rock
    p = t.probe(np.array([2000]), np.array([600]), np.array([2500]))
    assert p["verdict"].tolist() == [2]


def test_tile_cache_gives_the_same_answers(tmp_path):
    import numpy as np
    grid = _scan(tmp_path)
    plain = Terrain(grid)
    cached = Terrain(grid, tile_cache=tmp_path / "tc")
    xs, ys = np.array([1000, 2000, 3000]), np.array([600, 600, 1400])
    first = cached.ground_z_many(xs, ys)
    assert list((tmp_path / "tc").glob("*.npz"))
    again = Terrain(grid, tile_cache=tmp_path / "tc").ground_z_many(xs, ys)
    assert np.allclose(first, plain.ground_z_many(xs, ys), equal_nan=True) and np.allclose(again, first, equal_nan=True)


def test_batches_decode_each_tile_once_even_when_the_cache_is_small(tmp_path):
    """Points all over a map of more tiles than the cache holds: one visit per tile, the same answers as one by one."""
    folder = tmp_path / "many_4m_grid"
    folder.mkdir()
    for i in range(4):
        for j in range(3):
            cols = [[[(1000 * i + 100 * j + 3 * a + b, 1.0, 0), (-5000 - 10 * i, 1.0, 1)] for a in range(10)] for b in range(10)]
            zsp.write_zmp(folder / f"tile_{i:02d}_{j:02d}.zmp", i * 4000.0, j * 4000.0, 10, 10, 400.0, cols)
    t = Terrain(folder, cache=2)
    loads, real = [], t._load
    t._load = lambda p: loads.append(p) or real(p)
    rng = np.random.default_rng(2)
    xs, ys = rng.uniform(-500, 16500, 3000), rng.uniform(-500, 12500, 3000)      # some off the map
    zs = rng.uniform(-6000, 4000, 3000)
    got = t.probe(xs, ys, zs)
    assert len(loads) == 12 and len(t._loaded) == 2
    one = [t.ground_z(x, y) for x, y in zip(xs[:400], ys[:400])]
    np.testing.assert_allclose(got["top"][:400], [np.nan if v is None else v for v in one])
    under = [t.ground_z(x, y, below=z + 150) for x, y, z in zip(xs[:400], ys[:400], zs[:400])]
    np.testing.assert_allclose(got["ground"][:400], [np.nan if v is None else v for v in under])
    roomy = Terrain(folder, cache_mb=1e-6)                                        # by memory: always keeps the one in use
    np.testing.assert_allclose(roomy.ground_z_many(xs, ys), got["top"])
    assert len(roomy._loaded) == 1


def test_volumes_without_water_are_left_out(tmp_path):
    box = {"x0": 0, "x1": 4000, "y0": 0, "y1": 4000, "z0": -1000, "z1": 900, "water": True}
    f = tmp_path / "water.json"
    f.write_text(json.dumps([dict(box, cls="NPCZoneManagerBlueprint_Water_C"), dict(box, cls="BP_WaterPlane_ASA_FogCube_C"),
                             dict(box, cls="PhysicsVolume", z1=60_000_000)]))
    grid = _scan(tmp_path)
    assert Terrain(grid, water_json=f).water_z(1000, 600) is None
    f.write_text(json.dumps([dict(box, cls="BP_WaterPhysics_ASA_C")]))
    assert Terrain(grid, water_json=f).water_z(1000, 600) == 900


def test_the_drawn_surface_counts_before_the_tops_of_the_volumes(tmp_path):
    """Two volumes over one lake; the higher one reaches over its water. Where nothing is drawn the highest top stays the answer."""
    box = {"x0": 0, "x1": 4000, "y0": 0, "y1": 4000, "z0": -1000, "z1": 900, "water": True, "cls": "BP_WaterPhysics_ASA_C"}
    f = tmp_path / "water.json"
    f.write_text(json.dumps([box, dict(box, z1=500)]))
    grid = _scan(tmp_path)
    assert Terrain(grid, water_json=f).water_z(1000, 600, 400) == 900
    (tmp_path / "water_sheets.json").write_text(json.dumps([dict(box, cls="WaterSheet", sheet=True, z1=500, x1=2000)]))
    t = Terrain(grid, water_json=f)
    assert t.water_z(1000, 600, 400) == 500 and t.water_z(1000, 600, 700) == 900 and t.water_z(3000, 600, 400) == 900


def test_cave_floor_stays_under_rock(tmp_path):
    """A tunnel under a hill, cells 2..8 of row 3; its last cells are open to the sky, and a pit breaks it at cell 6."""
    cols = []
    for j in range(8):
        row = []
        for i in range(12):
            tunnel = j == 3 and 2 <= i <= 10
            if tunnel and i > 8:
                row.append([(100, 1.0, 0)])                       # outside
            else:
                row.append([(3000, 1.0, 0)] + ([(-800 if i == 6 else 100, 1.0, 0)] if tunnel else []))
        cols.append(row)
    grid = tmp_path / "cave_4m_grid"
    grid.mkdir()
    zsp.write_zmp(grid / "tile_0_0.zmp", 0.0, 0.0, 12, 8, 400.0, cols)
    t = Terrain(grid)
    assert sorted(((t.cave_floor(3000, 1400, 150)[:, 0] - 200) / 400).tolist()) == [7, 8]
    assert len(t.cave_floor(3000, 1400, 150, step_cm=1000)) == 7  # across the pit, still not outside
    assert t.cave_floor(3000, 1400, 150, step_cm=1000)[:, 1].tolist() == [1400] * 7
    assert len(t.cave_floor(200, 200, 3000)) == 0                 # on top of the hill


def test_a_sea_with_an_edge(tmp_path):
    """The Center: past the lip there is a lower sea, and none at all in the hole between them."""
    from arkparse.terrain.seas import Sea, read_seas, sea_z
    ring = lambda x0, y0, x1, y1: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]            # noqa: E731
    seas = (Sea(500, ((ring(0, 0, 100, 100), ring(40, 40, 60, 60)),)), Sea(-900, ((ring(-100, 0, 0, 100),),)), Sea(9000, above=5000))
    assert [sea_z(seas, x, y) for x, y in ((10, 10), (50, 50), (-50, 50), (-50, 150))] == [500, None, -900, None]
    assert sea_z(seas, 50, 50, 6000) == 9000 and sea_z(seas, 10, 10, 300) == 500
    x, y = np.arange(-95, 100, 10.0), np.full(20, 50.0)
    assert seas[0].covers(x, y).tolist() == [bool(seas[0].covers(a, b)) for a, b in zip(x, y)]
    assert read_seas(json.loads(json.dumps([s.as_dict() for s in seas])))[0].covers(50, 50) == False                # noqa: E712
    t = Terrain(_scan(tmp_path), seas=[Sea(5000, (([[0, 0], [1200, 0], [1200, 9999], [0, 9999]],),))])
    assert t.water_z(600, 600) == 5000 and t.water_z(2000, 600) is None


def test_the_seas_of_the_center():
    from arkparse.terrain import sea_z, seas_of
    seas = seas_of("thecenter")
    at = {"east": (100_000, -310_000), "round island's lake": (-290_000, 90_000), "shelf around it": (-330_000, 90_000),
          "lake at the world edge": (-240_000, 400_000), "before its fall": (-205_000, 400_000), "past the world edge": (-600_000, 100_000),
          "behind the long southern fall": (-200_000, 900_000), "under the mountains": (200_000, 800_000)}
    assert {k: sea_z(seas, *p) for k, p in at.items()} == {
        "east": -14341, "round island's lake": None, "shelf around it": -14341, "lake at the world edge": None,
        "before its fall": -14341, "past the world edge": -164668,
        "behind the long southern fall": -14840, "under the mountains": None}
    assert sea_z(seas_of("genesis"), 0, 0, 200_000) == 285199 and sea_z(seas_of("genesis"), 0, 0, 0) is None
    assert sea_z(seas_of("aberration"), 0, 0) is None and sea_z(seas_of("theisland"), 0, 0) == -14460
