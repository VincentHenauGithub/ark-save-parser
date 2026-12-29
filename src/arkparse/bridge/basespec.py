"""basegen output -> BaseSpec: a generated base for the bridge's live `build` (P4, mod v0.17).

    gen = basegen.generate.generate_main(spot, tier="medium", seed=3)
    base = from_generated(gen, at=(x, y, z), yaw=90, owner=Owner(team, pid))
    refs = BridgeClient(...).build(base)

Pieces keep their layout relative to the keystone; `at` puts the keystone at that world point and
`yaw` turns the whole base around it. Links keep basegen's kinds (SUPPORT: piece -> what holds
it, so build() places each piece on its support; POWER / WIRELESS / LINKED as they are).
"""
from __future__ import annotations

import dataclasses
import math
from collections import defaultdict
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from .spec import BaseSpec, LinkKind, LinkSpec, Owner, StructureSpec, Transform


def _quat(t: Any) -> Tuple[float, float, float, float]:
    if hasattr(t, "as_quaternion"):
        x, y, z, w = t.as_quaternion()
    else:
        x, y, z, w = getattr(t, "qx", 0.0), getattr(t, "qy", 0.0), getattr(t, "qz", 0.0), getattr(t, "qw", 1.0)
    n = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    return x / n, y / n, z / n, w / n


def _qmul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz)


def from_pieces(pieces: Iterable[Any], edges: Iterable[Any], keystone: Any, at: Optional[Sequence[float]] = None,
                yaw: float = 0.0, owner: Optional[Owner] = None, name: Optional[str] = None,
                tag_prefix: Optional[str] = None) -> BaseSpec:
    """`pieces`: objects with .uuid, .blueprint, .transform (x, y, z and a rotation);
    `edges`: objects with .kind (LINKED / SUPPORT / POWER / WIRELESS / SNAP), .source, .target, .channel."""
    pieces = list(pieces)
    by_id = {p.uuid: p for p in pieces}
    if keystone not in by_id:
        raise ValueError("the keystone is not one of the pieces")
    k = by_id[keystone].transform
    ox, oy, oz = float(k.x), float(k.y), float(k.z)
    tx, ty, tz = (float(at[0]), float(at[1]), float(at[2])) if at is not None else (ox, oy, oz)
    half = math.radians(yaw) / 2
    turn = (0.0, 0.0, math.sin(half), math.cos(half))
    c, s = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    structures = []
    for i, p in enumerate(pieces):
        t = p.transform
        dx, dy, dz = float(t.x) - ox, float(t.y) - oy, float(t.z) - oz
        q = _qmul(turn, _quat(t))
        structures.append(StructureSpec(p.blueprint, Transform(tx + dx * c - dy * s, ty + dx * s + dy * c, tz + dz, *q),
                                        key=str(p.uuid), tag=f"{tag_prefix}{i}" if tag_prefix else None))
    links = []
    for e in edges:
        kind = getattr(e.kind, "value", e.kind)
        if e.source in by_id and e.target in by_id and kind in {k_.value for k_ in LinkKind}:
            links.append(LinkSpec(LinkKind(kind), str(e.source), str(e.target), getattr(e, "channel", None)))
    return BaseSpec(structures=structures, links=links, owner=owner, keystone=str(keystone), name=name)


def from_generated(gen: Any, at: Optional[Sequence[float]] = None, yaw: float = 0.0, owner: Optional[Owner] = None,
                   tag_prefix: Optional[str] = None) -> BaseSpec:
    """A basegen `Generated` (generate_main / generate_tower / hubs) as a BaseSpec."""
    name = f"{getattr(gen, 'style', '') or 'generated'} {getattr(gen, 'tier', '')} seed {getattr(gen, 'seed', '')}".strip()
    return from_pieces(gen.pieces.values(), gen.edges, gen.keystone, at=at, yaw=yaw, owner=owner, name=name,
                       tag_prefix=tag_prefix)


# ---- what holds each piece up --------------------------------------------------------------------
# Real saves record a support (PlacedOnFloorStructure) for pillars and placed-on pieces, but hardly ever for walls and
# ceilings on what they snap to, so basegen's learned table gives those nothing and live they floated on when their
# foundation went (2026-12-21). Its pillar stacks also came out held both ways. `holders` works out what physically holds
# each building piece instead, from below.

LEVEL = 20.0            # cm: a neighbour this much lower holds the piece; within it, they are side by side
_BUILDING = ("Wall", "Ceiling", "Floor_", "Foundation", "Pillar", "Roof", "Doorframe", "Door", "Window", "Ramp", "Stair",
             "Gate", "Beam", "Fence", "Railing")


def _name(blueprint: str) -> str:
    return blueprint.rsplit(".", 1)[-1]


def is_foundation(blueprint: str) -> bool:
    n = _name(blueprint)
    return n.startswith("Floor_") or "Foundation" in n


