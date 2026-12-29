"""Preview images of a base: top-down and side views in the base's own frame.

Shapes are approximate (from the class name, not the game's meshes); they're for
checking layouts by eye, not for collision.
"""
from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Tuple
from uuid import UUID

from .analysis import LocalPiece, localise
from .categories import Category, category_of, class_name, is_flat_pillar
from .corpus import CorpusBase, EdgeKind
from .geometry import CELL, Frame

COLOURS = {
    Category.FOUNDATION: "#8d8d8d",
    Category.PILLAR: "#5b4636",
    Category.WALL: "#b07d4f",
    Category.CEILING: "#c9b79c",
    Category.ROOF: "#9c6b6b",
    Category.STAIRS: "#7f7f3f",
    Category.DOOR: "#6b8e5a",
    Category.TURRET: "#d62728",
    Category.GENERATOR: "#ffbf00",
    Category.STORAGE: "#1f77b4",
    Category.DEFENCE: "#444444",
    Category.DECOR: "#bbbbbb",
    Category.OTHER: "#9467bd",
}
_TURRET_COLOURS = {"Heavy": "#d62728", "Tek": "#17becf"}  # plain auto turrets: orange
_DRAW_ORDER = [Category.FOUNDATION, Category.CEILING, Category.ROOF, Category.STAIRS, Category.WALL, Category.DOOR,
               Category.PILLAR, Category.DEFENCE, Category.DECOR, Category.OTHER, Category.STORAGE,
               Category.GENERATOR, Category.TURRET]


def _rotate(points: List[Tuple[float, float]], yaw: float, at: Tuple[float, float]):
    c, s = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    return [(at[0] + x * c - y * s, at[1] + x * s + y * c) for x, y in points]


def _rect(length_x: float, length_y: float):
    hx, hy = length_x / 2, length_y / 2
    return [(-hx, -hy), (hx, -hy), (hx, hy), (-hx, hy)]


def _scale(name: str) -> float:
    if "Quarter" in name:
        return 0.5
    if "Half" in name:
        return 0.5
    return 1.0


class Block(NamedTuple):
    """The simple shape that stands for a piece in 3D, around the piece's own point and turned with it."""
    triangle: bool                  # a 300-sided triangle, one corner forward (+x), instead of a box
    size: Tuple[float, float]       # along the piece's x and y
    z: Tuple[float, float]          # from how far under its point to how far above it
    category: Category
    colour: str


@lru_cache(maxsize=None)
def block_of(blueprint: str) -> Block:
    """A piece's shape in 3D, from its class. Walls, pillars and foundations have their point in the middle;
    what is placed on a floor has it at its foot."""
    name, cat, half = class_name(blueprint), category_of(blueprint), CELL / 2
    colour = COLOURS[cat]
    if cat is Category.TURRET:
        colour = next((c for k, c in _TURRET_COLOURS.items() if k in name), "#ff7f0e")
    flat = cat in (Category.FOUNDATION, Category.CEILING, Category.ROOF)
    if flat or (cat is Category.STAIRS and "Ladder" not in name):
        size, z = (CELL * _scale(name),) * 2, (-50, 50) if cat is Category.FOUNDATION else (-12, 12)
    elif cat is Category.PILLAR and is_flat_pillar(blueprint):
        size, z = (40, CELL * _scale(name)), (-15, 15)
    elif cat is Category.PILLAR:
        size, z = (40, 40), (-half * _scale(name), half * _scale(name))
    elif cat in (Category.WALL, Category.DOOR):
        size, z = (30, 2 * CELL if "Gate" in name else CELL * _scale(name)), (-half, half)      # a gateway spans two cells
    elif cat is Category.STAIRS:
        size, z = (20, 100), (-half, half)
    elif cat in (Category.STORAGE, Category.GENERATOR):
        size, z = (120, 120), (0, 120 if cat is Category.STORAGE else 150)
    elif cat is Category.TURRET:
        size, z = (80, 80), (0, 150)
    elif cat is Category.DEFENCE:
        size, z = (30, CELL * _scale(name)), (0, 100)
    else:
        size, z = (60, 60), (0, 60)
    return Block(flat and "Tri" in name, size, z, cat, colour)


