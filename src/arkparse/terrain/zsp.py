"""
Terrain tile formats: full-detail ``.zmp`` scans and simplified ``.zsp`` tiles.

``.zmp`` (written by the DevKit scan, see the ark-terrain-scan skill): header, step, then zlib of
counts (uint8 per column), z (int32 cm), nz (int8/127) and kind (uint8) for every surface,
columns row-major, surfaces top first. Kinds: 0 landscape, 1 mesh, 2 foliage, 3 blocker, 4 other.

``.zsp`` (``encode``): every column's surfaces split into layers by group (0 solid, 1 foliage,
2 blocker) and rank from the top; per layer a quadtree whose leaves are squares whose vertices all
exist, share one key (kind * 2 + walkable) and lie within eps of the bilinear surface through the
four corners. Only leaf corners (and the vertices of mixed 2x2 squares) are stored, lzma-compressed:
heights stay within eps, presence and keys are exact, normals become the walkable flag.

The storage level (``terrain_scans/simplified/store``) is ``drop_buried(50 cm)`` + ``eps 5 cm``.
"""
from __future__ import annotations

import lzma
import math
import struct
import zlib
from pathlib import Path
from typing import Tuple

import numpy as np

WALK = 0.7
ZMP_HDR = struct.Struct("<4sIddddII")
ZMP_STEP = struct.Struct("<d")
HDR = struct.Struct("<4sIddddIIdd")         # magic, version, x0, y0, x1, y1, nx, ny, step, eps
LAYER = struct.Struct("<BBBI")              # group, rank, k, nodes-in-tag-stream
KINDS = {0: "landscape", 1: "mesh", 2: "foliage", 3: "blocker", 4: "other"}
STORE = {"clear": 50, "eps": 5}             # the chosen storage level (2026-12-16)


class Tile:
    """A full-detail .zmp tile: counts (ny, nx), z / nz / kind per surface, offsets per column."""
    def __init__(self, path):
        raw = Path(path).read_bytes()
        magic, _ver, self.x0, self.y0, self.x1, self.y1, self.nx, self.ny = ZMP_HDR.unpack_from(raw, 0)
        if magic != b"ZMP1":
            raise ValueError(f"{path} is not a .zmp tile")
        (self.step,) = ZMP_STEP.unpack_from(raw, ZMP_HDR.size)
        body = zlib.decompress(raw[ZMP_HDR.size + ZMP_STEP.size:])
        n = self.nx * self.ny
        self.counts = np.frombuffer(body, np.uint8, n).reshape(self.ny, self.nx)
        m = int(self.counts.sum())
        o = n
        self.z = np.frombuffer(body, np.int32, m, o); o += 4 * m
        self.nz = np.frombuffer(body, np.int8, m, o).astype(np.float32) / 127.0; o += m
        self.kind = np.frombuffer(body, np.uint8, m, o)
        self.offsets = np.concatenate([[0], np.cumsum(self.counts.ravel())]).astype(np.int64)
        self.eps = 0.0


def write_zmp(path, x0, y0, nx, ny, step, columns):
    """Write a .zmp tile; columns[j][i] = [(z, nz, kind), ...] top first (tests, tools)."""
    counts, z, nz, kind = [], [], [], []
    for j in range(ny):
        for i in range(nx):
            col = columns[j][i]
            counts.append(len(col))
            for zz, n, k in col:
                z.append(zz); nz.append(round(n * 127)); kind.append(k)
    body = (np.array(counts, np.uint8).tobytes() + np.array(z, np.int32).tobytes()
            + np.array(nz, np.int8).tobytes() + np.array(kind, np.uint8).tobytes())
    Path(path).write_bytes(ZMP_HDR.pack(b"ZMP1", 1, x0, y0, x0 + nx * step, y0 + ny * step, nx, ny)
                           + ZMP_STEP.pack(step) + zlib.compress(body))


