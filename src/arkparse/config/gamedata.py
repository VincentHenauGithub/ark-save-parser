"""Item defaults from the DevKit (``assets/config/items.json``): display name, stack size, weight, crafting cost.

The Items screen shows these next to a server's overrides (``ConfigOverrideItemMaxQuantity``,
``ConfigOverrideItemCraftingCosts``). Built by ``tools/devkit_extract/loot.py build`` from the ``items`` step.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .ue_struct import class_name, parse_struct, to_bool, to_number

ITEMS_FILE = Path(__file__).resolve().parent.parent / "assets" / "config" / "items.json"


@dataclass
class ItemInfo:
    name: str                                 # class name, PrimalItemResource_Wood_C
    display: str = ""
    stack: Optional[int] = None               # default max stack size
    weight: Optional[float] = None
    craft: List[Tuple[str, float, bool]] = field(default_factory=list)   # (resource class, amount, exact type)
    path: str = ""

    def to_dict(self) -> dict:
        return {"name": self.name, "display": self.display, "stack": self.stack, "weight": self.weight,
                "craft": [list(c) for c in self.craft], "path": self.path}


@lru_cache(maxsize=1)
def items() -> Dict[str, ItemInfo]:
    if not ITEMS_FILE.exists():
        return {}
    data = json.loads(ITEMS_FILE.read_text(encoding="utf-8"))
    return {k.lower(): ItemInfo(k, d.get("display", ""), d.get("stack"), d.get("weight"),
                                [tuple(c) for c in d.get("craft", [])], d.get("path", ""))
            for k, d in data.items()}


def item(name: str) -> Optional[ItemInfo]:
    return items().get(class_name(name).lower())


def search_items(text: str, limit: int = 50) -> List[ItemInfo]:
    """Every word of `text` stands in the class or the shown name, in any order; names that start with it come first."""
    t = text.lower().strip()
    out = [i for i in items().values() if all(w in f"{i.name} {i.display}".lower() for w in t.split())]
    out.sort(key=lambda i: (not i.display.lower().startswith(t), not i.name.lower().startswith("primalitem"), i.display or i.name))
    return out[:limit]


def build_items(records: List[dict]) -> Dict[str, dict]:
    """Raw DevKit item records -> the items.json mapping."""
    out = {}
    for r in records:
        if r.get("error"):
            continue
        craft = []
        for c in r.get("base_crafting_resource_requirements") or []:
            if not isinstance(c, dict) or "struct" not in c:
                continue
            try:
                s = parse_struct(c["struct"])
            except ValueError:
                continue
            res = class_name(s.find("ResourceItemType") or s.find("ResourceItemTypeString"))
            if res:
                craft.append((res, float(to_number(s.find("BaseResourceRequirement"), 0)),
                              to_bool(s.find("bCraftingRequireExactResourceType"), False)))
        name = r["name"] if r["name"].endswith("_C") else r["name"] + "_C"
        out[name] = {"display": r.get("descriptive_name_base") or "", "stack": r.get("max_item_quantity"),
                     "weight": r.get("base_item_weight"), "craft": craft, "path": r["path"]}
    return dict(sorted(out.items()))