def outline(lp: LocalPiece) -> Optional[List[Tuple[float, float]]]:
    """The piece's footprint seen from above, in the frame it was localised to."""
    name = lp.piece.class_name
    cat = lp.category
    at = (lp.position[0], lp.position[1])
    if "Tri" in name and cat in (Category.FOUNDATION, Category.CEILING, Category.ROOF):
        r = CELL / math.sqrt(3)  # circumradius of a 300-sided triangle
        shape = [(r * math.cos(math.radians(a)), r * math.sin(math.radians(a))) for a in (0, 120, 240)]
    elif cat in (Category.FOUNDATION, Category.CEILING, Category.ROOF):
        size = CELL * _scale(name)
        shape = _rect(size, size)
    elif cat in (Category.WALL, Category.DOOR, Category.DEFENCE) or (cat is Category.PILLAR and is_flat_pillar(lp.piece.blueprint)):
        # Walls and flat pillars run along their local y axis.
        shape = _rect(30 if cat is not Category.PILLAR else 40, CELL * _scale(name))
    elif cat is Category.PILLAR:
        shape = _rect(40, 40)
    elif cat in (Category.STORAGE, Category.GENERATOR):
        shape = _rect(120, 120)
    else:
        return None
    return _rotate(shape, lp.yaw, at)


