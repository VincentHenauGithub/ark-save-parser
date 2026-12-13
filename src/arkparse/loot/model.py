"""Loot table model and the Game.ini text format of ``ConfigOverrideSupplyCrateItems``.

A crate (or a dino drop inventory, a beaver dam, ...) rolls its loot like this:

1. It draws between ``min_sets`` and ``max_sets`` item sets. The count leans toward the
   minimum when ``sets_power`` > 1 (``count = min + (max - min) * random() ** power``).
2. Each draw picks one :class:`ItemSet` by ``weight``. With ``sets_without_replacement``
   a set is drawn at most once per crate.
3. That set yields between ``min_items`` and ``max_items`` items (``items_power`` shapes
   the count as above); each item picks an :class:`ItemEntry` by ``weight``, without
   replacement when ``items_without_replacement``.
4. The entry picks one class from ``items`` by their ``weights``, a quantity in
   ``[min_quantity, max_quantity]`` and a quality in ``[min_quality, max_quality]``, which
   the server multiplies by its loot quality settings and the crate's own quality.

:class:`CrateLoot` is one ``ConfigOverrideSupplyCrateItems`` line. :func:`parse_override`
reads such a line (or the value after ``=``) and :meth:`CrateLoot.to_ini` writes one.
Unknown keys survive a round trip in ``extra`` dicts.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple, Union

INI_KEY = "ConfigOverrideSupplyCrateItems"

# ---------------------------------------------------------------- UE struct text codec

Value = Union[str, float, int, bool, "Struct", "Tuple_"]


class Struct(dict):
    """``(Key=Value,...)``: an ordered mapping."""


class Tuple_(list):
    """``(Value,Value,...)``: a list of values without keys."""


class Quoted(str):
    """A string that was (or must be) written in double quotes."""


_TOKEN = re.compile(r'\s*(?:(\()|(\))|(,)|(=)|"((?:[^"\\]|\\.)*)"|([^(),="\s]+))')


def _tokens(text: str):
    pos = 0
    while pos < len(text):
        if text[pos:].strip() == "":
            return
        m = _TOKEN.match(text, pos)
        if not m:
            raise ValueError(f"cannot read loot config near: {text[pos:pos + 40]!r}")
        pos = m.end()
        if m.group(1):
            yield "(", None
        elif m.group(2):
            yield ")", None
        elif m.group(3):
            yield ",", None
        elif m.group(4):
            yield "=", None
        elif m.group(5) is not None:
            yield "str", Quoted(m.group(5))
        else:
            yield "atom", m.group(6)


def _atom(s: str):
    low = s.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    try:
        return int(s)
    except ValueError:
        pass
    try:
        return float(s)
    except ValueError:
        return s


def parse_struct(text: str):
    """Parse UE ``ImportText`` syntax into :class:`Struct` / :class:`Tuple_` / scalars."""
    toks = list(_tokens(text))
    i = 0

    def value():
        nonlocal i
        kind, v = toks[i]
        if kind == "(":
            return group()
        i += 1
        if kind == "str":
            return v
        if kind == "atom":
            return _atom(v)
        raise ValueError(f"unexpected {kind!r} in loot config")

    def group():
        nonlocal i
        i += 1  # (
        if toks[i][0] == ")":
            i += 1
            return Tuple_()
        keyed = toks[i][0] == "atom" and i + 1 < len(toks) and toks[i + 1][0] == "="
        out = Struct() if keyed else Tuple_()
        while True:
            if keyed:
                key = toks[i][1]
                i += 2
                out[key] = value()
            else:
                out.append(value())
            kind = toks[i][0]
            i += 1
            if kind == ")":
                return out
            if kind != ",":
                raise ValueError("expected , or ) in loot config")
            if toks[i][0] == ")":  # trailing comma
                i += 1
                return out

    result = value()
    if i != len(toks):
        raise ValueError("trailing text after loot config struct")
    return result


def _fmt_num(x) -> str:
    if isinstance(x, bool):
        return "True" if x else "False"
    if isinstance(x, int):
        return str(x)
    s = f"{x:.6f}".rstrip("0").rstrip(".")
    return s if s not in ("", "-0") else "0"


def write_struct(v) -> str:
    if isinstance(v, Struct):
        return "(" + ",".join(f"{k}={write_struct(x)}" for k, x in v.items()) + ")"
    if isinstance(v, (Tuple_, list, tuple)):
        return "(" + ",".join(write_struct(x) for x in v) + ")"
    if isinstance(v, Quoted):
        return '"' + v + '"'
    if isinstance(v, (bool, int, float)):
        return _fmt_num(v)
    return str(v)


# ---------------------------------------------------------------- model

def _get(d: dict, key: str, default=None):
    """Case-insensitive lookup that also removes the key from ``d``."""
    for k in list(d):
        if k.lower() == key.lower():
            return d.pop(k)
    return default


def _class_string(name: str) -> str:
    """``/Game/.../PrimalItem_X.PrimalItem_X_C`` or ``PrimalItem_X`` -> ``PrimalItem_X_C``."""
    name = name.strip().strip('"').rstrip("'")
    name = name.rsplit(".", 1)[-1].rsplit("/", 1)[-1]
    return name if name.endswith("_C") else name + "_C"


@dataclass
class ItemEntry:
    items: List[str] = field(default_factory=list)          # class strings, e.g. PrimalItemResource_Stone_C
    weights: List[float] = field(default_factory=list)      # one per item; empty = all 1
    weight: float = 1.0                                     # EntryWeight
    min_quantity: float = 1.0
    max_quantity: float = 1.0
    min_quality: float = 1.0
    max_quality: float = 1.0
    force_blueprint: bool = False
    blueprint_chance: float = 0.0                           # ChanceToBeBlueprintOverride, 0..1
    apply_quantity_to_single_item: bool = False             # one stack of N instead of N items
    stat_clamps_multiplier: float = 1.0
    force_prevent_grinding: bool = False
    name: str = ""
    extra: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        self.items = [_class_string(c) for c in self.items]
        if self.weights and len(self.weights) != len(self.items):
            raise ValueError(f"entry {self.name or self.items}: {len(self.items)} items but {len(self.weights)} weights")

    def item_weights(self) -> List[float]:
        return list(self.weights) if self.weights else [1.0] * len(self.items)

    def to_struct(self) -> Struct:
        s = Struct()
        if self.name:
            s["ItemEntryName"] = Quoted(self.name)
        s["EntryWeight"] = float(self.weight)
        s["ItemClassStrings"] = Tuple_(Quoted(c) for c in self.items)
        s["ItemsWeights"] = Tuple_(float(w) for w in self.item_weights())
        s["MinQuantity"] = float(self.min_quantity)
        s["MaxQuantity"] = float(self.max_quantity)
        s["MinQuality"] = float(self.min_quality)
        s["MaxQuality"] = float(self.max_quality)
        s["bForceBlueprint"] = bool(self.force_blueprint)
        s["ChanceToBeBlueprintOverride"] = float(self.blueprint_chance)
        if self.apply_quantity_to_single_item:
            s["bApplyQuantityToSingleItem"] = True
        if self.stat_clamps_multiplier != 1.0:
            s["ItemStatClampsMultiplier"] = float(self.stat_clamps_multiplier)
        if self.force_prevent_grinding:
            s["bForcePreventGrinding"] = True
        s.update(self.extra)
        return s

    @classmethod
    def from_struct(cls, s: dict) -> "ItemEntry":
        d = dict(s)
        return cls(
            name=str(_get(d, "ItemEntryName", "")),
            weight=float(_get(d, "EntryWeight", 1.0)),
            items=list(_get(d, "ItemClassStrings", []) or []),
            weights=[float(w) for w in (_get(d, "ItemsWeights", []) or [])],
            min_quantity=float(_get(d, "MinQuantity", 1.0)),
            max_quantity=float(_get(d, "MaxQuantity", 1.0)),
            min_quality=float(_get(d, "MinQuality", 1.0)),
            max_quality=float(_get(d, "MaxQuality", 1.0)),
            force_blueprint=bool(_get(d, "bForceBlueprint", False)),
            blueprint_chance=float(_get(d, "ChanceToBeBlueprintOverride", 0.0)),
            apply_quantity_to_single_item=bool(_get(d, "bApplyQuantityToSingleItem", False)),
            stat_clamps_multiplier=float(_get(d, "ItemStatClampsMultiplier", 1.0)),
            force_prevent_grinding=bool(_get(d, "bForcePreventGrinding", False)),
            extra=d,
        )


@dataclass
class ItemSet:
    entries: List[ItemEntry] = field(default_factory=list)
    min_items: float = 1.0
    max_items: float = 1.0
    items_power: float = 1.0
    weight: float = 1.0
    items_without_replacement: bool = True
    name: str = ""
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_struct(self) -> Struct:
        s = Struct()
        if self.name:
            s["SetName"] = Quoted(self.name)
        s["MinNumItems"] = _num(self.min_items)
        s["MaxNumItems"] = _num(self.max_items)
        s["NumItemsPower"] = float(self.items_power)
        s["SetWeight"] = float(self.weight)
        s["bItemsRandomWithoutReplacement"] = bool(self.items_without_replacement)
        s["ItemEntries"] = Tuple_(e.to_struct() for e in self.entries)
        s.update(self.extra)
        return s

    @classmethod
    def from_struct(cls, s: dict) -> "ItemSet":
        d = dict(s)
        return cls(
            name=str(_get(d, "SetName", "")),
            min_items=float(_get(d, "MinNumItems", 1)),
            max_items=float(_get(d, "MaxNumItems", 1)),
            items_power=float(_get(d, "NumItemsPower", 1.0)),
            weight=float(_get(d, "SetWeight", 1.0)),
            items_without_replacement=bool(_get(d, "bItemsRandomWithoutReplacement", True)),
            entries=[ItemEntry.from_struct(e) for e in (_get(d, "ItemEntries", []) or [])],
            extra=d,
        )


def _num(x: float):
    return int(x) if float(x).is_integer() else float(x)


@dataclass
class CrateLoot:
    crate: str                                   # SupplyCrateClassString, e.g. SupplyCrate_Level03_C
    sets: List[ItemSet] = field(default_factory=list)
    min_sets: float = 1.0
    max_sets: float = 1.0
    sets_power: float = 1.0
    sets_without_replacement: bool = True
    append: bool = False                          # bAppendItemSets: add to the crate's own sets
    append_prevent_increasing_min_max: bool = False
    extra: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        self.crate = _class_string(self.crate)

    def to_struct(self) -> Struct:
        s = Struct()
        s["SupplyCrateClassString"] = Quoted(self.crate)
        s["MinItemSets"] = _num(self.min_sets)
        s["MaxItemSets"] = _num(self.max_sets)
        s["NumItemSetsPower"] = float(self.sets_power)
        s["bSetsRandomWithoutReplacement"] = bool(self.sets_without_replacement)
        if self.append:
            s["bAppendItemSets"] = True
            if self.append_prevent_increasing_min_max:
                s["bAppendPreventIncreasingMinMaxItemSets"] = True
        s["ItemSets"] = Tuple_(x.to_struct() for x in self.sets)
        s.update(self.extra)
        return s

    def to_ini(self, key: bool = True) -> str:
        """One Game.ini line (no spaces, no line breaks), with the key unless ``key=False``."""
        body = write_struct(self.to_struct())
        return f"{INI_KEY}={body}" if key else body

    @classmethod
    def from_struct(cls, s: dict) -> "CrateLoot":
        d = dict(s)
        return cls(
            crate=str(_get(d, "SupplyCrateClassString", "")),
            min_sets=float(_get(d, "MinItemSets", 1)),
            max_sets=float(_get(d, "MaxItemSets", 1)),
            sets_power=float(_get(d, "NumItemSetsPower", 1.0)),
            sets_without_replacement=bool(_get(d, "bSetsRandomWithoutReplacement", True)),
            append=bool(_get(d, "bAppendItemSets", False)),
            append_prevent_increasing_min_max=bool(_get(d, "bAppendPreventIncreasingMinMaxItemSets", False)),
            sets=[ItemSet.from_struct(x) for x in (_get(d, "ItemSets", []) or [])],
            extra=d,
        )

    # ---- JSON (plain dicts, for the repository and the UI)
    def to_dict(self) -> dict:
        from dataclasses import asdict
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "CrateLoot":
        d = dict(d)
        sets = []
        for sd in d.pop("sets", []):
            sd = dict(sd)
            sd["entries"] = [ItemEntry(**e) for e in sd.pop("entries", [])]
            sets.append(ItemSet(**sd))
        return cls(sets=sets, **d)


def parse_override(text: str) -> CrateLoot:
    """Read one ``ConfigOverrideSupplyCrateItems=(...)`` line, or just the ``(...)`` part."""
    text = text.strip()
    if text.lower().startswith(INI_KEY.lower()):
        text = text.split("=", 1)[1]
    s = parse_struct(text)
    if not isinstance(s, Struct):
        raise ValueError("a crate override must be a (Key=Value,...) struct")
    return CrateLoot.from_struct(s)


def parse_game_ini(text: str) -> Tuple[List[CrateLoot], List[str]]:
    """Split Game.ini text into crate overrides and every other line (kept verbatim)."""
    crates, other = [], []
    for line in text.splitlines():
        if line.strip().lower().startswith(INI_KEY.lower() + "="):
            crates.append(parse_override(line))
        else:
            other.append(line)
    return crates, other
