"""
A small 3D view of the terrain, for looking at what your code works with.

    from arkparse.terrain import TerrainView, open_map
    t = open_map("theisland")
    view = TerrainView(t, "Two spots")
    view.points([(x, y, t.ground_z(x, y))], label="here")
    view.route(path)                    # a line through (x, y, z) points
    view.box((x, y, z), (300, 300, 400))
    view.base(base)                     # a CorpusBase: read_export(folder), generate_main(...).as_corpus_base()
    view.cave(t.cave_floor(x, y, z))    # a cave's floor; the land above it becomes see-through
    view.show()                         # opens it in your browser; save("file.html") only writes it

The result is one web page with everything in it: it needs no internet, no server and no extra packages,
and you can send it to someone. The land is one mesh, fine around what you added and coarser further away.
A minimap (the map's own picture, when arkparse has it) shows the same things.

``below`` (cm) leaves out everything above that height: to look at the lower of Genesis' two worlds
(``below=100000``), say. The sea is left out then. A view covers at most 16 x 16 km, around what you added; only parts of the
biggest maps' edges fall outside that.
"""
from __future__ import annotations

import base64
import gzip
import io
import json
import math
import re
import tempfile
import webbrowser
from html import escape
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple, Union

import numpy as np

from .lookup import Terrain
from .seas import Sea

Point = Tuple[float, float, float]
_DEPTH = 12                     # the mesh is built on a square of 2^12 cells
_SEPARATE_CM = 100_000.0        # surfaces this far apart in height are separate worlds, not a cliff
_LID_CM = 30_000.0              # a steep surface this far above the next one is a ceiling
_HOLE_CM = 2_000.0              # how much detail the edge of a hole gets: as much as a cliff this high
_CUT_CM = 5_000.0               # the same with the top cut off, where neighbours are often different floors
_SQUARE = 12.0                  # the mesh's squares are at most about this many times the allowed error wide
_PALETTE = ("#ffb020", "#4cc9f0", "#ff5d8f", "#80ed99", "#c77dff", "#f8f9fa")


# ------------------------------------------------------------------ mesh --
def surface_grid(t: Terrain, gi0: int, gj0: int, n: int, below: Optional[float] = None) -> np.ndarray:
    """Heights (cm) of n x n columns from cell (gi0, gj0): each column's highest solid surface (not above
    `below`), steep or not. NaN where there is none."""
    out = np.full((n, n), np.nan, np.float32)
    keys = [k for k, (_p, nx, ny) in t.idx.items()
            if k[0] < gi0 + n and k[0] + nx > gi0 and k[1] < gj0 + n and k[1] + ny > gj0]
    for key, tile in t._each(keys):
        _p, nx, ny = t.idx[key]
        use = (tile.kind != 2) & (tile.kind != 3)
        if below is not None:
            use &= tile.z <= below
        surfaces = np.nonzero(use)[0]
        column = np.repeat(np.arange(nx * ny), np.diff(tile.offsets))[surfaces]
        column, first = np.unique(column, return_index=True)            # surfaces are stored top first
        # a lid far above the ground that nobody can stand on (Genesis' ceiling) isn't the land: take the next surface
        after = np.minimum(first + 1, np.r_[first[1:], len(surfaces)] - 1)
        top, below_it = surfaces[first], surfaces[after]
        lid = (tile.nz[top] < t.walkable) & (tile.z[top] - tile.z[below_it] > _LID_CM)
        top = np.where(lid, below_it, top)
        Z = np.full(nx * ny, np.nan, np.float32)
        Z[column] = tile.z[top]
        i0, j0 = max(key[0], gi0), max(key[1], gj0)
        i1, j1 = min(key[0] + nx, gi0 + n), min(key[1] + ny, gj0 + n)
        out[j0 - gj0:j1 - gj0, i0 - gi0:i1 - gi0] = \
            Z.reshape(ny, nx)[j0 - key[1]:j1 - key[1], i0 - key[0]:i1 - key[0]]
    return out


