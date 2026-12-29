"""
Ground height lookups over a folder of terrain scan tiles (``.zsp`` or full-detail ``.zmp``).

    from arkparse.terrain import open_map
    t = open_map("astraeos", r"D:\\ARK servers\\Ascended\\terrain_scans")
    t.ground_z(x, y)              # highest walkable surface (bilinear), or None
    t.ground_z(x, y, below=z)     # walkable surface just below z (caves, under bridges, Genesis' lower world)
    t.floors(x, y)                # every surface in the column: [(z, walkable_or_nz, kind)], top first
    t.water_z(x, y, z=None)       # water surface over that point, or None
    t.cave_floor(x, y, z)         # the whole floor of the cave that point is in
    t.spawn_z(x, y, "Raptor")     # ground + the species' measured standing gap

Coordinates are world cm. Tiles are decoded on first use and kept in an LRU (``cache`` tiles, ``cache_mb``).
For many points use the batch lookups (``ground_z_many``, ``probe``): they visit each tile once and decode several at a time. With .zsp tiles the second value of a floor is the walkable flag (1.0 / 0.0).
Accuracy (Astraeos wild dinos): 78 % within +-25 cm of their species gap; bilinear beats nearest-cell 5-10x.
"""
from __future__ import annotations

import itertools
import json
import math
import os
import threading
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple, Union

import numpy as np

from .seas import SEA_LEVEL, Sea, read_seas, sea_z, seas_of
from .zsp import header, load

#: Measured gap (cm) between a standing creature's location and the ground under it.
SPECIES_GAP_CM: Dict[str, float] = {"Ant": 41, "Compy": 41, "Dimorph": 45, "Dilo": 61, "Raptor": 101,
                                    "Saber": 101, "Stag": 112, "Scorpion": 151, "Trike": 191, "Mammoth": 351}

#: Volumes the scans list with the water although they hold none: spawn zones, fog, waterfalls, acid, waterline controls.
_NOT_WATER = ("NPCZoneManager", "FogCube", "Waterfall", "WaterSimulationManager", "Hazard_Acid", "Waterline")
_TALL_CM = 25_000.0          # a box this tall is a rough one around something else (or spans the world): no proof of water

PathLike = Union[str, Path]


def _is_water(box: dict) -> bool:
    return bool(box.get("water", True)) and box["z1"] - box["z0"] < _TALL_CM \
        and not any(k in box.get("cls", "") for k in _NOT_WATER)


def read_water(water_json: PathLike) -> List[dict]:
    """The water of a scan: its volume boxes (``<map>_water.json``) and the drawn surfaces (``<map>_water_sheets.json``), if read."""
    f = Path(water_json)
    sheets = f.with_name(f"{f.stem}_sheets.json")
    return json.loads(f.read_text()) + (json.loads(sheets.read_text()) if sheets.is_file() else [])


