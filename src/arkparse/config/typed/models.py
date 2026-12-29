"""Typed models for the structured Game.ini keys.

Each model reads one line's value and writes it back canonically. Lists of lines (a repeated key) are handled
by :func:`read_lines` / :func:`write_lines` on :class:`~arkparse.config.ini.IniDocument`.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional

from ..ue_struct import Struct, StructSyntaxError, parse_struct, to_number, write_struct
from .base import Field, StructModel, register


# ------------------------------------------------------------------------- items

@register
class MaxQuantity(StructModel):
    """``ConfigOverrideItemMaxQuantity``: the stack size of one item class."""
    KEYS = ("ConfigOverrideItemMaxQuantity",)
    FIELDS = {"item": Field("ItemClassString", "class", "")}

    def __init__(self, item: str = "", quantity: int = 1, ignore_multiplier: bool = True, extra=None,
                 quantity_extra=None):
        super().__init__(item=item, extra=extra)
        self.quantity = int(quantity)
        self.ignore_multiplier = bool(ignore_multiplier)
        self.quantity_extra = quantity_extra or {}

    @classmethod
    def from_struct(cls, s: dict):
        d = Struct(s)
        k = d.key_of("ItemClassString")
        item = d.pop(k) if k else ""
        qk = d.key_of("Quantity")
        q = Struct(d.pop(qk) if qk else {})
        mk, ik = q.key_of("MaxItemQuantity"), q.key_of("bIgnoreMultiplier")
        quantity = to_number(q.pop(mk), 1) if mk else 1
        ignore = bool(q.pop(ik)) if ik else False
        return cls(item, quantity, ignore, extra=dict(d), quantity_extra=dict(q))

    def to_struct(self) -> Struct:
        s = super().to_struct()
        q = Struct(MaxItemQuantity=int(self.quantity), bIgnoreMultiplier=bool(self.ignore_multiplier))
        q.update(self.quantity_extra)
        out = Struct(ItemClassString=s.pop("ItemClassString"), Quantity=q)
        out.update(s)
        return out

    def to_dict(self) -> dict:
        return {"item": self.item, "quantity": self.quantity, "ignore_multiplier": self.ignore_multiplier,
                "extra": {k: write_struct(v) for k, v in self.extra.items()}}

    @classmethod
    def from_dict(cls, d: dict):
        return cls(d.get("item", ""), d.get("quantity", 1), d.get("ignore_multiplier", True),
                   extra={k: parse_struct(v) for k, v in (d.get("extra") or {}).items() if v})

    def validate(self) -> List[str]:
        out = []
        if not self.item:
            out.append("no item class")
        if self.quantity < 1:
            out.append("quantity must be at least 1")
        return out


@register
class Resource(StructModel):
    FIELDS = {
        "item": Field("ResourceItemTypeString", "class", ""),
        "amount": Field("BaseResourceRequirement", "float", 1.0),
        "exact": Field("bCraftingRequireExactResourceType", "bool", False),
    }


@register
class CraftingCost(StructModel):
    """``ConfigOverrideItemCraftingCosts``: the resources one item needs."""
    KEYS = ("ConfigOverrideItemCraftingCosts",)
    FIELDS = {
        "item": Field("ItemClassString", "class", ""),
        "resources": Field("BaseCraftingResourceRequirements", Resource, many=True),
    }

    def validate(self) -> List[str]:
        out = [] if self.item else ["no item class"]
        out += [f"resource {r.item or '?'}: amount must be positive" for r in self.resources if r.amount <= 0]
        return out


# ------------------------------------------------------------------------- creatures

@register
class SpawnEntry(StructModel):
    FIELDS = {
        "name": Field("AnEntryName", "str", ""),
        "weight": Field("EntryWeight", "float", 1.0),
        "npcs": Field("NPCsToSpawnStrings", "classes"),
        "chances": Field("NPCsToSpawnPercentageChance", "floats", always=False),
    }


@register
class SpawnLimit(StructModel):
    FIELDS = {
        "npc": Field("NPCClassString", "class", ""),
        "max_percentage": Field("MaxPercentageOfDesiredNumToAllow", "float", 1.0),
    }


@register
class SpawnContainerEdit(StructModel):
    """``Config{Add,Override,Subtract}NPCSpawnEntriesContainer``: spawn entries of one spawn container."""
    KEYS = ("ConfigAddNPCSpawnEntriesContainer", "ConfigOverrideNPCSpawnEntriesContainer",
            "ConfigSubtractNPCSpawnEntriesContainer")
    FIELDS = {
        "container": Field("NPCSpawnEntriesContainerClassString", "class", ""),
        "entries": Field("NPCSpawnEntries", SpawnEntry, many=True),
        "limits": Field("NPCSpawnLimits", SpawnLimit, many=True),
    }

    def validate(self) -> List[str]:
        out = [] if self.container else ["no spawn container class"]
        out += [f"entry {e.name or '?'} spawns nothing" for e in self.entries if not e.npcs]
        return out


@register
class Replacement(StructModel):
    """``NPCReplacements``: spawn ``to`` wherever ``from_`` would spawn (empty ``to`` removes it)."""
    KEYS = ("NPCReplacements",)
    FIELDS = {"from_": Field("FromClassName", "str", ""), "to": Field("ToClassName", "str", "")}


@register
class ClassMultiplier(StructModel):
    """``*ClassDamageMultipliers``, ``*ClassResistanceMultipliers``, ``HarvestResourceItemAmountClassMultipliers``, ..."""
    KEYS = ("DinoClassDamageMultipliers", "DinoClassResistanceMultipliers", "DinoClassSpeedMultipliers",
            "TamedDinoClassDamageMultipliers", "TamedDinoClassResistanceMultipliers",
            "TamedDinoClassSpeedMultipliers", "TamedDinoClassStaminaMultipliers",
            "HarvestResourceItemAmountClassMultipliers")
    FIELDS = {"cls": Field("ClassName", "str", ""), "multiplier": Field("Multiplier", "float", 1.0)}


@register
class SpawnWeight(StructModel):
    """``DinoSpawnWeightMultipliers``: spawn weight (and optional cap) of one creature tag."""
    KEYS = ("DinoSpawnWeightMultipliers",)
    FIELDS = {
        "tag": Field("DinoNameTag", "name", ""),
        "weight": Field("SpawnWeightMultiplier", "float", 1.0),
        "override_limit": Field("OverrideSpawnLimitPercentage", "bool", False),
        "limit": Field("SpawnLimitPercentage", "float", 1.0, always=False),
    }


@register
class TeleportLocation(StructModel):
    """``CheatTeleportLocations``: a named spot for the admin TP command."""
    KEYS = ("CheatTeleportLocations",)
    FIELDS = {"name": Field("Name", "str", "", aliases=("TeleportName",)),
              "location": Field("Location", "struct", None, aliases=("TeleportLocation",))}


# ------------------------------------------------------------------------- progression

@register
class EngramOverride(StructModel):
    """``OverrideNamedEngramEntries`` (by class) / ``OverrideEngramEntries`` (by index)."""
    KEYS = ("OverrideNamedEngramEntries", "OverrideEngramEntries")
    FIELDS = {
        "engram": Field("EngramClassName", "str", None, always=False),
        "index": Field("EngramIndex", "int", None, always=False),
        "hidden": Field("EngramHidden", "bool", False),
        "points": Field("EngramPointsCost", "int", None, always=False),
        "level": Field("EngramLevelRequirement", "int", None, always=False),
        "remove_prereq": Field("RemoveEngramPreReq", "bool", False),
    }

    def validate(self) -> List[str]:
        return [] if (self.engram or self.index is not None) else ["no engram class or index"]


@register
class AutoUnlock(StructModel):
    """``EngramEntryAutoUnlocks``: unlock an engram for free at a level."""
    KEYS = ("EngramEntryAutoUnlocks",)
    FIELDS = {"engram": Field("EngramClassName", "str", ""), "level": Field("LevelToAutoUnlock", "int", 0)}


_LEVEL = re.compile(r"ExperiencePointsForLevel\[(\d+)\]", re.I)


@register
class ExperienceRamp(StructModel):
    """``LevelExperienceRampOverrides``: total XP needed for each level. Line 1 is players, line 2 creatures."""
    KEYS = ("LevelExperienceRampOverrides",)
    FIELDS = {}

    def __init__(self, levels: Optional[List[int]] = None, extra=None):
        super().__init__(extra=extra)
        self.levels = [int(x) for x in (levels or [])]

    @classmethod
    def from_struct(cls, s: dict):
        found: Dict[int, int] = {}
        extra = {}
        for k, v in s.items():
            m = _LEVEL.fullmatch(k)
            if m:
                found[int(m.group(1))] = int(to_number(v, 0))
            else:
                extra[k] = v
        levels = [found[i] for i in sorted(found)]
        return cls(levels, extra)

    def to_struct(self) -> Struct:
        s = Struct((f"ExperiencePointsForLevel[{i}]", int(x)) for i, x in enumerate(self.levels))
        s.update(self.extra)
        return s

    @property
    def max_level(self) -> int:
        return len(self.levels) + 1

    def to_dict(self) -> dict:
        return {"levels": self.levels, "extra": {k: write_struct(v) for k, v in self.extra.items()}}

    @classmethod
    def from_dict(cls, d: dict):
        return cls(d.get("levels", []), {k: parse_struct(v) for k, v in (d.get("extra") or {}).items() if v})

    def validate(self) -> List[str]:
        bad = [i for i in range(1, len(self.levels)) if self.levels[i] < self.levels[i - 1]]
        return [f"level {i + 1} needs less XP than level {i}" for i in bad[:5]]


# ------------------------------------------------------------------------- lookup

MODELS = {name: cls for cls in (MaxQuantity, CraftingCost, SpawnContainerEdit, Replacement, ClassMultiplier,
                                SpawnWeight, TeleportLocation, EngramOverride, AutoUnlock, ExperienceRamp)
          for name in cls.KEYS}


def model_for(key: str):
    """The model class for an ini key, ``CrateLoot`` for crate overrides, or ``None``."""
    if key.lower() == "configoverridesupplycrateitems":
        from ..loot.model import CrateLoot
        return CrateLoot
    for k, cls in MODELS.items():
        if k.lower() == key.lower():
            return cls
    return None


def parse_line_value(key: str, text: str):
    """Parse one value of a structured key with its model (raises on bad syntax)."""
    cls = model_for(key)
    if cls is None:
        raise KeyError(f"no typed model for {key}")
    if hasattr(cls, "parse"):
        return cls.parse(text)
    from ..loot.model import parse_override
    return parse_override(text)


def read_lines(doc, section: str, key: str) -> List:
    """Every line of a repeated structured key as model objects (lines that do not parse raise)."""
    return [parse_line_value(key, v) for v in doc.get_all(section, key)]


def value_text(obj) -> str:
    """The ini value (the part after ``=``) of a model object."""
    if type(obj).__name__ == "CrateLoot":
        return obj.to_ini(key=False)
    return obj.to_ini()


def write_lines(doc, section: str, key: str, objects: List) -> None:
    """Make a repeated key hold exactly these objects (rewritten in place, see IniDocument.set_all).

    A line whose object did not change keeps its original spelling, so a diff shows only real edits.
    """
    old = doc.get_all(section, key)
    texts = []
    for i, o in enumerate(objects):
        text = value_text(o)
        if i < len(old):
            try:
                if value_text(parse_line_value(key, old[i])) == text:
                    text = old[i]
            except (ValueError, KeyError, StructSyntaxError):
                pass
        texts.append(text)
    doc.set_all(section, key, texts)


# ------------------------------------------------------------------------- plain repeated values

def class_list(doc, section: str, key: str) -> List[str]:
    """``PreventDinoTameClassNames="X"`` lines (one class per line) as plain names."""
    return [v.strip().strip('"') for v in doc.get_all(section, key) if v.strip().strip('"')]


def set_class_list(doc, section: str, key: str, names: List[str]) -> None:
    doc.set_all(section, key, [f'"{n.strip().strip(chr(34))}"' for n in names if n.strip()])


def int_list(doc, section: str, key: str) -> List[int]:
    """``OverridePlayerLevelEngramPoints`` / ``ExcludeItemIndices``: one whole number per line, in order."""
    out = []
    for v in doc.get_all(section, key):
        n = to_number(v, None)
        if n is not None:
            out.append(int(n))
    return out


def set_int_list(doc, section: str, key: str, values: List[int]) -> None:
    doc.set_all(section, key, [str(int(v)) for v in values])
