"""Which item places a structure, and the items a base-building palette needs.

ASA places many pieces as variants of one item: the Metal Pillar item also places thin,
flat and half pillars; a wall item also places half walls, door- and window frames; a
foundation item also places quarter foundations. `item_for` finds the item for a placed
class (and says when the piece is such a variant), from arkparse's class lists and the
class names collected from real saves (`assets/basegen/structure_classes.json`).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Dict, FrozenSet, Iterable, List, Optional, Sequence, Tuple

from .categories import Category, category_of, class_name

# Words a placed class adds for a variant of its item's piece.
VARIANT_WORDS = frozenset({"thin", "flat", "half", "quarter", "inverted", "window", "doorframe", "doorway", "short"})
_STOP = frozenset({"bp", "sm", "c", "structure", "structurebp", "primalitemstructure", "new", "child", "base"})
# Mods whose pieces carry a marker in their class names.
MOD_MARKERS = {"asr": "Arkitect", "cs": "Cybers"}
# Items whose names follow no pattern: placed class -> (item class, placed as one of its variants).
OVERRIDES = {
    "ElectricGenerator_C": ("PrimalItemStructure_PowerGenerator_C", False),
    "StorageBox_TekShield_C": ("PrimalItemStructure_TekShield_C", False),
    "SpikeWall_C": ("PrimalItemStructure_MetalSpikeWall_C", False),
    "SpikeWall_Wood_C": ("PrimalItemStructure_WoodSpikeWall_C", False),
    "Doorframe_Short_Metal_C": ("PrimalItemStructure_MetalWall_C", True),
    "Doorframe_Short_Stone_C": ("PrimalItemStructure_StoneWall_C", True),
    "Doorframe_Short_Tek_C": ("PrimalItemStructure_TekWall_C", True),
}


def tokens(blueprint: str) -> FrozenSet[str]:
    """'Pillar_Flat_Thin_Metal_C' -> {pillar, flat, thin, metal}; 'PrimalItemStructure_MetalPillar_C' -> {metal, pillar}."""
    name = re.sub(r"_C$", "", re.sub(r"^PrimalItemStructure_", "", class_name(blueprint)))
    parts: List[str] = []
    for chunk in name.split("_"):
        parts += re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+", chunk)
    return frozenset(p.lower() for p in parts if p.lower() not in _STOP)


def mod_of(blueprint: str) -> Optional[str]:
    """'Arkitect' / 'Cybers' for those mods' pieces, None for the base game's."""
    t = tokens(blueprint)
    return next((label for marker, label in MOD_MARKERS.items() if marker in t), None)


@dataclass(frozen=True)
class ItemMatch:
    item: str          # the item's blueprint
    how: str           # "arkparse", "name", "variant" or "override"
    variant: bool = False  # the piece is picked from the item's variant menu


@lru_cache(maxsize=1)
def _classes() -> Tuple[Dict[str, str], Dict[str, str]]:
    """(placed class name -> blueprint, item class name -> blueprint), from arkparse and the asset."""
    from importlib.resources import files
    data = json.loads((files("arkparse.assets") / "basegen" / "structure_classes.json").read_text())
    placed = {class_name(b): b for b in data["placed"]}
    items = {class_name(b): b for b in data["items"]}
    for blueprint, kind in _arkparse_classes():
        (placed if kind == "placed" else items).setdefault(class_name(blueprint), blueprint)
    return placed, items


def _walk(obj, path=(), seen=None):
    import inspect
    seen = seen if seen is not None else set()
    if id(obj) in seen:
        return {}
    seen.add(id(obj))
    out = {}
    for name, value in vars(obj).items():
        if name.startswith("_"):
            continue
        if isinstance(value, str):
            if value.startswith("/"):
                out[path + (name,)] = value
        elif inspect.isclass(value) or (hasattr(value, "__dict__") and not callable(value) and not inspect.ismodule(value)):
            out.update(_walk(value, path + (name,), seen))
    return out


@lru_cache(maxsize=1)
def _arkparse_pairs() -> Dict[str, str]:
    """Placed class name -> item blueprint, where arkparse lists both under the same name."""
    from arkparse.classes import placed_structures, structure_items
    placed, items = _walk(placed_structures), _walk(structure_items)
    return {class_name(placed[k]): items[k] for k in set(placed) & set(items)}


def _arkparse_classes() -> Iterable[Tuple[str, str]]:
    from arkparse.classes import placed_structures, structure_items
    for b in _walk(placed_structures).values():
        yield b, "placed"
    for b in _walk(structure_items).values():
        yield b, "item"


@lru_cache(maxsize=1)
def _items_by_tokens() -> Dict[FrozenSet[str], List[str]]:
    out: Dict[FrozenSet[str], List[str]] = {}
    for blueprint in _classes()[1].values():
        out.setdefault(tokens(blueprint), []).append(blueprint)
    return out


def _prefer(candidates: Sequence[str], placed: str) -> str:
    """Of several items, the one from the same mod as the piece (or the base game's)."""
    mod = mod_of(placed)
    return sorted(candidates, key=lambda b: (mod_of(b) != mod, len(class_name(b)), b))[0]


def item_for(blueprint: str) -> Optional[ItemMatch]:
    """The item that places `blueprint` (a placed structure class or blueprint), if known."""
    name = class_name(blueprint)
    _, items = _classes()
    if name in OVERRIDES:
        item, variant = OVERRIDES[name]
        return ItemMatch(items.get(item, item), "override", variant)
    pair = _arkparse_pairs().get(name)
    if pair:
        return ItemMatch(pair, "arkparse")
    by_tokens = _items_by_tokens()
    t = tokens(blueprint)
    if t in by_tokens:
        return ItemMatch(_prefer(by_tokens[t], blueprint), "name")
    base = t - VARIANT_WORDS
    if base != t and base in by_tokens:
        return ItemMatch(_prefer(by_tokens[base], blueprint), "variant", True)
    return None


# -- the palette ---------------------------------------------------------------------------

TIERS = ("Stone", "Metal", "Tek")
TIERED_SHAPES = (
    "Floor_{t}", "BP_TriFoundation_{t}", "Floor_Quarter_{t}",
    "Pillar_{t}", "Pillar_Half_{t}", "Pillar_Thin_{t}", "Pillar_Half_Thin_{t}",
    "Pillar_Flat_{t}", "Pillar_Flat_Thin_{t}", "Pillar_Flat_Half_{t}",
    "Wall_{t}", "StructureBP_Wall_Half_{t}", "WindowWall_{t}", "Doorframe_Short_{t}", "Door_Short_{t}",
    "GateFrame_{t}", "Gate_{t}",
    "Ceiling_{t}", "BP_TriCeiling_{t}", "Ceiling_Doorway_{t}",
    "BP_TriRoof_{t}", "BP_TriRoof_Inverted_{t}",
    "Railing_{t}", "Beam_{t}", "Ladder_{t}",
)
EXTRAS = (
    "StructureTurretBaseBP_C", "StructureTurretBaseBP_Heavy_C", "StructureTurretTek_C",
    "ElectricGenerator_C", "StorageBox_TekGenerator_C",
    "StorageBox_Huge_C", "StorageBox_Small_C",
    "SpikeWall_C", "StorageBox_TekShield_C",
    "Metal_Platform_BP_Small_C", "Sign_Small_Metal_C",
)
MOD_PIECES = {
    "Arkitect": ("BP_ASR_Ceiling_Tek_AntiGrav_C", "BP_ASR_Pillar_Sloped_Normal_Concave_Stone_C",
                 "BP_ASR_Pillar_Sloped_Shallow_Concave_Stone_C"),
    "Cybers": ("MetalCeiling_CS_C", "Generator_CS_C"),
    "Structures Plus": ("MetalRoof_SM_C", "TekWall_Sloped_Left_SM_C", "TekWall_Sloped_Right_SM_C"),
}


@dataclass
class PaletteItem:
    item: str
    pieces: List[str] = field(default_factory=list)       # placed classes it covers
    variants: List[str] = field(default_factory=list)     # of those, the ones picked from its variant menu
    category: str = ""
    mod: Optional[str] = None

    def as_json(self) -> dict:
        return {"item": self.item, "item_class": class_name(self.item), "pieces": self.pieces,
                "variants": self.variants, "category": self.category, "mod": self.mod}


def palette_pieces(mods: Iterable[str] = ()) -> List[str]:
    """The placed classes a palette should hold, as blueprints (those this arkparse knows)."""
    placed, _ = _classes()
    wanted = [shape.format(t=t) + "_C" for t in TIERS for shape in TIERED_SHAPES] + list(EXTRAS)
    for mod in mods:
        wanted += MOD_PIECES.get(mod, ())
    return [placed[c] for c in dict.fromkeys(wanted) if c in placed]


def palette_items(mods: Iterable[str] = ()) -> Tuple[List[PaletteItem], List[str]]:
    """The items to build a palette with, one per item (with the pieces each covers), and
    the pieces no item was found for."""
    out: Dict[str, PaletteItem] = {}
    unknown = []
    for piece in palette_pieces(mods):
        match = item_for(piece)
        if match is None:
            unknown.append(class_name(piece))
            continue
        entry = out.setdefault(match.item, PaletteItem(match.item, category=category_of(piece).value,
                                                       mod=mod_of(match.item)))
        entry.pieces.append(class_name(piece))
        if match.variant:
            entry.variants.append(class_name(piece))
    return list(out.values()), unknown
