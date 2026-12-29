"""Operations, simulator and validator for crate loot tables.

Operations return new :class:`CrateLoot` objects and leave their input alone::

    lvl3 = default_repository().get("SupplyCrate_Level03_C").override()
    better = scale_quality(lvl3, 2.0)
    line = better.to_ini()

The simulator rolls a table with the documented rules (it does not run the game's code, so treat its numbers
as an estimate until phase 0 compares them with real drops).
"""
from __future__ import annotations

import copy
import random
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional

from ..ue_struct import class_name
from .model import CrateLoot, ItemEntry, ItemSet

MAX_LINE_WARN = 30_000      # characters; one override this long is fine, many add up (see phase 0)


# ------------------------------------------------------------------------------- operations

def _copy(crate: CrateLoot) -> CrateLoot:
    return copy.deepcopy(crate)


def _entries(crate: CrateLoot) -> Iterable[ItemEntry]:
    for s in crate.sets:
        yield from s.entries


def scale_quality(crate: CrateLoot, factor: float) -> CrateLoot:
    out = _copy(crate)
    for e in _entries(out):
        e.min_quality *= factor
        e.max_quality *= factor
    return out


def scale_quantity(crate: CrateLoot, factor: float, at_least_one: bool = True) -> CrateLoot:
    out = _copy(crate)
    for e in _entries(out):
        e.min_quantity = max(1.0, e.min_quantity * factor) if at_least_one else e.min_quantity * factor
        e.max_quantity = max(e.min_quantity, e.max_quantity * factor)
    return out


def set_blueprint_chance(crate: CrateLoot, chance: float, only_when_possible: bool = True) -> CrateLoot:
    """Set ``ChanceToBeBlueprintOverride`` on every entry (``only_when_possible``: entries that had a chance)."""
    out = _copy(crate)
    for e in _entries(out):
        if not only_when_possible or e.blueprint_chance > 0 or e.force_blueprint:
            e.blueprint_chance = max(0.0, min(1.0, chance))
            e.force_blueprint = False
    return out


def set_count(crate: CrateLoot, min_sets: float, max_sets: float) -> CrateLoot:
    out = _copy(crate)
    out.min_sets, out.max_sets = min_sets, max(min_sets, max_sets)
    return out


def find_set(crate: CrateLoot, name: str) -> Optional[ItemSet]:
    for s in crate.sets:
        if s.name.lower() == name.lower():
            return s
    return None


def add_set(crate: CrateLoot, item_set: ItemSet) -> CrateLoot:
    out = _copy(crate)
    out.sets.append(copy.deepcopy(item_set))
    return out


def remove_set(crate: CrateLoot, name: str) -> CrateLoot:
    out = _copy(crate)
    out.sets = [s for s in out.sets if s.name.lower() != name.lower()]
    return out


def set_weight(crate: CrateLoot, name: str, weight: float) -> CrateLoot:
    out = _copy(crate)
    s = find_set(out, name)
    if s is None:
        raise KeyError(name)
    s.weight = weight
    return out


def add_item(crate: CrateLoot, set_name: str, items: List[str], weight: float = 1.0, min_quantity: float = 1,
             max_quantity: float = 1, min_quality: float = 0, max_quality: float = 0,
             blueprint_chance: float = 0.0, name: str = "") -> CrateLoot:
    """Add an entry to a set (the set is created when missing)."""
    out = _copy(crate)
    s = find_set(out, set_name)
    if s is None:
        s = ItemSet(name=set_name)
        out.sets.append(s)
    s.entries.append(ItemEntry(items=list(items), weight=weight, min_quantity=min_quantity,
                               max_quantity=max_quantity, min_quality=min_quality, max_quality=max_quality,
                               blueprint_chance=blueprint_chance, name=name))
    return out