def render_base(base: CorpusBase, path: Path, frame: Optional[Frame] = None, show_power: bool = True,
                show_support: bool = False, title: Optional[str] = None) -> Path:
    """Write a PNG with a top-down view (left) and a side view (right) of the base."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Polygon

    local: Dict[UUID, LocalPiece] = localise(base, frame)
    fig, (top, side) = plt.subplots(1, 2, figsize=(16, 8), gridspec_kw={"width_ratios": [1, 1]})
    ordered = sorted(local.values(), key=lambda lp: (_DRAW_ORDER.index(lp.category), lp.position[2]))
    for lp in ordered:
        colour = COLOURS[lp.category]
        x, y, z = lp.position
        if lp.category is Category.TURRET:
            colour = next((c for k, c in _TURRET_COLOURS.items() if k in lp.piece.class_name), "#ff7f0e")
            marker = "v" if lp.tilt > 135 else (">" if lp.tilt > 45 else "^")
            top.plot(x, y, marker=marker, color=colour, markersize=7, markeredgecolor="black", markeredgewidth=0.5)
            # where it faces
            dx, dy = 90 * math.cos(math.radians(lp.yaw)), 90 * math.sin(math.radians(lp.yaw))
            top.plot([x, x + dx], [y, y + dy], color=colour, linewidth=1)
            side.plot(x, z, marker=marker, color=colour, markersize=6, markeredgecolor="black", markeredgewidth=0.5)
            continue
        shape = outline(lp)
        if shape:
            alpha = 0.35 if lp.category in (Category.FOUNDATION, Category.CEILING, Category.ROOF) else 0.9
            top.add_patch(Polygon(shape, closed=True, facecolor=colour, edgecolor="black", linewidth=0.3, alpha=alpha))
            xs = [p[0] for p in shape]
            height = {Category.WALL: CELL, Category.PILLAR: CELL, Category.DOOR: CELL}.get(lp.category, 20)
            if lp.category is Category.PILLAR and is_flat_pillar(lp.piece.blueprint):
                height = 30
            side.add_patch(Polygon([(min(xs), z), (max(xs), z), (max(xs), z + height), (min(xs), z + height)],
                                   closed=True, facecolor=colour, edgecolor="black", linewidth=0.2, alpha=0.25))
        else:
            top.plot(x, y, "s", color=colour, markersize=4)
            side.plot(x, z, "s", color=colour, markersize=3)
        if lp.category is Category.GENERATOR:
            top.plot(x, y, "*", color="black", markersize=12)

    if show_power:
        for e in base.edges_of(EdgeKind.POWER):
            s, t = local.get(e.source), local.get(e.target)
            if s and t:
                top.plot([s.position[0], t.position[0]], [s.position[1], t.position[1]],
                         color="#17becf" if e.channel == "TekPower" else "#ffbf00", linewidth=0.4, alpha=0.5)
    if show_support:
        for e in base.edges_of(EdgeKind.SUPPORT):
            s, t = local.get(e.source), local.get(e.target)
            if s and t:
                side.plot([s.position[0], t.position[0]], [s.position[2], t.position[2]], color="green", linewidth=0.5)

    for ax, label in ((top, "top (x, y)"), (side, "side (x, z)")):
        ax.set_aspect("equal")
        ax.autoscale_view()
        ax.grid(True, linewidth=0.3, alpha=0.5)
        ax.set_title(label, fontsize=9)
    counts = {}
    for lp in local.values():
        counts[lp.category.value] = counts.get(lp.category.value, 0) + 1
    fig.suptitle(title or f"{base.name} — {len(base.pieces)} pieces — " +
                 ", ".join(f"{k} {v}" for k, v in sorted(counts.items())), fontsize=11)
    fig.tight_layout()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=110)
    plt.close(fig)
    return path


def render_gallery(bases: List[CorpusBase], path: Path, columns: int = 4, titles: Optional[List[str]] = None) -> Path:
    """Many bases in one picture: per base its top view and, under it, its side view."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Polygon

    rows = math.ceil(len(bases) / columns)
    fig, axes = plt.subplots(rows * 2, columns, figsize=(4 * columns, 6.5 * rows),
                             gridspec_kw={"height_ratios": [1.6, 1] * rows})
    axes = axes.reshape(rows * 2, columns)
    for i in range(rows * columns):
        top, side = axes[(i // columns) * 2][i % columns], axes[(i // columns) * 2 + 1][i % columns]
        for ax in (top, side):
            ax.set_xticks([])
            ax.set_yticks([])
            ax.set_aspect("equal")
        if i >= len(bases):
            top.axis("off")
            side.axis("off")
            continue
        local = localise(bases[i])
        for lp in sorted(local.values(), key=lambda lp: (_DRAW_ORDER.index(lp.category), lp.position[2])):
            colour = COLOURS[lp.category]
            x, y, z = lp.position
            if lp.category is Category.TURRET:
                colour = next((c for k, c in _TURRET_COLOURS.items() if k in lp.piece.class_name), "#ff7f0e")
                top.plot(x, y, "v" if lp.tilt > 135 else "^", color=colour, markersize=3)
                side.plot(x, z, "v" if lp.tilt > 135 else "^", color=colour, markersize=3)
                continue
            shape = outline(lp)
            if shape:
                top.add_patch(Polygon(shape, closed=True, facecolor=colour, edgecolor="none",
                                      alpha=0.35 if lp.category in (Category.FOUNDATION, Category.CEILING, Category.ROOF) else 0.9))
                xs = [p[0] for p in shape]
                height = {Category.WALL: CELL, Category.PILLAR: CELL, Category.DOOR: CELL}.get(lp.category, 25)
                if lp.category is Category.PILLAR and is_flat_pillar(lp.piece.blueprint):
                    height = 30
                side.add_patch(Polygon([(min(xs), z - height / 2), (max(xs), z - height / 2), (max(xs), z + height / 2),
                                        (min(xs), z + height / 2)], closed=True, facecolor=colour, edgecolor="none", alpha=0.35))
        for ax in (top, side):
            ax.autoscale_view()
        top.set_title((titles[i] if titles else bases[i].name), fontsize=8)
    fig.tight_layout()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=90)
    plt.close(fig)
    return path
