"""
Terrain packs: one compact file per map with what the lookups need (``.atp``, "ark terrain pack").

A pack keeps, per column (4 m apart in the usual packs, 2 m in the fine ones), every walkable surface (ground, cave floors, decks, walkable foliage such
as big rocks, Genesis' lower world) plus the top solid surface, with its walkable flag and kind
(0 landscape, 1 mesh, 2 foliage, 4 other). Invisible blockers, and non-walkable surfaces other than the
top solid one, are left out: ``ground_z`` (also
with ``below``) and ``spawn_z`` give the same answers as the full scan, heights within ``quant / 2``
of it. The map's sea level and water volumes travel in the same file.

Layout (little endian)::

    b"ATP1", uint32 header length, JSON header, tile blobs

The header holds the map name, step, quant (cm per z unit), x0 / y0 (the grid origin), sea_level,
seas (where the map has more than one level or an edge, ``terrain.seas``), water (volume boxes) and ``tiles``: [[gi, gj, nx, ny, offset, length], ...] (gi, gj: the tile's
first grid cell; offset from the start of the file). Each tile blob is lzma (xz) of:

    counts  uint8[ny * nx]                surfaces per column, row-major
    keys    uint8[m]                       kind * 2 + walkable, layer-major (see below)
    z       int16[m] (+ int32[escapes])    residuals in quant units, -32768 = take the next int32

Surfaces are stored by layer: layer r holds the r-th surface (from the top) of every column that has
one. Layer 0 is a full grid with holes filled from the left (then from the row below's fill), coded as
the second difference ``z[j,i] - z[j,i-1] - z[j-1,i] + z[j-1,i-1]``, so decoding is two cumulative
sums; only cells that really have a surface are kept afterwards. Deeper layers store the difference
to the surface above in the same column. A tile decodes in a few ms; only tiles that are looked up
are read.
"""
from __future__ import annotations

import json
import lzma
import struct
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple, Union

import numpy as np

MAGIC = b"ATP1"
VERSION = 1
QUANT_CM = 5
_FILTERS = [{"id": lzma.FILTER_LZMA2, "preset": 9 | lzma.PRESET_EXTREME}]
PathLike = Union[str, Path]


# ------------------------------------------------------------------ encoding --
def _select(t) -> np.ndarray:
    """Surfaces a pack keeps: every walkable one that is not a blocker (foliage too: dinos stand on big
    rocks and stumps), and each column's top solid (not foliage or blocker) surface even when steep."""
    solid = (t.kind != 2) & (t.kind != 3)
    n = t.nx * t.ny
    col = np.repeat(np.arange(n), t.counts.ravel().astype(np.int64))
    top = np.zeros(len(t.z), bool)
    si = np.nonzero(solid)[0]
    if len(si):
        sc = col[si]
        first = np.r_[True, sc[1:] != sc[:-1]]
        top[si[first]] = True
    return (t.kind != 3) & ((t.nz >= 0.7) | top)


def _fill(H: np.ndarray, have: np.ndarray) -> np.ndarray:
    """Holes take the value to their left; rows without any value copy the row below's fill."""
    ny, nx = H.shape
    idx = np.where(have, np.arange(nx)[None, :], -1)
    np.maximum.accumulate(idx, axis=1, out=idx)
    first = np.where(have.any(1), have.argmax(1), 0)            # leading holes: the row's first value
    idx = np.where(idx < 0, first[:, None], idx)
    F = np.take_along_axis(H, idx, 1)
    empty = ~have.any(1)
    if empty.any():
        F[empty] = 0
        src = np.where(~empty, np.arange(ny), -1)
        np.maximum.accumulate(src, out=src)
        ok = empty & (src >= 0)
        F[ok] = F[src[ok]]
    return F


def _pack_z(R: np.ndarray) -> bytes:
    R = R.astype(np.int64)
    big = (R < -32767) | (R > 32767)
    return np.where(big, -32768, R).astype("<i2").tobytes() + R[big].astype("<i4").tobytes()