def remove_item(crate: CrateLoot, cls: str) -> CrateLoot:
    """Remove a class from every entry; entries left empty and sets left empty go too."""
    c = class_name(cls).lower()
    out = _copy(crate)
    for s in out.sets:
        for e in s.entries:
            keep = [(i, w) for i, w in zip(e.items, e.item_weights()) if i.lower() != c]
            e.items = [i for i, _ in keep]
            e.weights = [w for _, w in keep] if e.weights else []
        s.entries = [e for e in s.entries if e.items]
    out.sets = [s for s in out.sets if s.entries]
    return out


def as_append(crate: CrateLoot, keep_set_count: bool = True) -> CrateLoot:
    """Turn a table into append mode: its sets are added to the crate's own instead of replacing them."""
    out = _copy(crate)
    out.append = True
    out.append_prevent_increasing_min_max = keep_set_count
    return out


def copy_to(crate: CrateLoot, names: Iterable[str]) -> List[CrateLoot]:
    """The same table for other crates (e.g. every island beacon colour)."""
    result = []
    for n in names:
        c = _copy(crate)
        c.crate = class_name(n)
        result.append(c)
    return result


# ------------------------------------------------------------------------------- simulator

def _count(rng: random.Random, lo: float, hi: float, power: float) -> int:
    lo, hi = float(lo), float(max(lo, hi))
    x = lo + (hi - lo) * (rng.random() ** max(power, 1e-6))
    n = int(x)
    if rng.random() < x - n:  # fractional counts round up by chance
        n += 1
    return max(0, n)


def _pick(rng: random.Random, weights: List[float]) -> int:
    total = sum(w for w in weights if w > 0)
    if total <= 0:
        return rng.randrange(len(weights))
    r = rng.random() * total
    for i, w in enumerate(weights):
        if w <= 0:
            continue
        r -= w
        if r <= 0:
            return i
    return len(weights) - 1


def _draw(rng, pool_weights, count, without_replacement):
    idx = list(range(len(pool_weights)))
    w = list(pool_weights)
    out = []
    for _ in range(count):
        if not idx:
            break
        j = _pick(rng, w)
        out.append(idx[j])
        if without_replacement:
            del idx[j]
            del w[j]
    return out


@dataclass
class ItemStats:
    item: str
    rolls: int = 0            # how often it was rolled
    crates: int = 0           # crates that contained it at least once
    quantity: float = 0.0     # total quantity
    blueprints: int = 0
    quality: float = 0.0      # sum of rolled quality

    def to_dict(self, n: int) -> dict:
        return {"item": self.item, "chance": self.crates / n, "per_crate": self.rolls / n,
                "avg_quantity": self.quantity / self.rolls if self.rolls else 0,
                "blueprint_share": self.blueprints / self.rolls if self.rolls else 0,
                "avg_quality": self.quality / self.rolls if self.rolls else 0}


@dataclass
class Simulation:
    crates: int
    items: Dict[str, ItemStats] = field(default_factory=dict)
    sets: Dict[str, int] = field(default_factory=dict)
    items_per_crate: float = 0.0
    empty_crates: int = 0

    def table(self, top: Optional[int] = None) -> List[dict]:
        rows = sorted((s.to_dict(self.crates) for s in self.items.values()), key=lambda r: -r["chance"])
        return rows[:top] if top else rows

    def to_dict(self, top: Optional[int] = 200) -> dict:
        return {"crates": self.crates, "items_per_crate": self.items_per_crate, "empty_share": self.empty_crates / self.crates,
                "sets": {k: v / self.crates for k, v in self.sets.items()}, "items": self.table(top)}