def _errors(G: np.ndarray, step: float, tolerance) -> np.ndarray:
    """
    Per grid point, how much the mesh needs it: how far the land there is from the straight line between
    the two points it would be interpolated from, as a multiple of tolerance(rows, columns). A point is at
    least as needed as the points that hang on it, so any cut-off gives a mesh without cracks.
    """
    size = G.shape[0] - 1
    E = np.zeros(G.shape, np.float32)
    hole = np.isnan(G)

    def err(at, a, b):
        with np.errstate(invalid="ignore"):
            e = np.abs(G[at] - (G[a] + G[b]) / 2) / tolerance(*at)
        mixed = (hole[at] != hole[a]) | (hole[at] != hole[b])           # the edge of a hole counts like a cliff
        # flat land gets a grid too, so the wires show its shape and distance
        e = np.maximum(np.nan_to_num(e), h * step / _SQUARE / tolerance(*at))
        return np.where(mixed, _HOLE_CM / tolerance(*at), np.where(hole[at], 0, e)).astype(np.float32)

    h = 1
    while h < size:
        mid, lo, hi = slice(h, None, 2 * h), slice(0, -1, 2 * h), slice(2 * h, None, 2 * h)
        whole = slice(0, None, 2 * h)
        # the middle of a square's sides
        for at, a, b in (((whole, mid), (whole, lo), (whole, hi)), ((mid, whole), (lo, whole), (hi, whole))):
            e = err(at, a, b)
            if h > 1:                                                   # the (up to four) quarter centres around it
                q = h // 2
                C = np.pad(E[q::h, q::h], 1)                            # centres, a border of zeros around them
                rows = np.arange(at[0].start or 0, size + 1, 2 * h) // h
                cols = np.arange(at[1].start or 0, size + 1, 2 * h) // h
                for dj in (0, 1):
                    for di in (0, 1):
                        e = np.maximum(e, C[np.ix_(rows + dj, cols + di)])
            E[at] = e
        # the middle of the squares: their diagonal runs one way or the other, in turns
        m = (mid, mid)
        one, two = err(m, (lo, lo), (hi, hi)), err(m, (lo, hi), (hi, lo))
        n = one.shape[0]
        e = np.where(np.add.outer(np.arange(n), np.arange(n)) % 2 == 0, one, two)
        for side in ((lo, mid), (hi, mid), (mid, lo), (mid, hi)):
            e = np.maximum(e, E[side])
        E[m] = e
        h *= 2
    return E