def encode_tile(t, quant: int = QUANT_CM) -> bytes:
    """One tile (any object with nx, ny, counts, z, nz, kind like zsp.Tile / ZspTile) as a pack blob."""
    ny, nx = t.ny, t.nx
    n = nx * ny
    sel = _select(t)
    col = np.repeat(np.arange(n), t.counts.ravel().astype(np.int64))[sel]
    z = np.round(np.asarray(t.z, np.float64)[sel] / quant).astype(np.int64)
    key = (t.kind[sel].astype(np.int64) * 2 + (t.nz[sel] >= 0.7)).astype(np.uint8)
    first = np.r_[True, col[1:] != col[:-1]] if len(col) else np.zeros(0, bool)
    rank = np.arange(len(col)) - np.maximum.accumulate(np.where(first, np.arange(len(col)), 0))
    counts = np.bincount(col, minlength=n).astype(np.uint8)
    keys: List[np.ndarray] = []
    res: List[np.ndarray] = []
    above = None
    for r in range(int(rank.max()) + 1 if len(rank) else 0):
        m = rank == r
        c = col[m]                                  # ascending
        if r == 0:
            H = np.zeros(n, np.int64); have = np.zeros(n, bool)
            H[c] = z[m]; have[c] = True
            F = _fill(H.reshape(ny, nx), have.reshape(ny, nx))
            D = np.diff(np.diff(np.pad(F, ((1, 0), (1, 0))), axis=1), axis=0)
            res.append(D.ravel())
            above = F.ravel()
        else:
            res.append(z[m] - above[c])
            above = above.copy(); above[c] = z[m]
        keys.append(key[m])
    body = counts.tobytes() + (np.concatenate(keys).tobytes() if keys else b"") \
        + _pack_z(np.concatenate(res) if res else np.zeros(0, np.int64))
    return lzma.compress(body, format=lzma.FORMAT_XZ, check=lzma.CHECK_NONE, filters=_FILTERS)


