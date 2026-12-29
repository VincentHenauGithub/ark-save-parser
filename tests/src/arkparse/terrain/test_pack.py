"""arkparse.terrain packs: encoding, lookups through a pack, and the fetch / cache logic."""
import hashlib
import json

import numpy as np
import pytest

from arkparse.terrain import Terrain, TerrainUnavailable, open_map, zsp
from arkparse.terrain import data, pack
from arkparse.terrain.__main__ import build

from test_lookup import _scan


def _rough_tile(seed=1, nx=37, ny=29):
    """A random multi-floor tile: rough ground, a deck over part of it, cave floors, foliage, blockers,
    holes, steep cells and big jumps (escapes in the z stream)."""
    rng = np.random.default_rng(seed)
    cols = []
    for j in range(ny):
        row = []
        for i in range(nx):
            if rng.random() < 0.05:
                row.append([]); continue
            g = int(200 * np.sin(i / 5) + 30 * j + rng.integers(-20, 20))
            col = [(g, 0.95 if rng.random() > .1 else 0.3, int(rng.choice([0, 1, 4])))]
            if 10 < i < 25:
                col.insert(0, (g + 600, 1.0, 1))                                   # deck
            if rng.random() < .3:
                col.append((g - int(rng.integers(500, 4000)), 1.0, 0))             # cave floor
            if rng.random() < .2:
                col.insert(0, (col[0][0] + 900, 0.9, 2))                           # foliage
            if rng.random() < .1:
                col.insert(0, (col[0][0] + 5000, 1.0, 3))                          # blocker
            if i == 3 and j == 4:
                col = [(250000, 1.0, 0), (-100000, 1.0, 0)]                        # a sky island over a deep floor
            row.append(sorted(col, key=lambda c: -c[0]))
        cols.append(row)
    return cols


def test_tile_round_trip(tmp_path):
    cols = _rough_tile()
    f = tmp_path / "t.zmp"
    zsp.write_zmp(f, 0.0, 0.0, 37, 29, 400.0, cols)
    t = zsp.Tile(f)
    sel = pack._select(t)
    blob = pack.encode_tile(t)
    counts, z, walk, kind, offsets = pack.decode_tile(blob, 37, 29, pack.QUANT_CM)
    colix = np.repeat(np.arange(37 * 29), t.counts.ravel().astype(np.int64))[sel]
    assert (counts == np.bincount(colix, minlength=37 * 29)).all()
    assert np.abs(z - t.z[sel]).max() <= pack.QUANT_CM / 2
    assert (kind == t.kind[sel]).all()
    assert (walk == (t.nz[sel] >= 0.7)).all()
    assert not (kind == 3).any()                               # no blockers
    assert walk[kind == 2].all()                               # foliage only where it is ground
    # every walkable solid surface is kept; a non-walkable one only as the column's top solid surface
    kept_kind = t.kind[sel]
    for q in np.nonzero(t.nz[sel] < 0.7)[0]:
        same = np.nonzero(colix[:q] == colix[q])[0]
        assert kept_kind[q] != 2 and not np.isin(kept_kind[same], (0, 1, 4)).any()


def test_empty_tile_round_trip(tmp_path):
    f = tmp_path / "e.zmp"
    zsp.write_zmp(f, 0.0, 0.0, 3, 2, 400.0, [[[] for _ in range(3)] for _ in range(2)])
    counts, z, *_ = pack.decode_tile(pack.encode_tile(zsp.Tile(f)), 3, 2, 5)
    assert counts.sum() == 0 and len(z) == 0


def test_pack_answers_like_the_scan(tmp_path):
    root = tmp_path / "scans"; root.mkdir()
    _scan(root)
    man = build(root, tmp_path / "packs", ["testmap"], base_url="file:///nowhere")
    f = tmp_path / "packs" / "testmap.atp"
    assert man["maps"]["testmap"]["size"] == f.stat().st_size
    full, packed = open_map("testmap", root), Terrain(f)
    for x, y, below in [(1000, 600, None), (1100, 600, None), (200, 200, None), (2000, 600, None),
                        (2000, 600, 4000), (9999, 600, None), (3000, 1400, None)]:
        a, b = full.ground_z(x, y, below), packed.ground_z(x, y, below)
        assert (a is None) == (b is None) and (a is None or abs(a - b) <= 3), (x, y, a, b)
    assert packed.floors(2000, 600) == [(5000, 1.0, 1), (500, 1.0, 0)]
    assert packed.floors(200, 200) == [(0, 1.0, 0)]            # the blocker is not in a pack
    assert packed.water_z(100, 100) == 250 and packed.water_z(2000, 100) is None
    xs, ys = np.array([1000.0, 2000.0, 9999.0]), np.array([600.0, 600.0, 600.0])
    np.testing.assert_allclose(packed.ground_z_many(xs, ys), full.ground_z_many(xs, ys), atol=3)
    # open_map(name, root) also finds a pack in a folder of packs
    assert open_map("testmap", tmp_path / "packs").ground_z(1100, 600) == pytest.approx(225, abs=3)


