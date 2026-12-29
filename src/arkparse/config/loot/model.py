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

``from_struct`` also reads the DevKit's own spelling of item sets (``Items=(Class'...')`` instead of
``ItemClassStrings``, ``QuantityPower``), which is how the vanilla repository is imported.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Tuple

from ..ue_struct import Quoted, Struct, Tuple_, class_name, parse_struct, to_bool, to_number, write_struct

INI_KEY = "ConfigOverrideSupplyCrateItems"

# What the game uses for a field a struct leaves out (read from the DevKit's struct defaults, 2026-12-14).
# DevKit exports omit fields that equal these, and Game.ini lines may omit them too. Note bForceBlueprint=True.
ENTRY_DEFAULTS = {"EntryWeight": 1.0, "MinQuantity": 0.0, "MaxQuantity": 1.0, "QuantityPower": 1.0,
                  "MinQuality": 0.0, "MaxQuality": 1.0, "bForceBlueprint": True, "ChanceToBeBlueprintOverride": 0.0,
                  "bApplyQuantityToSingleItem": False, "ItemStatClampsMultiplier": 0.0, "bForcePreventGrinding": False}
SET_DEFAULTS = {"MinNumItems": 1.0, "MaxNumItems": 1.0, "NumItemsPower": 1.0, "SetWeight": 1.0,
                "bItemsRandomWithoutReplacement": False}
CRATE_DEFAULTS = {"MinItemSets": 0, "MaxItemSets": 0, "NumItemSetsPower": 0, "bSetsRandomWithoutReplacement": False,
                  "bAppendItemSets": False, "bAppendPreventIncreasingMinMaxItemSets": False}


def _pop(d: dict, *keys, default=None):
    """Case-insensitive lookup that also removes the key from ``d`` (the first alias found wins)."""
    for key in keys:
        for k in list(d):
            if k.lower() == key.lower():
                return d.pop(k)
    return default


def _num(x):
    x = to_number(x, 0)
    return int(x) if float(x).is_integer() else float(x)


def _f(x, default):
    v = to_number(x, None)
    return float(default if v is None else v)


def _list(v) -> list:
    if v is None:
        return []
    if isinstance(v, (list, tuple)):
        return list(v)
    return [v]


@dataclass
class ItemEntry:
    items: List[str] = field(default_factory=list)          # class strings, e.g. PrimalItemResource_Stone_C
    weights: List[float] = field(default_factory=list)      # one per item; empty = all 1
    weight: float = 1.0                                     # EntryWeight
    min_quantity: float = 1.0
    max_quantity: float = 1.0
    quantity_power: float = 1.0
    min_quality: float = 0.0
    max_quality: float = 1.0
    force_blueprint: bool = False                           # the game's default for an omitted field is True!
    blueprint_chance: float = 0.0                           # ChanceToBeBlueprintOverride, 0..1
    apply_quantity_to_single_item: bool = False             # one stack of N instead of N items
    stat_clamps_multiplier: float = 0.0                     # 0 = not used
    force_prevent_grinding: bool = False
    name: str = ""
    extra: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        self.items = [class_name(c) for c in self.items if class_name(c)]

    def item_weights(self) -> List[float]:
        """One weight per item. Missing weights count as 1, surplus ones are ignored (the game's data has both)."""
        w = [float(x) for x in self.weights[:len(self.items)]]
        return w + [1.0] * (len(self.items) - len(w))

    @property
    def weights_mismatch(self) -> bool:
        return bool(self.weights) and len(self.weights) != len(self.items)

    def to_struct(self) -> Struct:
        s = Struct()
        if self.name:
            s["ItemEntryName"] = Quoted(self.name)
        s["EntryWeight"] = float(self.weight)
        s["ItemClassStrings"] = Tuple_(Quoted(c) for c in self.items)
        s["ItemsWeights"] = Tuple_(float(w) for w in self.item_weights())
        s["MinQuantity"] = float(self.min_quantity)
        s["MaxQuantity"] = float(self.max_quantity)
        if self.quantity_power != 1.0:
            s["QuantityPower"] = float(self.quantity_power)
        s["MinQuality"] = float(self.min_quality)
        s["MaxQuality"] = float(self.max_quality)
        s["bForceBlueprint"] = bool(self.force_blueprint)
        s["ChanceToBeBlueprintOverride"] = float(self.blueprint_chance)
        if self.apply_quantity_to_single_item:
            s["bApplyQuantityToSingleItem"] = True
        if self.stat_clamps_multiplier != 0.0:
            s["ItemStatClampsMultiplier"] = float(self.stat_clamps_multiplier)
        if self.force_prevent_grinding:
            s["bForcePreventGrinding"] = True
        s.update(self.extra)
        return s

    @classmethod
    def from_struct(cls, s: dict) -> "ItemEntry":
        d = Struct(s)
        D = ENTRY_DEFAULTS
        return cls(
            name=str(_pop(d, "ItemEntryName", default="") or ""),
            weight=_f(_pop(d, "EntryWeight"), D["EntryWeight"]),
            items=_list(_pop(d, "ItemClassStrings", "Items")),
            weights=[float(to_number(w, 1.0)) for w in _list(_pop(d, "ItemsWeights"))],
            min_quantity=_f(_pop(d, "MinQuantity"), D["MinQuantity"]),
            max_quantity=_f(_pop(d, "MaxQuantity"), D["MaxQuantity"]),
            quantity_power=_f(_pop(d, "QuantityPower"), D["QuantityPower"]),
            min_quality=_f(_pop(d, "MinQuality"), D["MinQuality"]),
            max_quality=_f(_pop(d, "MaxQuality"), D["MaxQuality"]),
            force_blueprint=to_bool(_pop(d, "bForceBlueprint"), D["bForceBlueprint"]),
            blueprint_chance=_f(_pop(d, "ChanceToBeBlueprintOverride"), D["ChanceToBeBlueprintOverride"]),
            apply_quantity_to_single_item=to_bool(_pop(d, "bApplyQuantityToSingleItem"), D["bApplyQuantityToSingleItem"]),
            stat_clamps_multiplier=_f(_pop(d, "ItemStatClampsMultiplier"), D["ItemStatClampsMultiplier"]),
            force_prevent_grinding=to_bool(_pop(d, "bForcePreventGrinding"), D["bForcePreventGrinding"]),
            extra=dict(d),
        )