def decode_tile(blob: bytes, nx: int, ny: int, quant: float):
    """Columns of one tile: (counts (ny*nx,), z int32, walkable uint8 (0 or 1), kind uint8, offsets int32), top first."""
    body = lzma.decompress(blob)
    n = nx * ny
    counts = np.frombuffer(body, np.uint8, n).astype(np.int64)
    m = int(counts.sum())
    keys_l = np.frombuffer(body, np.uint8, m, n)
    nl = int(counts.max()) if m else 0
    nres = (n + m - int((counts > 0).sum())) if m else 0   # layer 0 is a full grid, deeper layers sparse
    raw = np.frombuffer(body, "<i2", nres, n + m).astype(np.int64)
    esc = np.nonzero(raw == -32768)[0]
    if len(esc):
        raw[esc] = np.frombuffer(body, "<i4", len(esc), n + m + 2 * nres)
    z_l = np.zeros(m, np.int64)
    col_l = np.zeros(m, np.int64)
    o = 0      # into raw
    p = 0      # into the layer-major surface list
    above = None
    for r in range(nl):
        c = np.nonzero(counts > r)[0]
        if r == 0:
            F = np.cumsum(np.cumsum(raw[:n].reshape(ny, nx), axis=0), axis=1).ravel()
            o = n
            v = F[c]
            above = F
        else:
            v = raw[o: o + len(c)] + above[c]
            o += len(c)
            above = above.copy(); above[c] = v
        z_l[p: p + len(c)] = v; col_l[p: p + len(c)] = c
        p += len(c)
    order = np.argsort(col_l, kind="stable")              # column-major, layers stay top first
    z = (z_l[order] * quant).astype(np.int32)
    keys = keys_l[order]
    offsets = np.concatenate([[0], np.cumsum(counts)]).astype(np.int32)
    return counts, z, (keys % 2).astype(np.uint8), (keys // 2).astype(np.uint8), offsets


# ------------------------------------------------------------------ files --
def write_pack(out: PathLike, name: str, tiles: Iterable, step: float, x0: float, y0: float,
               sea_level: Optional[float] = None, water: Optional[list] = None, quant: int = QUANT_CM,
               extra: Optional[dict] = None, seas: Optional[list] = None) -> dict:
    """Write a pack from tiles (objects with x0, y0, nx, ny and columns, e.g. zsp.load results).
    Returns the header."""
    coded = ((round((t.x0 - x0) / step), round((t.y0 - y0) / step), int(t.nx), int(t.ny), encode_tile(t, quant)) for t in tiles)
    return write_blobs(out, name, coded, step, x0, y0, sea_level, water, quant, extra, seas)


def write_blobs(out: PathLike, name: str, coded: Iterable[Tuple[int, int, int, int, bytes]], step: float, x0: float, y0: float,
                sea_level: Optional[float] = None, water: Optional[list] = None, quant: int = QUANT_CM,
                extra: Optional[dict] = None, seas: Optional[list] = None) -> dict:
    """write_pack for tiles that are encoded already (in other processes, say): (gi, gj, nx, ny, encode_tile's blob) each."""
    blobs: List[bytes] = []
    entries: List[list] = []
    for gi, gj, nx, ny, b in coded:
        entries.append([gi, gj, nx, ny, 0, len(b)])
        blobs.append(b)
    head = {"format": "ATP1", "version": VERSION, "map": name, "step": step, "quant": quant, "x0": x0, "y0": y0,
            "sea_level": sea_level, "water": [w for w in (water or []) if w.get("water", True)], "tiles": entries}
    if seas is not None:
        head["seas"] = seas                                  # Sea.as_dict of each; sea_level alone is for older readers
    head.update(extra or {})
    # offsets depend on the header length, which depends on the offsets: settle it in two passes
    for _ in range(3):
        hb = json.dumps(head, separators=(",", ":")).encode()
        pos = 8 + len(hb)
        for e, b in zip(entries, blobs):
            e[4] = pos; pos += len(b)
        if len(json.dumps(head, separators=(",", ":")).encode()) == len(hb):
            break
    hb = json.dumps(head, separators=(",", ":")).encode()
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    with open(tmp, "wb") as f:
        f.write(MAGIC + struct.pack("<I", len(hb)) + hb)
        for b in blobs:
            f.write(b)
    tmp.replace(out)
    return head


def read_header(path: PathLike) -> dict:
    with open(path, "rb") as f:
        lead = f.read(8)
        if lead[:4] != MAGIC:
            raise ValueError(f"{path} is not a terrain pack")
        (n,) = struct.unpack("<I", lead[4:])
        return json.loads(f.read(n))


class _Cols:
    __slots__ = ("nx", "z", "nz", "kind", "offsets")

    def __init__(self, nx, z, nz, kind, offsets):
        self.nx, self.z, self.nz, self.kind, self.offsets = nx, z, nz, kind, offsets


class PackSource:
    """Tile index and loader of one pack, for Terrain."""

    def __init__(self, path: PathLike):
        self.path = Path(path)
        self.head = read_header(self.path)
        if self.head.get("version", 0) > VERSION:
            raise ValueError(f"{path}: pack version {self.head['version']} is newer than this arkparse reads ({VERSION})")
        self.step = float(self.head["step"])
        self.x0, self.y0 = float(self.head["x0"]), float(self.head["y0"])
        self.quant = float(self.head["quant"])
        self.idx: Dict[Tuple[int, int], Tuple[tuple, int, int]] = {
            (gi, gj): ((off, ln, nx, ny), nx, ny) for gi, gj, nx, ny, off, ln in self.head["tiles"]}

    def load(self, handle) -> _Cols:
        off, ln, nx, ny = handle
        with open(self.path, "rb") as f:
            f.seek(off)
            blob = f.read(ln)
        _c, z, walk, kind, offsets = decode_tile(blob, nx, ny, self.quant)
        return _Cols(nx, z, walk, kind, offsets)