def _triangles(E: np.ndarray, cut: float) -> np.ndarray:
    """The triangles (corner points as row * width + column) of the mesh that keeps every point with E >= cut."""
    size = E.shape[0] - 1
    W = size + 1
    flat = E.ravel()
    corner = np.array([0, size, size * W, size * W + size], np.int64)
    # long side a-b, corner c; both halves have the point halfway a-b as their corner
    a, b, c = corner[[0, 3]], corner[[3, 0]], corner[[2, 1]]
    done = []
    while len(a):
        near = np.maximum(np.abs(a // W - b // W), np.abs(a % W - b % W)) > 1
        m = (a + b) // 2
        split = near & (flat[m] >= cut)
        done.append(np.stack([a, b, c], 1)[~split])
        a, b, c, m = a[split], b[split], c[split], m[split]
        a, b, c = np.concatenate([c, b]), np.concatenate([a, c]), np.concatenate([m, m])
    return np.concatenate(done)


def build_mesh(G: np.ndarray, step: float, tolerance, triangles: int = 600_000, separate: float = _SEPARATE_CM):
    """
    Triangulate a height grid of 2^k + 1 points a side, `step` cm apart, with about `triangles` triangles at most, spent
    where the land is furthest from flat. tolerance(rows, columns): the error (cm) that is fine at a grid
    point (slices or arrays in, something that divides a block of them out). Returns columns, rows, heights
    and the triangles (vertex numbers, the long side first); holes stay open, and so do
    drops of more than `separate` cm that are also steeper than 4 to 1.
    """
    E = _errors(G, step, tolerance)
    wanted = E[E >= 0.05]                                               # finer than this can't be seen
    keep = triangles // 2                                               # each kept point adds two triangles
    cut = 0.05
    if len(wanted) > keep:
        cut = np.partition(wanted, len(wanted) - keep)[len(wanted) - keep]
        if np.count_nonzero(wanted >= cut) > keep:                      # many equal ones: leave them all out
            cut = np.nextafter(cut, np.float32(np.inf))
    T = _triangles(E, cut)
    z = G.ravel()[T]
    ok = ~np.isnan(z).any(1)
    wide = np.abs(T // G.shape[1] - T[:, [1, 2, 0]] // G.shape[1]).max(1) * step
    ok[ok] = np.ptp(z[ok], axis=1) < np.maximum(separate, 4 * wide[ok])
    used, index = np.unique(T[ok], return_inverse=True)
    return used % G.shape[1], used // G.shape[1], G.ravel()[used], index.reshape(-1, 3)


# ------------------------------------------------------------------ view --
def _sheets(sea: Sea, box: Sequence[float], step: float, rows: int = 256) -> List[list]:
    """The part of a sea within box [x0, y0, x1, y1] as rectangles [x0, y0, x1, y1, z], in strips of at least step."""
    x0, y0, x1, y1 = box
    if not sea.areas:
        return [[x0, y0, x1, y1, sea.z]]
    size = max(step, (y1 - y0) / rows, (x1 - x0) / rows)
    nx, ny = max(1, math.ceil((x1 - x0) / size)), max(1, math.ceil((y1 - y0) / size))
    wet = sea.covers(x0 + (np.arange(nx) + 0.5) * size, (y0 + (np.arange(ny) + 0.5) * size)[:, None])
    out, open_runs = [], {}
    for j in range(ny):
        edge = np.flatnonzero(np.diff(np.concatenate([[0], wet[j].astype(np.int8), [0]])))
        runs = {(int(a), int(b)) for a, b in edge.reshape(-1, 2)}
        for run in runs:                                             # the same run in the next strip makes one taller sheet
            open_runs[run] = open_runs[run] if run in open_runs else len(out)
            if open_runs[run] == len(out):
                out.append([x0 + run[0] * size, y0 + j * size, min(x1, x0 + run[1] * size), 0, sea.z])
            out[open_runs[run]][3] = min(y1, y0 + (j + 1) * size)
        open_runs = {run: open_runs[run] for run in runs}
    return out


def _b64(a: np.ndarray, dtype: str) -> str:
    return base64.b64encode(gzip.compress(a.astype(dtype).tobytes(), 6)).decode()


class TerrainView:
    """A 3D view and a minimap of what you add to it (see the module docstring). Coordinates are world cm."""

    def __init__(self, terrain: Terrain, title: str = "", below: Optional[float] = None, triangles: int = 600_000,
                 picture: Union[str, Path, None] = None):
        """picture: your own map picture, sharper than arkparse's; it has to cover latitude and longitude 0 to 100."""
        self.terrain, self.below, self.triangles, self.picture = terrain, below, triangles, picture
        self.map = terrain._pack.head["map"] if terrain._pack is not None else re.sub("_4m_grid$", "", terrain.folder.name)
        self.title = title or self.map
        self._points: List[dict] = []
        self._routes: List[dict] = []
        self._shapes: List[dict] = []
        self._caves: List[dict] = []
        self._colours = 0

    # -- adding things --
    def _colour(self, color: Optional[str]) -> str:
        if color is None:
            color = _PALETTE[self._colours % len(_PALETTE)]
            self._colours += 1
        if not re.fullmatch("#[0-9a-fA-F]{6}", color):
            raise ValueError(f"colours are written like '#ffb020', not {color!r}")
        return color

    @staticmethod
    def _xyz(points: Iterable[Sequence[float]]) -> List[List[float]]:
        out = [[round(float(v), 1) for v in p] for p in points]
        if any(len(p) != 3 or not np.isfinite(p).all() for p in out):
            raise ValueError("points are (x, y, z) in world cm, without gaps: leave out the ones without a height")
        return out

    def points(self, points: Iterable[Sequence[float]], label: Union[str, Sequence[str]] = "",
               color: Optional[str] = None) -> None:
        """Dots at (x, y, z). label: one name for the group, shown in the legend, or a list with one per point."""
        pts = self._xyz(points)
        if not isinstance(label, str) and len(label) != len(pts):
            raise ValueError(f"{len(label)} labels for {len(pts)} points")
        self._points.append({"at": pts, "color": self._colour(color), "name": label if isinstance(label, str) else "",
                             "labels": [] if isinstance(label, str) else [str(s) for s in label]})

    def route(self, points: Iterable[Sequence[float]], label: str = "", color: Optional[str] = None) -> None:
        """A line through (x, y, z) points. It is drawn as given: use enough points to follow the ground."""
        self._routes.append({"at": self._xyz(points), "color": self._colour(color), "name": label})

    def box(self, bottom: Sequence[float], size: Sequence[float], yaw: float = 0, label: str = "",
            color: Optional[str] = None) -> None:
        """A block: the (x, y, z) of its bottom's middle, its (x, y, z) size, and how far it is turned."""
        (x, y, z), (dx, dy, dz) = self._xyz([bottom, size])
        c, s = np.cos(np.radians(yaw)), np.sin(np.radians(yaw))
        ring = [[x + u * c - v * s, y + u * s + v * c]
                for u, v in ((-dx / 2, -dy / 2), (dx / 2, -dy / 2), (dx / 2, dy / 2), (-dx / 2, dy / 2))]
        self._shapes.append({"name": label, "color": self._colour(color), "at": [[ring, z, z + dz]]})

    def cave(self, floor: np.ndarray, label: str = "") -> None:
        """A cave's floor, the points of Terrain.cave_floor, coloured from its lowest to its highest part.
        Small gaps are closed (spots too steep to stand on), and its sides get low walls to show its shape."""
        t, cells = self.terrain, {}
        for x, y, z in self._xyz(floor):
            cells.setdefault((int((x - t.x0) // t.step), int((y - t.y0) // t.step)), []).append(z)
        if not cells:
            raise ValueError("this cave has no floor: is the point really in a cave?")
        def level(i, j, z, reach=500):
            """The floor of a cell that goes on from height z, or None."""
            near = min(cells.get((i, j), ()), key=lambda h: abs(h - z), default=None)
            return near if near is not None and abs(near - z) < reach else None

        sides = ((0, -1), (1, 0), (0, 1), (-1, 0))
        for _ in range(2):
            gaps = {}
            for (i, j), heights in cells.items():
                for z in heights:
                    for di, dj in sides:
                        if level(i + di, j + dj, z) is None:
                            around = [level(i + di + a, j + dj + b, z) for a, b in sides]
                            around = [h for h in around if h is not None]
                            if len(around) > 2:
                                gaps.setdefault((i + di, j + dj, round(z / 1000)), sum(around) / len(around))
            for (i, j, _z), h in gaps.items():
                if level(i, j, h) is None:
                    cells.setdefault((i, j), []).append(h)
        at = []
        for (i, j), heights in cells.items():
            for z in heights:                       # a square per cell; each corner halfway to the neighbours around it
                corners = []
                for di, dj in ((0, 0), (1, 0), (1, 1), (0, 1)):
                    around = [level(i + di - a, j + dj - b, z) for a in (0, 1) for b in (0, 1)]
                    corners.append(round(float(np.mean([h for h in around if h is not None]))))
                walls = sum(1 << k for k, (di, dj) in enumerate(sides) if level(i + di, j + dj, z) is None)
                at.append([t.x0 + i * t.step, t.y0 + j * t.step, *corners, walls])
        self._caves.append({"name": label, "color": "#ffb020", "at": at})

    def base(self, base, label: str = "Base") -> None:
        """A base (arkparse.basegen's CorpusBase) as simple blocks, coloured by what each piece is."""
        from ..basegen.render import block_of
        groups: dict = {}
        for piece in base.pieces.values():
            block, turn, (x, y, z) = block_of(piece.blueprint), piece.rotation, piece.position
            w, d = block.size
            if block.triangle:
                ring = [(w / 3 ** 0.5, 0), (-w / 12 ** 0.5, w / 2), (-w / 12 ** 0.5, -w / 2)]
            else:
                ring = [(-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2)]
            low, high = block.z if turn.tilt <= 135 else (-block.z[1], -block.z[0])         # hangs upside down
            c, s = math.cos(math.radians(turn.yaw)), math.sin(math.radians(turn.yaw))
            groups.setdefault(block.colour, []).append([[[x + u * c - v * s, y + u * s + v * c] for u, v in ring], z + low, z + high])
        for i, (colour, at) in enumerate(groups.items()):
            self._shapes.append({"name": label if i == 0 else "", "color": colour, "at": at})

    # -- what goes into the page --
    def _bounds(self) -> Optional[np.ndarray]:
        """[[x0, y0, z0], [x1, y1, z1]] around everything added."""
        at = [p for g in self._points + self._routes for p in g["at"]]
        at += [(*c, z) for g in self._shapes for ring, z0, z1 in g["at"] for c in ring for z in (z0, z1)]
        at += [(x, y, z) for g in self._caves for x, y, *corners, _walls in g["at"] for z in corners]
        return np.array([np.min(at, 0), np.max(at, 0)]) if at else None

    def _land(self):
        """The mesh, its grid's origin, and the heights it was made from."""
        t, size = self.terrain, 1 << _DEPTH
        lo = np.array([min(k[0] for k in t.idx), min(k[1] for k in t.idx)])
        hi = np.array([max(k[0] + v[1] for k, v in t.idx.items()), max(k[1] + v[2] for k, v in t.idx.items())])
        origin = np.array([t.x0, t.y0])
        box = self._bounds()
        focus = None if box is None else (box[:, :2] - origin) / t.step
        middle = (lo + hi) / 2 if focus is None else focus.mean(0)
        start = np.where(hi - lo <= size, lo, np.clip(middle - size / 2, lo, np.maximum(lo, hi - size - 1))).astype(int)
        G = surface_grid(t, int(start[0]), int(start[1]), size + 1, self.below)
        if np.isnan(G).all():
            raise ValueError(f"no terrain{'' if self.below is None else f' below {self.below:.0f}'} around there")
        if focus is None:
            def tolerance(_rows, _columns):
                return 1000.0
        else:
            # the error may grow with the distance to what is shown; at least 100 m around it counts as near
            a, b = focus[0] - start, focus[1] - start
            reach = max(25.0, float(np.max(b - a)) / 2)
            cell = np.arange(size + 1, dtype=np.float32)
            away = [np.maximum(np.maximum(a[k] - cell, cell - b[k]), 0) for k in (0, 1)]

            def tolerance(rows, columns):
                return np.maximum(10.0, 0.002 * t.step * (reach + np.hypot(away[1][rows][:, None], away[0][columns][None, :])))
        mesh = build_mesh(G, t.step, tolerance, self.triangles, _SEPARATE_CM if self.below is None else _CUT_CM)
        return mesh, origin + (start + 0.5) * t.step, G

    def _water(self, origin: np.ndarray, G: np.ndarray) -> List[list]:
        """
        Flat water sheets [x0, y0, x1, y1, z] over the land in G. The scans know water as boxes, often taller
        than the water in them, so a box is filled up to the lowest point of its rim, where it would run out.
        A rim inside another box doesn't count: there the water goes on.
        """
        t, n = self.terrain, G.shape[0]
        whole = [origin[0], origin[1], origin[0] + (n - 1) * t.step, origin[1] + (n - 1) * t.step]
        # with the top cut off, the sea would show wherever rock was cut away
        out = [] if self.below is not None else [r for s in t.seas if s.above is None for r in _sheets(s, whole, t.step)]
        boxes, seen = [], set()
        for w in t.water:
            size = tuple(round(w[k] / 100) for k in ("x0", "y0", "z0", "x1", "y1", "z1"))
            middle = (w["x0"] + w["x1"]) / 2, (w["y0"] + w["y1"]) / 2
            if size in seen or any(abs(w["z1"] - s.z) < 150 and s.at(*middle, w["z1"]) for s in t.seas):
                continue
            seen.add(size)
            i0, i1 = (int(np.clip((w[k] - origin[0]) // t.step + d, 0, n)) for k, d in (("x0", 0), ("x1", 2)))
            j0, j1 = (int(np.clip((w[k] - origin[1]) // t.step + d, 0, n)) for k, d in (("y0", 0), ("y1", 2)))
            if i1 > i0 and j1 > j0 and (self.below is None or w["z1"] <= self.below):
                boxes.append((w, i0, i1, j0, j1))
        inside = np.zeros((n, n), np.int16)
        for _w, i0, i1, j0, j1 in boxes:
            inside[j0:j1, i0:i1] += 1
        for w, i0, i1, j0, j1 in boxes:
            z = w["z1"]
            land, alone = G[j0:j1, i0:i1], inside[j0:j1, i0:i1] == 1
            rim = np.ones(land.shape, bool)
            rim[1:-1, 1:-1] = False
            spill = land[rim & alone & ~np.isnan(land)]
            if len(spill):
                z = min(z, float(spill.min()))
            if (land < z).any():
                out.append([w["x0"], w["y0"], w["x1"], w["y1"], z])
        return out

    def _picture(self):
        """The minimap: (jpeg as base64 or None, [x0, y0, x1, y1] it covers = latitude/longitude 0..100), or None."""
        from ..enums import ArkMap
        from ..parsing.struct.actor_transform import MapCoordinateParameters
        from ..utils.map_images import get_map_image_file
        ark_map = next((m for m in ArkMap if m.name.replace("_", "").lower() == self.map), None)
        if ark_map is None:
            return None
        frames = MapCoordinateParameters(ark_map).map_data
        frame = frames[0]
        if self.below is not None:                      # Genesis: the first world that isn't cut away
            frame = next((f for f in frames if f.origin.min_z < self.below), frame)
        o = frame.origin
        area = [o.min_x, o.min_y, o.max_x, o.max_y]
        try:
            from PIL import Image                       # comes with matplotlib
            with Image.open(self.picture or get_map_image_file(ark_map, frame.sub_map_name).name) as im:
                im = im.convert("RGB")
                im.thumbnail((4096, 4096))
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=85)
            return base64.b64encode(buf.getvalue()).decode(), area
        except (ImportError, FileNotFoundError):        # not every map has a picture yet
            if self.picture:
                raise
            return None, area

    def html(self) -> str:
        """The page."""
        (i, j, z, tris), origin, G = self._land()
        box = self._bounds()
        picture, area = self._picture() or (None, None)
        low, high = np.percentile(z, (1, 99))
        if box is not None and (self.below is not None or high - low > _SEPARATE_CM):
            # colours for the world or floor shown, not for all that is deep below it
            low = max(low, box[0, 2] - 20_000)
        scene = {
            "title": self.title, "map": self.map, "origin": origin.tolist(), "step": self.terrain.step,
            "i": _b64(i, "<u2"), "j": _b64(j, "<u2"), "z": _b64(z, "<f4"), "tris": _b64(tris, "<u4"),
            "zrange": [float(low), float(max(high, low + 1000))],
            "focus": None if box is None else box.tolist(), "water": self._water(origin, G),
            "points": self._points, "routes": self._routes, "shapes": self._shapes, "caves": self._caves,
            "picture": picture, "area": area,
        }
        data = json.dumps(scene, separators=(",", ":")).replace("<", "\\u003c")      # a label can't end the script
        script = Path(__file__).with_name("view.js").read_text(encoding="utf-8")
        return (f'<!doctype html><html lang="en"><meta charset="utf-8"><title>{escape(self.title)}</title><body>'
                f'<script id="scene" type="application/json">{data}</script><script>{script}</script></body></html>')

    def save(self, path: Union[str, Path]) -> Path:
        """Write the page to a file."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.html(), encoding="utf-8")
        return path

    def show(self) -> Path:
        """Open the view in your browser. The page is kept in the temp folder; its path is returned."""
        name = re.sub(r"[^a-z0-9]+", "_", self.title.lower()).strip("_") or "view"
        path = self.save(Path(tempfile.gettempdir()) / f"arkparse_{name}.html")
        print(f"Terrain view: {path}")
        webbrowser.open(path.as_uri())
        return path