@dataclass
class ItemSet:
    entries: List[ItemEntry] = field(default_factory=list)
    min_items: float = 1.0
    max_items: float = 1.0
    items_power: float = 1.0
    weight: float = 1.0
    items_without_replacement: bool = False
    name: str = ""
    source: str = ""   # shared set asset it came from (LootItemSet_...), informative only, not written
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
        d = Struct(s)
        D = SET_DEFAULTS
        return cls(
            name=str(_pop(d, "SetName", default="") or ""),
            min_items=_f(_pop(d, "MinNumItems"), D["MinNumItems"]),
            max_items=_f(_pop(d, "MaxNumItems"), D["MaxNumItems"]),
            items_power=_f(_pop(d, "NumItemsPower"), D["NumItemsPower"]),
            weight=_f(_pop(d, "SetWeight"), D["SetWeight"]),
            items_without_replacement=to_bool(_pop(d, "bItemsRandomWithoutReplacement"), D["bItemsRandomWithoutReplacement"]),
            entries=[ItemEntry.from_struct(e) for e in _list(_pop(d, "ItemEntries")) if isinstance(e, dict)],
            extra=dict(d),
        )


@dataclass
class CrateLoot:
    crate: str                                   # SupplyCrateClassString, e.g. SupplyCrate_Level03_C
    sets: List[ItemSet] = field(default_factory=list)
    min_sets: float = 1.0
    max_sets: float = 1.0
    sets_power: float = 1.0
    sets_without_replacement: bool = False
    append: bool = False                          # bAppendItemSets: add to the crate's own sets
    append_prevent_increasing_min_max: bool = False
    extra: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        self.crate = class_name(self.crate)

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
        d = Struct(s)
        D = CRATE_DEFAULTS
        return cls(
            crate=str(_pop(d, "SupplyCrateClassString", default="") or ""),
            min_sets=_f(_pop(d, "MinItemSets"), D["MinItemSets"]),
            max_sets=_f(_pop(d, "MaxItemSets"), D["MaxItemSets"]),
            sets_power=_f(_pop(d, "NumItemSetsPower"), D["NumItemSetsPower"]),
            sets_without_replacement=to_bool(_pop(d, "bSetsRandomWithoutReplacement"), D["bSetsRandomWithoutReplacement"]),
            append=to_bool(_pop(d, "bAppendItemSets"), False),
            append_prevent_increasing_min_max=to_bool(_pop(d, "bAppendPreventIncreasingMinMaxItemSets"), False),
            sets=[ItemSet.from_struct(x) for x in _list(_pop(d, "ItemSets")) if isinstance(x, dict)],
            extra=dict(d),
        )

    # ---- JSON (plain dicts, for the repository and the UI)
    def to_dict(self) -> dict:
        d = asdict(self)
        # ``extra`` values are struct objects; store them as their ini text so they survive JSON
        d["extra"] = {k: write_struct(v) for k, v in self.extra.items()}
        for sd, st in zip(d["sets"], self.sets):
            sd["extra"] = {k: write_struct(v) for k, v in st.extra.items()}
            for ed, en in zip(sd["entries"], st.entries):
                ed["extra"] = {k: write_struct(v) for k, v in en.extra.items()}
                ed["items"] = [str(x) for x in en.items]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "CrateLoot":
        def extra(x):
            return {k: (parse_struct(v) if isinstance(v, str) and v else None) for k, v in (x or {}).items()}

        def pick(klass, src):
            return {k: v for k, v in src.items() if k in klass.__dataclass_fields__}

        d = dict(d)
        sets = []
        for sd in d.pop("sets", []):
            sd = dict(sd)
            entries = []
            for e in sd.pop("entries", []):
                e = dict(e)
                e["extra"] = extra(e.get("extra"))
                entries.append(ItemEntry(**pick(ItemEntry, e)))
            sd["extra"] = extra(sd.get("extra"))
            sets.append(ItemSet(entries=entries, **pick(ItemSet, sd)))
        d["extra"] = extra(d.get("extra"))
        return cls(sets=sets, **pick(cls, d))


def parse_override(text: str) -> CrateLoot:
    """Read one ``ConfigOverrideSupplyCrateItems=(...)`` line, or just the ``(...)`` part."""
    text = text.strip()
    if text.lower().startswith(INI_KEY.lower()):
        text = text.split("=", 1)[1]
    s = parse_struct(text)
    if not isinstance(s, dict):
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