class Terrain:
    """Height lookups over one map's tiles (see the module docstring)."""

    def __init__(self, folder: PathLike, sea_level: Optional[float] = None, water_json: Optional[PathLike] = None,
                 walkable_nz: float = 0.7, cache: int = 256, tile_cache: Optional[PathLike] = None, cache_mb: float = 400,
                 seas: Optional[Sequence[Sea]] = None):
        """seas: the open seas (``seas_of``); without them one sea at sea_level, everywhere. cache, cache_mb: how many decoded tiles to keep, and how much memory they may take (a whole map is 80-350 MB)."""
        folder = Path(folder)
        self._pack = None
        water = None
        if folder.is_file():                 # a terrain pack (.atp): tiles, sea level and water in one file
            from .pack import PackSource
            self._pack = PackSource(folder)
            self.step, self.x0, self.y0 = self._pack.step, self._pack.x0, self._pack.y0
            self.idx = dict(self._pack.idx)
            if sea_level is None:
                sea_level = self._pack.head.get("sea_level")
                if seas is None:             # packs from before 2026-12-23 hold one level only
                    own = self._pack.head.get("seas")
                    seas = read_seas(own) if own is not None else seas_of(self._pack.head.get("map", "")) or None
            water = self._pack.head.get("water") or []
            tile_cache = None
        else:
            paths = sorted(folder.glob("tile_*.zsp")) or sorted(folder.glob("tile_*.zmp"))
            if not paths:
                raise FileNotFoundError(f"no tile_*.zsp or tile_*.zmp in {folder}")
            heads = {p: header(p) for p in paths}
            self.step = next(iter(heads.values()))[6]
            self.x0 = min(h[0] for h in heads.values())
            self.y0 = min(h[1] for h in heads.values())
            # tiles keyed by their first grid cell; a tile's size is its nx, ny (edge tiles may be smaller)
            self.idx = {}
            for p, (x0, y0, _x1, _y1, nx, ny, _s) in heads.items():
                self.idx[(round((x0 - self.x0) / self.step), round((y0 - self.y0) / self.step))] = (p, nx, ny)
        self.folder = folder
        self._cols = sorted({k[0] for k in self.idx})
        self._rows = sorted({k[1] for k in self.idx})
        self._loaded: "OrderedDict[Tuple[int, int], object]" = OrderedDict()
        self._cache, self._cache_bytes = cache, cache_mb * 1e6
        self._bytes, self._sizes, self._lock = 0, {}, threading.Lock()
        # decoded tiles as uncompressed .npz (a .zsp decodes in ~0.3 s, the .npz loads in a few ms)
        self.tile_cache = Path(tile_cache) if tile_cache else None
        if seas is None:
            seas = () if sea_level is None else (Sea(sea_level),)
        self.seas = tuple(seas)
        self.sea_level = sea_level if sea_level is not None else next((s.z for s in self.seas if s.above is None), None)
        self.walkable = walkable_nz
        if water_json:
            water = read_water(water_json)
        self.water = [w for w in (water or []) if _is_water(w)]

    def _load(self, path):
        if self._pack is not None:
            return self._pack.load(path)
        if self.tile_cache is None:
            return load(path)
        st = path.stat()
        f = self.tile_cache / f"{path.stem}_{st.st_size}_{int(st.st_mtime)}.npz"
        if f.exists():
            try:
                with np.load(f) as d:
                    return _Cols(int(d["nx"]), d["z"], d["nz"], d["kind"], d["offsets"])
            except (OSError, ValueError, KeyError):
                pass
        t = load(path)
        try:
            self.tile_cache.mkdir(parents=True, exist_ok=True)
            # an own name per writer: two processes may cache the same tile at once
            tmp = f.with_name(f"{f.stem}.{os.getpid()}.{threading.get_ident()}.tmp.npz")
            try:
                np.savez(tmp, nx=t.nx, z=t.z, nz=t.nz, kind=t.kind, offsets=t.offsets)
                tmp.replace(f)
            finally:
                tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return t

    def _tile(self, key):
        with self._lock:
            t = self._loaded.get(key)
            if t is not None:
                self._loaded.move_to_end(key)
                return t
        t = self._load(self.idx[key][0])                        # outside the lock: several can decode at once
        size = sum(getattr(t, k).nbytes for k in ("z", "nz", "kind", "offsets"))
        with self._lock:
            if key not in self._loaded:
                self._loaded[key] = t; self._bytes += size; self._sizes[key] = size
            while len(self._loaded) > 1 and (len(self._loaded) > self._cache or self._bytes > self._cache_bytes):
                old, _t = self._loaded.popitem(last=False); self._bytes -= self._sizes.pop(old)
        return t

    @staticmethod
    def _start(starts: List[int], g: int) -> Optional[int]:
        lo, hi, best = 0, len(starts) - 1, None
        while lo <= hi:                      # last start <= g
            mid = (lo + hi) // 2
            if starts[mid] <= g:
                best = starts[mid]; lo = mid + 1
            else:
                hi = mid - 1
        return best

    def _col(self, gi: int, gj: int):
        ti, tj = self._start(self._cols, gi), self._start(self._rows, gj)
        if ti is None or tj is None or (ti, tj) not in self.idx:
            return None
        _p, nx, ny = self.idx[(ti, tj)]
        if not (gi < ti + nx and gj < tj + ny):
            return None
        t = self._tile((ti, tj))
        k = (gj - tj) * t.nx + (gi - ti)
        return t, t.offsets[k], t.offsets[k + 1]

    def _pick(self, gi: int, gj: int, below: Optional[float]) -> Optional[float]:
        c = self._col(gi, gj)
        if not c:
            return None
        t, a, b = c
        for q in range(a, b):
            if t.kind[q] == 3 or t.nz[q] < self.walkable:
                continue
            if below is None or t.z[q] <= below + 30:
                return float(t.z[q])
        return None

    def ground_z(self, x: float, y: float, below: Optional[float] = None) -> Optional[float]:
        """Highest walkable surface at (x, y), or the first one under `below`; bilinear between the four
        nearest cells when they are one surface (within 3 m), else the nearest cell. None if nothing."""
        fx = (x - self.x0) / self.step - .5
        fy = (y - self.y0) / self.step - .5
        i, j = math.floor(fx), math.floor(fy)
        ax, ay = fx - i, fy - j
        v = [self._pick(i + di, j + dj, below) for dj in (0, 1) for di in (0, 1)]
        if all(s is not None for s in v) and max(v) - min(v) < 300:
            return (v[0] * (1 - ax) + v[1] * ax) * (1 - ay) + (v[2] * (1 - ax) + v[3] * ax) * ay
        return self._pick(round(fx), round(fy), below)

    def floors(self, x: float, y: float) -> List[Tuple[int, float, int]]:
        """Every surface in the cell at (x, y), top first: (z cm, normal z or walkable flag, kind).
        Kinds: 0 landscape, 1 mesh, 2 foliage, 3 blocker/volume (never ground), 4 other."""
        c = self._col(int((x - self.x0) // self.step), int((y - self.y0) // self.step))
        if not c:
            return []
        t, a, b = c
        return [(int(t.z[q]), float(t.nz[q]), int(t.kind[q])) for q in range(a, b)]

    def water_z(self, x: float, y: float, z: Optional[float] = None) -> Optional[float]:
        """Water surface over (x, y): of a lake or river (the one that holds z, when z is given), else of the sea there
        when the ground lies under it; None on dry land. Water volumes overlap and reach over the water, so with z the
        lowest surface the game draws (boxes with ``sheet``) counts before the tops of the volumes."""
        g = self.ground_z(x, y)
        best = None
        if z is not None:
            best = min((w["z1"] for w in self.water if w.get("sheet") and w["x0"] <= x <= w["x1"] and w["y0"] <= y <= w["y1"]
                        and w["z0"] <= z <= w["z1"]), default=None)
            if best is not None:
                return best
        for w in self.water:
            if w["x0"] <= x <= w["x1"] and w["y0"] <= y <= w["y1"] \
                    and (g is None or g < w["z1"] if z is None else w["z0"] <= z <= w["z1"]):
                best = w["z1"] if best is None else max(best, w["z1"])
        sea = sea_z(self.seas, x, y, g if z is None else z)
        if sea is not None and (z is None or best is None and z <= sea) and (g is None or g < sea):
            best = sea if best is None else max(best, sea)
        return best

    def cave_floor(self, x: float, y: float, z: float, step_cm: float = 350, most: int = 100_000) -> np.ndarray:
        """
        The floor of the cave that (x, y, z) is in, as an array of (x, y, z) points, one per grid cell: everything
        you can walk to from there while staying under rock, with steps of at most step_cm between two cells. It
        ends at the entrances. Empty when the floor under the point has nothing above it. At most `most` points.
        """
        def floors(gi, gj):
            """Walkable heights in a cell with something solid over them, and room to stand."""
            c = self._col(gi, gj)
            out, above = [], None
            for q in range(c[1], c[2]) if c else ():
                t, height = c[0], int(c[0].z[q])
                if t.kind[q] in (2, 3):
                    continue
                if above is not None and above - height > 200 and t.nz[q] >= self.walkable:
                    out.append(height)
                above = height
            return out

        gi, gj = int((x - self.x0) // self.step), int((y - self.y0) // self.step)
        first = next((f for f in floors(gi, gj) if f <= z + 100), None)
        if first is None:
            return np.zeros((0, 3))
        seen, todo = {(gi, gj, first)}, deque([(gi, gj, first)])
        while todo and len(seen) < most:
            i, j, height = todo.popleft()
            for a, b in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
                near = min(floors(a, b), key=lambda f: abs(f - height), default=None)
                if near is not None and abs(near - height) <= step_cm and (a, b, near) not in seen:
                    seen.add((a, b, near)); todo.append((a, b, near))
        found = np.array(sorted(seen), float)
        return np.stack([self.x0 + (found[:, 0] + .5) * self.step, self.y0 + (found[:, 1] + .5) * self.step, found[:, 2]], 1)

    # ---------------------------------------------------------------- batch lookups --
    def _each(self, keys):
        """(key, tile) for each key. Tiles that still have to be decoded are decoded a few at a time on threads."""
        with self._lock:
            missing = [k for k in keys if k not in self._loaded]
        if len(missing) < 2:
            for k in keys:
                yield k, self._tile(k)
            return
        n = min(8, os.cpu_count() or 1, len(missing))
        with ThreadPoolExecutor(n) as ex:
            ahead, todo = deque(), iter(keys)
            for k in itertools.islice(todo, 2 * n):
                ahead.append((k, ex.submit(self._tile, k)))
            while ahead:
                k, f = ahead.popleft(); t = f.result()
                for q in itertools.islice(todo, 1):
                    ahead.append((q, ex.submit(self._tile, q)))
                yield k, t

    def _pick_batch(self, asks) -> List[np.ndarray]:
        """
        Vectorised _pick for several lookups at once, each (gi, gj, below or None, solid): the first walkable surface per
        cell (under below + 30 cm when given), NaN if none; solid takes any surface that is not a blocker or foliage,
        walkable or not. Every tile is visited once for all of them, however many tiles the points are spread over.
        """
        sizes = [len(a[0]) for a in asks]
        out = np.full(sum(sizes), np.nan)
        parts = np.cumsum(sizes)[:-1]
        if not len(out):
            return np.split(out, parts)
        gi, gj = np.concatenate([a[0] for a in asks]), np.concatenate([a[1] for a in asks])
        lim = np.concatenate([np.full(n, np.inf) if a[2] is None else np.asarray(a[2], float) + 30 for a, n in zip(asks, sizes)])
        solid = np.repeat([bool(a[3]) for a in asks], sizes)
        cols, rows = np.asarray(self._cols), np.asarray(self._rows)
        ci = np.searchsorted(cols, gi, side="right") - 1
        cj = np.searchsorted(rows, gj, side="right") - 1
        tid = np.where((ci >= 0) & (cj >= 0), ci * len(rows) + cj, -1)
        order = np.argsort(tid, kind="stable")                  # points tile by tile
        ids, first = np.unique(tid[order], return_index=True)
        groups = {}
        for i, sel in zip(ids.tolist(), np.split(order, first[1:])):
            key = (int(cols[i // len(rows)]), int(rows[i % len(rows)])) if i >= 0 else None
            if key in self.idx:
                groups[key] = sel
        for key, t in self._each(list(groups)):
            sel = groups[key]
            _p, nx, ny = self.idx[key]
            li, lj = gi[sel] - key[0], gj[sel] - key[1]
            inside = (li < nx) & (lj < ny)
            sel, k = sel[inside], (lj * t.nx + li)[inside]
            q, b = t.offsets[k].astype(np.int64), t.offsets[k + 1]
            while True:                                         # one surface further down per round, for those still looking
                live = q < b
                if not live.all():
                    sel, q, b = sel[live], q[live], b[live]
                if not len(sel):
                    break
                kind, z = t.kind[q], t.z[q]
                good = (kind != 3) & np.where(solid[sel], kind != 2, t.nz[q] >= self.walkable) & (z <= lim[sel])
                out[sel[good]] = z[good]
                left = ~good
                sel, q, b = sel[left], q[left] + 1, b[left]
        return np.split(out, parts)

    def _ground_asks(self, xs, ys, below):
        """The five lookups of a bilinear ground height, and how to put their results together."""
        fx = (xs - self.x0) / self.step - .5
        fy = (ys - self.y0) / self.step - .5
        i, j = np.floor(fx).astype(np.int64), np.floor(fy).astype(np.int64)
        ax, ay = fx - i, fy - j
        asks = [(i + di, j + dj, below, False) for dj in (0, 1) for di in (0, 1)]
        asks.append((np.rint(fx).astype(np.int64), np.rint(fy).astype(np.int64), below, False))

        def join(v):
            a, b, c, d, near = v
            bil = (a * (1 - ax) + b * ax) * (1 - ay) + (c * (1 - ax) + d * ax) * ay
            hi, lo = np.maximum(np.maximum(a, b), np.maximum(c, d)), np.minimum(np.minimum(a, b), np.minimum(c, d))
            with np.errstate(invalid="ignore"):
                return np.where(hi - lo < 300, bil, near)       # one missing corner makes hi - lo NaN: the nearest cell
        return asks, join

    def ground_z_many(self, xs, ys, below=None) -> np.ndarray:
        """ground_z for many points at once (arrays, cm); NaN where there is no ground."""
        xs, ys = np.asarray(xs, float), np.asarray(ys, float)
        bl = None if below is None else np.broadcast_to(np.asarray(below, float), xs.shape)
        asks, join = self._ground_asks(xs, ys, bl)
        return join(self._pick_batch(asks))

    def probe(self, xs, ys, zs, air_cm: float = 300, under_cm: float = 300) -> dict:
        """
        Where are these points relative to the terrain? Per point (arrays, cm): `ground` (the walkable
        surface under it, z + 1.5 m allowed for creatures sunk into the ground), `top` (highest walkable
        surface), `agl` (height above that ground) and `verdict`: 0 ok, 1 air (more than air_cm above the
        ground: flying, swimming, on a structure), 2 under (no ground within under_cm below and below the
        top surface, with solid terrain under it too: under the map or wedged in rock), 3 off (no terrain
        here, or nothing at all under the point: a gap in the scan).
        """
        xs, ys, zs = (np.asarray(v, float) for v in (xs, ys, zs))
        under_it, join = self._ground_asks(xs, ys, zs + 150)
        highest, _ = self._ground_asks(xs, ys, None)
        got = self._pick_batch([*under_it, *highest, (*under_it[4][:2], zs + 150, True)])
        ground, top, floor = join(got[:5]), join(got[5:10]), got[10]      # floor: anything solid under the point
        agl = zs - ground
        verdict = np.zeros(len(xs), np.int8)
        has = ~np.isnan(ground)
        verdict[has & (agl > air_cm)] = 1
        sunk = ~has | (agl > under_cm)
        under = sunk & (zs < top - under_cm) & ~np.isnan(floor)
        verdict[under] = 2
        verdict[np.isnan(top) | (~has & np.isnan(floor))] = 3
        return {"ground": ground, "top": top, "agl": agl, "verdict": verdict}

    def spawn_z(self, x: float, y: float, species: Optional[str] = None, below: Optional[float] = None,
                default_gap: float = 100.0) -> Optional[float]:
        """Where to put a creature (or a player: no species) standing at (x, y): ground + the species'
        measured gap (SPECIES_GAP_CM, matched by name part), else ground + default_gap. None off the scan."""
        g = self.ground_z(x, y, below)
        if g is None:
            return None
        gap = default_gap
        if species:
            low = species.lower()
            for name, cm in SPECIES_GAP_CM.items():
                if name.lower() in low:
                    gap = cm
                    break
        return g + gap


class _Cols:
    """A tile's columns loaded from the decoded-tile cache (the attributes lookups use)."""
    __slots__ = ("nx", "z", "nz", "kind", "offsets")

    def __init__(self, nx, z, nz, kind, offsets):
        self.nx, self.z, self.nz, self.kind, self.offsets = nx, z, nz, kind, offsets


def map_dir(name: str, root: PathLike) -> Optional[Path]:
    """The folder to read `name`'s tiles from: the compact storage level (``simplified/store``) when it
    holds every tile, else the full-detail scan; None without a scan."""
    root = Path(root)
    full = root / f"{name}_4m_grid"
    n = len(list(full.glob("tile_*.zmp"))) if full.is_dir() else 0
    if not n:
        return None
    store = root / "simplified" / "store" / full.name
    if store.is_dir() and len(list(store.glob("tile_*.zsp"))) == n:
        return store
    return full


def open_map(name: str, root: Optional[PathLike] = None, cache: int = 256, tile_cache: Optional[PathLike] = None,
             fetch: bool = True, fine: bool = False) -> Terrain:
    """
    A Terrain for map `name` (``astraeos``, ``theisland``, ...) with its water volumes and sea level.

    With `root`: a terrain_scans folder (``<name>_4m_grid`` scans, read in full detail) or a folder of
    packs (``<name>.atp``). Without it: the map's pack from ``ARKPARSE_TERRAIN_DIR``, the user cache, or a
    download on first use (``arkparse.terrain.data``; raises TerrainUnavailable when there is none).

    fine: the map's fine pack (``<name>_fine.atp``, columns 2 m apart instead of 4 m): closer on steps, walls and rocks,
    three to four times the download. An error when there is none, never the coarser one in its place.
    """
    from .data import file_name, pack_path
    if root is None:
        return Terrain(pack_path(name, fetch=fetch, fine=fine), cache=cache)
    if fine:
        pack = Path(root) / file_name(name, True)
        if not pack.is_file():
            raise FileNotFoundError(f"no fine terrain pack for {name!r} in {root}")
        return Terrain(pack, cache=cache)
    folder = map_dir(name, root)
    if folder is None:
        pack = Path(root) / f"{name}.atp"
        if pack.is_file():
            return Terrain(pack, cache=cache)
        raise FileNotFoundError(f"no terrain scan or pack for {name!r} in {root}")
    water = Path(root) / f"{name}_water.json"
    return Terrain(folder, seas=seas_of(name), water_json=water if water.is_file() else None, cache=cache,
                   tile_cache=tile_cache)