def simulate(crate: CrateLoot, n: int = 10_000, seed: Optional[int] = 1) -> Simulation:
    rng = random.Random(seed)
    sim = Simulation(n)
    stats = sim.items
    total_items = 0
    for _ in range(n):
        seen = set()
        got = 0
        k = _count(rng, crate.min_sets, crate.max_sets, crate.sets_power)
        for si in _draw(rng, [s.weight for s in crate.sets], k, crate.sets_without_replacement):
            st = crate.sets[si]
            label = st.name or f"set {si + 1}"
            sim.sets[label] = sim.sets.get(label, 0) + 1
            m = _count(rng, st.min_items, st.max_items, st.items_power)
            for ei in _draw(rng, [e.weight for e in st.entries], m, st.items_without_replacement):
                e = st.entries[ei]
                if not e.items:
                    continue
                item = e.items[_pick(rng, e.item_weights())]
                q = rng.uniform(e.min_quantity, max(e.min_quantity, e.max_quantity))
                q = max(1, int(round(q)))
                s = stats.get(item) or stats.setdefault(item, ItemStats(item))
                s.rolls += 1
                s.quantity += q
                s.quality += rng.uniform(e.min_quality, max(e.min_quality, e.max_quality))
                if e.force_blueprint or rng.random() < e.blueprint_chance:
                    s.blueprints += 1
                if item not in seen:
                    s.crates += 1
                    seen.add(item)
                got += 1
        total_items += got
        if not got:
            sim.empty_crates += 1
    sim.items_per_crate = total_items / n
    return sim


# ------------------------------------------------------------------------------- validator

@dataclass
class Problem:
    level: str      # error | warning
    where: str
    message: str

    def to_dict(self) -> dict:
        return {"level": self.level, "where": self.where, "message": self.message}


def validate(crate: CrateLoot, repository=None) -> List[Problem]:
    out: List[Problem] = []
    add = lambda lvl, where, msg: out.append(Problem(lvl, where, msg))  # noqa: E731
    if not crate.crate:
        add("error", "crate", "no crate class")
    elif repository is not None and repository.get(crate.crate) is None and len(repository):
        add("warning", "crate", f"{crate.crate} is not a known loot source (a mod crate, or a typo?)")
    if not crate.sets and not crate.append:
        add("error", "crate", "no item sets: the crate would be empty")
    if crate.min_sets > crate.max_sets:
        add("error", "crate", "MinItemSets is larger than MaxItemSets")
    if crate.sets_without_replacement and crate.max_sets > len(crate.sets) and crate.sets:
        add("warning", "crate", f"up to {crate.max_sets:g} sets without replacement, but only {len(crate.sets)} exist")
    for i, s in enumerate(crate.sets):
        where = f"set {i + 1} '{s.name}'"
        if s.weight <= 0:
            add("warning", where, "set weight 0: it is never picked")
        if not s.entries:
            add("error", where, "no entries")
        if s.min_items > s.max_items:
            add("error", where, "MinNumItems is larger than MaxNumItems")
        for j, e in enumerate(s.entries):
            w = f"{where}, entry {j + 1} '{e.name}'"
            if not e.items:
                add("error", w, "no items")
            if e.weights_mismatch:
                add("warning", w, f"{len(e.items)} items but {len(e.weights)} weights")
            if e.min_quantity > e.max_quantity:
                add("error", w, "MinQuantity is larger than MaxQuantity")
            if e.min_quality > e.max_quality:
                add("error", w, "MinQuality is larger than MaxQuality")
            if not 0 <= e.blueprint_chance <= 1:
                add("error", w, "ChanceToBeBlueprintOverride must be between 0 and 1")
            if repository is not None:
                for it in e.items:
                    if repository.known_item(it) is False:
                        add("warning", w, f"{it} is not a known item class")
    line = crate.to_ini()
    if "\r" in line or "\n" in line:
        add("error", "line", "the line contains a line break")
    if _space_outside_quotes(line):
        add("error", "line", "the line contains a space outside quotes")
    if len(line) > MAX_LINE_WARN:
        add("warning", "line", f"{len(line):,} characters: very long lines are untested on this server (phase 0)")
    return out


def _space_outside_quotes(line: str) -> bool:
    quoted = False
    for c in line:
        if c == '"':
            quoted = not quoted
        elif c in " \t" and not quoted:
            return True
    return False