def test_pack_with_a_real_scan_folder_of_zsp(tmp_path):
    root = tmp_path / "scans"; root.mkdir()
    grid = _scan(root)
    store = root / "simplified" / "store" / grid.name
    store.mkdir(parents=True)
    for p in grid.glob("*.zmp"):
        (store / (p.stem + ".zsp")).write_bytes(zsp.encode(zsp.Tile(p), 5)[0])
    build(root, tmp_path / "packs", ["testmap"])
    assert json.loads((tmp_path / "packs" / "manifest.json").read_text())["maps"]["testmap"]["tiles"] == 2
    assert Terrain(tmp_path / "packs" / "testmap.atp").spawn_z(1000, 600, "Raptor") == pytest.approx(301, abs=8)


@pytest.fixture
def published(tmp_path, monkeypatch):
    """A built pack 'published' at a file:// URL, an empty cache and the manifest pointing at it."""
    root = tmp_path / "scans"; root.mkdir()
    _scan(root)
    site = tmp_path / "site"
    man = build(root, site, ["testmap"], base_url=site.as_uri())
    mf = tmp_path / "manifest.json"
    mf.write_text(json.dumps(man))
    monkeypatch.setattr(data, "MANIFEST", mf)
    cache = tmp_path / "cache"
    monkeypatch.setattr(data, "cache_dir", lambda: cache)
    for k in ("ARKPARSE_TERRAIN_DIR", "ARKPARSE_TERRAIN_URL", "ARKPARSE_TERRAIN_OFFLINE"):
        monkeypatch.delenv(k, raising=False)
    return site, cache, mf


def test_open_map_downloads_once_then_uses_the_cache(published):
    site, cache, _mf = published
    t = open_map("testmap")
    assert t.ground_z(1100, 600) == pytest.approx(225, abs=3) and t.water_z(100, 100) == 250
    assert (cache / "testmap.atp").read_bytes() == (site / "testmap.atp").read_bytes()
    (site / "testmap.atp").unlink()                             # "offline": the cache is enough now
    assert open_map("testmap").ground_z(2000, 600) == 5000
    assert data.available()["testmap"]["cached"]


def test_bad_download_is_rejected_and_not_cached(published):
    site, cache, mf = published
    man = json.loads(mf.read_text())
    man["maps"]["testmap"]["sha256"] = hashlib.sha256(b"something else").hexdigest()
    mf.write_text(json.dumps(man))
    with pytest.raises(TerrainUnavailable, match="expected"):
        open_map("testmap")
    assert not list(cache.glob("*"))                            # no partial or bad file left behind


def test_unknown_map_offline_and_override_folder(published, monkeypatch, tmp_path):
    site, cache, _mf = published
    with pytest.raises(TerrainUnavailable, match="no terrain pack"):
        open_map("nomap")
    monkeypatch.setenv("ARKPARSE_TERRAIN_OFFLINE", "1")
    with pytest.raises(TerrainUnavailable, match="downloads are off"):
        open_map("testmap")
    monkeypatch.setenv("ARKPARSE_TERRAIN_DIR", str(site))      # a local folder of packs wins, offline too
    assert open_map("testmap").ground_z(2000, 600) == 5000
    assert not cache.exists()


def test_url_override(published, monkeypatch, tmp_path):
    site, cache, mf = published
    man = json.loads(mf.read_text()); man["base_url"] = "https://example.invalid/x"
    mf.write_text(json.dumps(man))
    monkeypatch.setenv("ARKPARSE_TERRAIN_URL", site.as_uri())
    assert open_map("testmap").ground_z(2000, 600) == 5000


def test_the_fine_pack_is_only_used_when_asked_for(published, monkeypatch, tmp_path):
    site, cache, mf = published
    with pytest.raises(TerrainUnavailable, match="no fine terrain pack"):
        open_map("testmap", fine=True)                          # never the coarser one instead
    f = site / "testmap_fine.atp"
    tiles = [zsp.load(p) for p in sorted((tmp_path / "scans" / "testmap_4m_grid").glob("tile_*.zmp"))]
    pack.write_pack(f, "testmap", tiles, 400.0, tiles[0].x0, tiles[0].y0, extra={"which": "fine"})
    man = json.loads(mf.read_text())
    man["maps"]["testmap"]["fine"] = {"file": f.name, "size": f.stat().st_size, "sha256": data.sha256(f), "tiles": len(tiles)}
    mf.write_text(json.dumps(man))
    assert not data.available()["testmap"]["fine"]["cached"]
    assert open_map("testmap", fine=True)._pack.head["which"] == "fine"
    assert data.available()["testmap"]["fine"]["cached"] and not data.available()["testmap"]["cached"]
    assert "which" not in open_map("testmap")._pack.head
    assert open_map("testmap", site, fine=True)._pack.head["which"] == "fine"          # a folder of packs
    f.unlink()
    with pytest.raises(FileNotFoundError, match="fine"):
        open_map("testmap", site, fine=True)
