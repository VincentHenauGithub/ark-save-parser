"""arkparse.terrain.view: the adaptive mesh, what a view accepts, and the page it writes."""
import json
import re
from collections import Counter

import numpy as np
import pytest

from arkparse.terrain import Terrain, TerrainView, view

from test_lookup import _scan


def _hills(n=65):
    j, i = np.mgrid[0:n, 0:n]
    return (800 * np.sin(i / 7) * np.cos(j / 5) + np.where((i > 40) & (j > 40), 3000, 0)).astype(np.float32)


def test_mesh_covers_the_grid_without_cracks():
    G = _hills()
    i, j, z, T = view.build_mesh(G, 400.0, lambda _r, _c: 1000.0, triangles=100_000)
    assert 100 < len(T) < 2 * 64 * 64                                     # fewer triangles than the full grid
    assert (z == G[j, i]).all()
    x, y = i[T], j[T]
    area = np.abs((x[:, 1] - x[:, 0]) * (y[:, 2] - y[:, 0]) - (x[:, 2] - x[:, 0]) * (y[:, 1] - y[:, 0])) / 2
    assert area.min() > 0 and area.sum() == 64 * 64
    edges = Counter(tuple(sorted(e)) for t in T.tolist() for e in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])))
    for (a, b), n in edges.items():                                 # two triangles per edge, one along the border
        border = (i[a] == i[b] and i[a] in (0, 64)) or (j[a] == j[b] and j[a] in (0, 64))
        assert n == (1 if border else 2)


def test_mesh_keeps_to_its_budget_and_leaves_holes_open():
    G = _hills()
    assert len(view.build_mesh(G, 400.0, lambda _r, _c: 1.0, triangles=1000)[3]) <= 1010
    G[20:30, 20:30] = np.nan
    i, j, z, T = view.build_mesh(G, 400.0, lambda _r, _c: 50.0, triangles=100_000)
    assert not np.isnan(z).any()
    mid_i, mid_j = i[T].mean(1), j[T].mean(1)
    assert not ((mid_i > 20) & (mid_i < 29) & (mid_j > 20) & (mid_j < 29)).any()


def test_page_holds_what_was_added(tmp_path, monkeypatch):
    monkeypatch.setattr(view, "_DEPTH", 5)
    t = Terrain(_scan(tmp_path), sea_level=-100)
    v = TerrainView(t, "Test <view>")
    v.points([(1000, 600, 200), (1400, 600, 300)], label=["</script>", "b"])
    v.route([(1000, 600, 200), (1400, 600, 300)], "way")
    v.box((1000, 600, 200), (300, 300, 400), yaw=90)
    page = v.save(tmp_path / "out" / "view.html").read_text(encoding="utf-8")
    assert page.count("</script>") == 2 and "<title>Test &lt;view&gt;</title>" in page
    assert not re.search(r'(src|href)="https?:', page)               # works without internet
    scene = json.loads(re.search(r'type="application/json">(.*?)</script>', page, re.S)[1])
    assert scene["points"][0]["labels"] == ["</script>", "b"] and scene["routes"][0]["name"] == "way"
    ring, z0, z1 = scene["shapes"][0]["at"][0]
    assert (z0, z1) == (200, 600) and min(p[0] for p in ring) == pytest.approx(850)
    assert scene["water"][0][4] == -100


def test_view_refuses_what_it_cannot_draw(tmp_path):
    v = TerrainView(Terrain(_scan(tmp_path)))
    with pytest.raises(ValueError, match="without gaps"):
        v.points([(0, 0, float("nan"))])
    with pytest.raises(ValueError, match="1 labels for 2 points"):
        v.points([(0, 0, 0), (1, 1, 1)], label=["a"])
    with pytest.raises(ValueError, match="#ffb020"):
        v.route([(0, 0, 0), (1, 1, 1)], color="red")


def test_a_sea_with_an_edge_is_drawn_up_to_it():
    from arkparse.terrain.seas import Sea
    sea = Sea(-100, (([[0, 0], [600, 0], [600, 1000], [0, 1000]], [[200, 400], [400, 400], [400, 600], [200, 600]]),))
    sheets = view._sheets(sea, [0, 0, 1000, 1000], 100)
    assert sorted(sheets) == [[0, 0, 600, 400, -100], [0, 400, 200, 600, -100], [0, 600, 600, 1000, -100], [400, 400, 600, 600, -100]]
    assert view._sheets(Sea(5), [0, 0, 10, 10], 1) == [[0, 0, 10, 10, 5]]