# ------------------------------------------------------------------ layering --
def layers_of(t):
    """[(group, rank, H (ny,nx) float NaN-holes, K (ny,nx) int16 -1 holes)] for one tile."""
    n = t.nx * t.ny
    counts = t.counts.ravel().astype(np.int64)
    col = np.repeat(np.arange(n), counts)
    kind = t.kind.astype(np.int64)
    group = np.where(kind == 2, 1, np.where(kind == 3, 2, 0))
    order = np.lexsort((np.arange(len(col)), col, group))      # by group, column, original (top-first)
    g_s, c_s = group[order], col[order]
    start = np.ones(len(order), bool)
    start[1:] = (g_s[1:] != g_s[:-1]) | (c_s[1:] != c_s[:-1])
    first = np.maximum.accumulate(np.where(start, np.arange(len(order)), 0))
    rank = np.empty(len(order), np.int64)
    rank[order] = np.arange(len(order)) - first
    key = kind * 2 + (t.nz >= WALK).astype(np.int64)
    out = []
    for g in (0, 1, 2):
        mg = group == g
        if not mg.any():
            continue
        for r in range(int(rank[mg].max()) + 1):
            m = mg & (rank == r)
            H = np.full(n, np.nan); K = np.full(n, -1, np.int16)
            H[col[m]] = t.z[m]; K[col[m]] = key[m]
            out.append((g, r, H.reshape(t.ny, t.nx), K.reshape(t.ny, t.nx)))
    return out


class Cols:
    """Tile-like column data (counts, z, nz, kind, offsets) after optional filtering."""
    def __init__(self, t, keep=None):
        self.x0, self.y0, self.x1, self.y1, self.nx, self.ny, self.step = t.x0, t.y0, t.x1, t.y1, t.nx, t.ny, t.step
        if keep is None:
            keep = np.ones(len(t.z), bool)
        col = np.repeat(np.arange(t.nx * t.ny), t.counts.ravel().astype(np.int64))
        self.counts = np.bincount(col[keep], minlength=t.nx * t.ny).astype(np.uint8).reshape(t.ny, t.nx)
        self.z, self.nz, self.kind = t.z[keep], t.nz[keep], t.kind[keep]
        self.offsets = np.concatenate([[0], np.cumsum(self.counts.ravel(), dtype=np.int64)])


def drop_buried(t, clearance):
    """
    Drop surfaces with less than `clearance` cm of space under the nearest solid surface above them
    in the same column (blockers and foliage don't count as a roof). The top surface always stays.
    """
    if not clearance:
        return Cols(t)
    n = t.nx * t.ny
    col = np.repeat(np.arange(n), t.counts.ravel().astype(np.int64))
    roof_kind = (t.kind != 2) & (t.kind != 3)
    keep = np.ones(len(t.z), bool)
    # walk the stack top-down per column, vectorised over columns by stack position
    last_roof = np.full(n, np.nan)
    first = t.offsets[:-1]
    pos = np.arange(len(t.z)) - first[col]
    for d in range(int(t.counts.max()) if len(t.z) else 0):
        idx = np.nonzero(pos == d)[0]
        c = col[idx]
        gap = last_roof[c] - t.z[idx]
        keep[idx] = ~(gap < clearance)              # NaN (no roof yet) keeps
        upd = idx[roof_kind[idx]]
        last_roof[col[upd]] = t.z[upd]
    return Cols(t, keep)


def _pad(nx, ny):
    k = max(0, math.ceil(math.log2(max(nx, ny, 2) - 1)))
    return k, (1 << k) + 1


def _integral(a):
    s = np.zeros((a.shape[0] + 1, a.shape[1] + 1), np.int64)
    s[1:, 1:] = a.cumsum(0).cumsum(1)
    return s


def _block_sum(S, s, n):
    """Sum over closed (s+1)x(s+1) vertex blocks at stride s: (n, n)."""
    y0 = np.arange(n) * s; y1 = y0 + s + 1
    return S[y1][:, y1] - S[y0][:, y1] - S[y1][:, y0] + S[y0][:, y0]