def is_building_piece(blueprint: str) -> bool:
    """Walls, ceilings, foundations, pillars and the like: snapped pieces, not things placed on them (turrets, boxes)."""
    n = _name(blueprint)
    return any(w in n for w in _BUILDING)


def _hangs(blueprint: str) -> bool:
    """Pieces a ceiling can hold from above (walls and the like hung under it)."""
    n = _name(blueprint)
    return "Wall" in n or "Doorframe" in n or "Window" in n or "Gate" in n


def holders(base: BaseSpec, on_ground: Optional[Callable[[StructureSpec], bool]] = None) -> BaseSpec:
    """`base` with what really holds each building piece, so a piece goes down with that and with nothing else.

    Pieces that stand on the ground hold themselves: foundations, and pillars reaching down to it (`on_ground(spec)`;
    None: every foundation stands on the ground, nothing else does). Any other building piece is held by a neighbour
    (snapped, or linked as support) chosen by height, never by the recorded direction:

    - the highest neighbour under it that stands on something (a wall on a foundation, a ceiling on a wall, a
      foundation on its pillars); a pillar by a wall only when there is no floor, ceiling or pillar;
    - else, for walls, a ceiling above it that it doesn't hold (hung under the ceiling);
    - else a neighbour beside it at the same height that is held (a ceiling reaching out from another); never for
      foundations, which don't hold each other;
    - else a neighbour under it that stands on nothing either.

    Placed-on pieces (turrets, generators, boxes) keep their recorded support. Building pieces left with nothing stay
    unsupported. The recorded support links of building pieces are replaced."""
    specs = {s.key: s for s in base.structures}
    building = {k for k, s in specs.items() if is_building_piece(s.blueprint)}
    near: Dict[str, Set[str]] = defaultdict(set)
    for ln in base.links:
        if getattr(ln.kind, "value", ln.kind) in ("linked", "support", "snap") and ln.source != ln.target:
            near[ln.source].add(ln.target); near[ln.target].add(ln.source)
    if on_ground is None:
        roots = {k for k in building if is_foundation(specs[k].blueprint)}
    else:
        roots = {k for k in building if on_ground(specs[k])}
    z = {k: float(s.transform.z) for k, s in specs.items()}
    added: Dict[str, str] = {}

    def closest(key: str, keys: Iterable[str]) -> Optional[str]:
        t = specs[key].transform
        return min(keys, key=lambda o: (math.dist((t.x, t.y, t.z), (specs[o].transform.x, specs[o].transform.y,
                                                                     specs[o].transform.z)), o), default=None)

    def standing(o: str) -> bool:
        return o in roots or any(z[n] < z[o] - LEVEL for n in near[o] if n in building)

    todo = sorted(building - roots)
    loose: Dict[str, List[str]] = {}
    for key in todo:                                    # under it, standing on something: the highest
        under = [o for o in near[key] if o in building and z[o] < z[key] - LEVEL]
        firm = [o for o in under if standing(o)]
        if "Pillar" in _name(specs[key].blueprint):     # it stands on the roof: losing the half wall beside it is not enough
            firm = [o for o in firm if not _hangs(specs[o].blueprint)] or firm
        if firm:
            top = max(z[o] for o in firm)
            added[key] = closest(key, [o for o in firm if z[o] >= top - LEVEL])
        elif under:
            loose[key] = under                          # e.g. a wall hung under it: only if nothing better holds it
    for key in todo:                                    # else hung under a ceiling that it doesn't hold itself
        if key not in added and _hangs(specs[key].blueprint):
            above = [o for o in near[key] if o in building and z[o] > z[key] + LEVEL
                     and "Ceiling" in _name(specs[o].blueprint) and added.get(o) != key]
            if above:
                added[key] = closest(key, above)
    rooted = roots | set(added)
    grew = True
    while grew:                                         # side by side, only from what is already held
        grew = False
        for key in todo:
            if key in added or is_foundation(specs[key].blueprint):     # foundations don't hold each other
                continue
            side = [o for o in near[key] if o in building and abs(z[o] - z[key]) <= LEVEL and o in rooted]
            if side:
                added[key] = closest(key, side); rooted.add(key); grew = True
    for key, under in loose.items():                    # last: what is under it, even if that stands on nothing
        if key not in added:
            choice = [o for o in under if added.get(o) != key]
            if choice:
                top = max(z[o] for o in choice)
                added[key] = closest(key, [o for o in choice if z[o] >= top - LEVEL])
    links = [ln for ln in base.links
             if not (getattr(ln.kind, "value", ln.kind) in ("support", "snap") and ln.source in building)]
    links += [LinkSpec(LinkKind.SUPPORT, k, v) for k, v in added.items()]
    return dataclasses.replace(base, links=links)