def _bilinear(C, s, P):
    """Upsample the corner grid C ((n+1)x(n+1)) bilinearly to P x P (P = n*s + 1)."""
    n = C.shape[0] - 1
    f = (np.arange(P) % s) / s
    i = np.minimum(np.arange(P) // s, n - 1) if n else np.zeros(P, int)
    f = np.where(np.arange(P) == P - 1, 1.0, f) if n else f
    a = C[np.ix_(i, i)]; b = C[np.ix_(i, i + 1)]; c = C[np.ix_(i + 1, i)]; d = C[np.ix_(i + 1, i + 1)]
    fx = f[None, :]; fy = f[:, None]
    return (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy


def analyse(H, K):
    """Per level s (coarse to fine): (s, count, uniform, err) arrays over the (n x n) nodes."""
    ny, nx = H.shape
    k, P = _pad(nx, ny)
    Hp = np.full((P, P), np.nan); Hp[:ny, :nx] = H
    Kp = np.full((P, P), -1, np.int16); Kp[:ny, :nx] = K
    present = ~np.isnan(Hp)
    S = _integral(present)
    keys = [int(v) for v in np.unique(Kp[present])]
    SK = [_integral(Kp == v) for v in keys]
    levels = []
    for lv in range(k, -1, -1) if k else [0]:
        s = 1 << lv
        n = (P - 1) // s
        if n == 0:
            continue
        cnt = _block_sum(S, s, n)
        uni = np.zeros((n, n), bool)
        for sk in SK:
            uni |= _block_sum(sk, s, n) == cnt
        if s > 1:
            B = _bilinear(Hp[::s, ::s], s, P)
            D = np.abs(Hp - B)
            D[~np.isfinite(D)] = 0.0
            Dc = D[: P - 1, : P - 1]
            e_open = Dc.reshape(n, s, n, s).max((1, 3))
            right = D[: P - 1, s::s].reshape(n, s, n).max(1)
            bottom = D[s::s, : P - 1].reshape(n, n, s).max(2)
            err = np.maximum(e_open, np.maximum(right, bottom))
        else:
            err = np.zeros((n, n))
        levels.append((s, cnt, uni, err))
    return k, P, Hp, Kp, levels


def choose(k, P, Hp, Kp, levels, eps):
    """Quadtree for one eps: tag stream, kept-vertex mask."""
    tags = []
    keep = np.zeros((P, P), bool)
    act = np.ones((1, 1), bool)
    for s, cnt, uni, err in levels:
        full = cnt == (s + 1) ** 2
        empty = cnt == 0
        ok = full & uni & (err <= eps)
        tag = np.where(empty, 0, np.where(ok, 1, 2)).astype(np.uint8)
        tags.append(tag[act])
        leaf = act & ok
        if leaf.any():
            jj, ii = np.nonzero(leaf)
            for dy in (0, s):
                for dx in (0, s):
                    keep[jj * s + dy, ii * s + dx] = True
        split = act & ~ok & ~empty
        if s == 1:
            jj, ii = np.nonzero(split)
            for dy in (0, 1):
                for dx in (0, 1):
                    y, x = jj + dy, ii + dx
                    p = ~np.isnan(Hp[y, x])
                    keep[y[p], x[p]] = True
            break
        act = np.kron(split, np.ones((2, 2), bool))
    return np.concatenate(tags) if tags else np.zeros(0, np.uint8), keep


# ------------------------------------------------------------------ encode / decode --
def _mixed_candidates(mixed, P):
    """Vertices of the mixed 2x2 squares (s = 1), deduplicated, as a P x P mask."""
    cand = np.zeros((P, P), bool)
    if mixed is None or not mixed.any():
        return cand
    jj, ii = np.nonzero(mixed)
    for dy in (0, 1):
        for dx in (0, 1):
            cand[jj + dy, ii + dx] = True
    return cand


def _leaf_keep(leaves, P):
    keep = np.zeros((P, P), bool)
    for s, leaf in leaves:
        jj, ii = np.nonzero(leaf)
        for dy in (0, s):
            for dx in (0, s):
                keep[jj * s + dy, ii * s + dx] = True
    return keep


def _walk(k, P, tag_source):
    """Shared quadtree walk. tag_source(s, act) -> (n, n) tags. Returns full-leaf masks and mixed squares."""
    act = np.ones((1, 1), bool)
    leaves, mixed = [], None
    for lv in (range(k, -1, -1) if k else [0]):
        s = 1 << lv
        n = (P - 1) // s
        if n == 0:
            continue
        tag = tag_source(s, act)
        leaves.append((s, act & (tag == 1)))
        split = act & (tag == 2)
        if s == 1:
            mixed = split
            break
        act = np.kron(split, np.ones((2, 2), bool))
    return leaves, mixed


def _pack2(tags):
    pad = (-len(tags)) % 4
    t4 = np.concatenate([tags, np.zeros(pad, np.uint8)]).reshape(-1, 4)
    return (t4[:, 0] | (t4[:, 1] << 2) | (t4[:, 2] << 4) | (t4[:, 3] << 6)).astype(np.uint8)


def encode(t, eps: float, layers=None):
    """-> (file bytes, kept vertices, stored points)"""
    layers = layers if layers is not None else [(g, r, *analyse(H, K)) for g, r, H, K in layers_of(t)]
    head = [HDR.pack(b"ZSP1", 1, t.x0, t.y0, t.x1, t.y1, t.nx, t.ny, t.step, float(eps)), struct.pack("<I", len(layers))]
    tags_all, bits_all, z_all, key_all = [], [], [], []
    kept_total = 0
    for g, r, k, P, Hp, Kp, levels in layers:
        lv = {s: (cnt, uni, err) for s, cnt, uni, err in levels}
        stream = []

        def src(s, act, lv=lv, stream=stream):
            cnt, uni, err = lv[s]
            ok = (cnt == (s + 1) ** 2) & uni & (err <= eps)
            tag = np.where(cnt == 0, 0, np.where(ok, 1, 2)).astype(np.uint8)
            stream.append(tag[act])
            return tag

        leaves, mixed = _walk(k, P, src)
        tags = np.concatenate(stream)
        cand = _mixed_candidates(mixed, P)
        present = ~np.isnan(Hp)
        keep = _leaf_keep(leaves, P) | (cand & present)
        head.append(LAYER.pack(g, r, k, len(tags)))
        tags_all.append(tags)
        bits_all.append(present[cand])
        z_all.append(Hp[keep].astype(np.int64)); key_all.append(Kp[keep].astype(np.uint8))
        kept_total += int(keep.sum())
    cat = lambda xs, d: np.concatenate(xs) if xs else np.zeros(0, d)
    tags, bits, z, keys = cat(tags_all, np.uint8), cat(bits_all, bool), cat(z_all, np.int64), cat(key_all, np.uint8)
    dz = np.diff(z, prepend=0).astype(np.int32)
    pb = np.packbits(bits)
    body = struct.pack("<IIII", len(tags), len(bits), len(z), len(keys)) + _pack2(tags).tobytes() + pb.tobytes() \
        + dz.tobytes() + keys.tobytes()
    return b"".join(head) + lzma.compress(body, preset=9 | lzma.PRESET_EXTREME), kept_total


def decode(raw: bytes):
    """-> header dict, [(group, rank, H (ny,nx) float NaN holes, K (ny,nx) int16 -1 holes)]"""
    magic, _ver, x0, y0, x1, y1, nx, ny, step, eps = HDR.unpack_from(raw, 0)
    assert magic == b"ZSP1", magic
    o = HDR.size
    (nl,) = struct.unpack_from("<I", raw, o); o += 4
    ldefs = []
    for _ in range(nl):
        ldefs.append(LAYER.unpack_from(raw, o)); o += LAYER.size
    body = lzma.decompress(raw[o:])
    nt, nb, nzv, nk = struct.unpack_from("<IIII", body, 0)
    q = 16
    packed = np.frombuffer(body, np.uint8, (nt + 3) // 4, q); q += (nt + 3) // 4
    tags = np.stack([(packed >> b) & 3 for b in (0, 2, 4, 6)], 1).ravel()[:nt]
    bits = np.unpackbits(np.frombuffer(body, np.uint8, (nb + 7) // 8, q))[:nb].astype(bool); q += (nb + 7) // 8
    z = np.cumsum(np.frombuffer(body, np.int32, nzv, q).astype(np.int64)); q += 4 * nzv
    keys = np.frombuffer(body, np.uint8, nk, q)
    out = []
    tp = bp = zp = 0
    for g, r, k, ntags in ldefs:
        P = (1 << k) + 1
        lt = tags[tp: tp + ntags]; tp += ntags
        pos = [0]

        def src(s, act, lt=lt, pos=pos):
            n = (P - 1) // s
            tag = np.zeros((n, n), np.uint8)
            na = int(act.sum())
            tag[act] = lt[pos[0]: pos[0] + na]; pos[0] += na
            return tag

        leaves, mixed = _walk(k, P, src)
        cand = _mixed_candidates(mixed, P)
        nc = int(cand.sum())
        cpres = np.zeros((P, P), bool)
        cpres[cand] = bits[bp: bp + nc]; bp += nc
        keep = _leaf_keep(leaves, P) | cpres
        nkp = int(keep.sum())
        Zk = np.full((P, P), np.nan); Kk = np.full((P, P), -1, np.int16)
        Zk[keep] = z[zp: zp + nkp]; Kk[keep] = keys[zp: zp + nkp]; zp += nkp
        H = np.full((P, P), np.nan); K = np.full((P, P), -1, np.int16)
        for s, leaf in leaves:                     # coarse to fine: finer leaves overwrite shared edges
            if not leaf.any():
                continue
            B = _bilinear(np.nan_to_num(Zk[::s, ::s]), s, P)
            KB = np.kron(np.where(leaf, Kk[:-1:s, :-1:s], -1), np.ones((s, s), np.int16))
            m = np.zeros((P, P), bool)
            m[: P - 1, : P - 1] = np.kron(leaf, np.ones((s, s), bool))
            kb = np.full((P, P), -1, np.int16); kb[: P - 1, : P - 1] = KB
            closed = m.copy(); kc = kb.copy()
            closed[:, 1:] |= m[:, :-1]; kc[:, 1:] = np.where(m[:, :-1], kb[:, :-1], kc[:, 1:])
            m2 = closed.copy(); k2 = kc.copy()
            closed[1:, :] |= m2[:-1, :]; kc[1:, :] = np.where(m2[:-1, :], k2[:-1, :], kc[1:, :])
            H[closed] = B[closed]; K[closed] = kc[closed]
        H[keep] = Zk[keep]; K[keep] = Kk[keep]
        out.append((g, r, H[:ny, :nx], K[:ny, :nx]))
    return dict(x0=x0, y0=y0, x1=x1, y1=y1, nx=nx, ny=ny, step=step, eps=eps), out



class ZspTile:
    """A .zsp tile decoded back to columns, with the same attributes as Tile (nz = walkable flag 1/0)."""
    def __init__(self, path=None, raw=None):
        hdr, layers = decode(raw if raw is not None else Path(path).read_bytes())
        self.x0, self.y0, self.x1, self.y1 = hdr["x0"], hdr["y0"], hdr["x1"], hdr["y1"]
        self.nx, self.ny, self.step, self.eps = hdr["nx"], hdr["ny"], hdr["step"], hdr["eps"]
        self.layers = layers
        n = self.nx * self.ny
        if layers:
            H = np.stack([h.ravel() for _g, _r, h, _k in layers])
            K = np.stack([k.ravel() for _g, _r, _h, k in layers])
            li, col = np.nonzero(~np.isnan(H))
            z = H[li, col]; key = K[li, col].astype(np.int64)
        else:
            col = np.zeros(0, np.int64); z = np.zeros(0); key = np.zeros(0, np.int64)
        order = np.lexsort((-z, col))                     # per column, top first
        col, z, key = col[order], z[order], key[order]
        self.counts = np.bincount(col, minlength=n).astype(np.uint8).reshape(self.ny, self.nx)
        self.z = np.round(z).astype(np.int32)
        self.kind = (key // 2).astype(np.uint8)
        self.nz = (key % 2).astype(np.float32)
        self.offsets = np.concatenate([[0], np.cumsum(self.counts.ravel(), dtype=np.int64)])


def header(path) -> Tuple[float, float, float, float, int, int, float]:
    """(x0, y0, x1, y1, nx, ny, step) of a .zmp or .zsp file without decoding it."""
    with open(path, "rb") as f:
        raw = f.read(HDR.size)
    if raw[:4] == b"ZSP1":
        _m, _v, x0, y0, x1, y1, nx, ny, step, _e = HDR.unpack_from(raw, 0)
    elif raw[:4] == b"ZMP1":
        _m, _v, x0, y0, x1, y1, nx, ny = ZMP_HDR.unpack_from(raw, 0)
        (step,) = ZMP_STEP.unpack_from(raw, ZMP_HDR.size)
    else:
        raise ValueError(f"{path} is not a terrain tile")
    return x0, y0, x1, y1, nx, ny, step


def load(path):
    """Tile or ZspTile by file extension."""
    return ZspTile(path) if str(path).endswith(".zsp") else Tile(path)
