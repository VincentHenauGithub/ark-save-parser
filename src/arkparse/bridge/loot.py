"""A loot table as the lines of the mod's `loot` command (from 0.33), so that it counts without a restart.

`lines` makes them out of a `CrateLoot`, the table a ``ConfigOverrideSupplyCrateItems`` line of Game.ini holds; `BridgeClient.set_loot` sends
them. A table needs several lines: its items first, numbered in that order, then sets and entries that name the numbers. The mod changes
nothing before the last line, and only when the numbers of items, sets and entries are right.

A table that adds to the game's own (``append``) is sent whole: the game's sets from the repository, then ours."""
from __future__ import annotations

import hashlib
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..config import gamedata
from ..config.loot.model import CrateLoot, ItemEntry, ItemSet
from ..config.ue_struct import class_name, to_bool, to_number

CORE = "/Game/PrimalEarth/CoreBlueprints"
KNOWN = ("ChanceToActuallyGiveItem", "QualityPower", "MinRandomQuality", "RequiresMinQuality", "bIgnoreQuantityMultipliers")


def _n(x: Any) -> str:
    """A number as short as it goes."""
    return f"{float(x):.5f}".rstrip("0").rstrip(".") or "0"


def item_path(name: str) -> str:
    """The asset path of an item class ("/Game/.../PrimalItemResource_Wood"), or "" when arkparse doesn't know it."""
    if name.startswith("/"):
        return name.split(".")[0]
    known = gamedata.item(name)
    return known.path.split("'")[-2 if known.path.endswith("'") else -1].split(".")[0] if known and known.path else ""


def whole(table: CrateLoot, own: Optional[CrateLoot] = None) -> CrateLoot:
    """The table as the crate has it in the end: with ``append`` the game's `own` sets come first, and the numbers of sets add up."""
    if not table.append:
        return table
    if own is None:
        raise ValueError(f"{table.crate} adds to the game's own table, which isn't known")
    more = (0.0, 0.0) if table.append_prevent_increasing_min_max else (table.min_sets, table.max_sets)
    return CrateLoot(table.crate, [*own.sets, *table.sets], own.min_sets + more[0], own.max_sets + more[1], own.sets_power, own.sets_without_replacement)


def _runs(numbers: List[Tuple[int, float]]) -> str:
    out: List[str] = []
    k = 0
    while k < len(numbers):
        first, weight = numbers[k]
        n = k
        while n + 1 < len(numbers) and numbers[n + 1] == (numbers[n][0] + 1, weight):
            n += 1
        out.append((f"{first}-{numbers[n][0]}" if n > k else str(first)) + ("" if weight == 1 else f"*{_n(weight)}"))
        k = n + 1
    return ",".join(out)


def _entry(e: ItemEntry, number: Dict[str, int]) -> List[str]:
    """One entry; two when it has a chance to be a blueprint, which a Blueprint can't set: the weight is split between a sure one and an item."""
    strange = [k for k in e.extra if k not in KNOWN]
    if strange or e.stat_clamps_multiplier:
        raise ValueError(f"the mod can't set {', '.join(strange) or 'ItemStatClampsMultiplier'}")
    x = lambda key, default: to_number(e.extra.get(key), default)
    flags = ("s" if e.apply_quantity_to_single_item else "") + ("g" if e.force_prevent_grinding else "") + ("i" if to_bool(e.extra.get("bIgnoreQuantityMultipliers"), False) else "")
    more = (e.quantity_power, x("MinRandomQuality", 0.0), x("RequiresMinQuality", 0.0))
    tail = ":".join([*map(_n, more), flags]) + ":" if flags or more != (1.0, 0.0, 0.0) else ""
    items = _runs([(number[i.lower()], w) for i, w in zip(e.items, e.item_weights())])
    chance = 1.0 if e.force_blueprint else min(1.0, max(0.0, e.blueprint_chance))
    return [":".join(map(_n, (e.weight * share, e.min_quantity, e.max_quantity, e.min_quality, e.max_quality, x("QualityPower", 1.0)))) + f":{bp}:{_n(x('ChanceToActuallyGiveItem', 1.0))}:{tail}{items}"
            for bp, share in ((0, 1.0 - chance), (1, chance)) if share > 0]


def mark(table: CrateLoot) -> str:
    """A short mark of a table's content: the same one means the server still has this very table."""
    return hashlib.sha1(table.to_ini(key=False).encode("utf-8")).hexdigest()[:10]


def lines(table: CrateLoot, path: str, fits: Callable[[Dict[str, Any]], bool], own: Optional[CrateLoot] = None, paths: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
    """The arguments of each `loot` line, in order. `path`: the asset path of the crate or drop inventory; `fits`: whether these arguments fit
    into one line; `paths`: classes arkparse doesn't know (a mod's). ValueError says what the mod can't set, or which class has no path."""
    said = mark(table)
    table = whole(table, own)
    known = {class_name(k).lower(): v for k, v in (paths or {}).items()}
    order: Dict[str, str] = {}                                # class -> path, each once
    for s in table.sets:
        strange = [k for k in s.extra if k != "ItemSetOverride" or not s.entries]      # a shared set of the game: the repository has its entries here
        if strange:
            raise ValueError(f"the mod can't set {', '.join(strange)}")
        for e in s.entries:
            for i in e.items:
                order.setdefault(i.lower(), known.get(i.lower()) or item_path(i) or "?" + i)
    unknown = [p[1:] for p in order.values() if p.startswith("?")]
    if unknown:
        raise ValueError(f"no path known for {', '.join(unknown[:5])}{f' and {len(unknown) - 5} more' if len(unknown) > 5 else ''}")
    keys = sorted(order, key=lambda k: order[k].rpartition("/")[0])       # a folder is then written once
    number = {k: n + 1 for n, k in enumerate(keys)}

    out: List[Dict[str, Any]] = [{"begin": path, "sets": ":".join([_n(table.min_sets), _n(table.max_sets), _n(table.sets_power), "1" if table.sets_without_replacement else "0"])}]
    text, folder = "", None
    for k in keys:
        at, _, name = order[k].rpartition("/")
        at = "~" + at[len(CORE):] if at.startswith(CORE) else at
        longer = f"{text},{name}" if at == folder else f"{text};{at}/:{name}" if text else f"{at}/:{name}"
        if text and not fits({"items": longer}):
            out.append({"items": text})
            longer = f"{at}/:{name}"
        text, folder = longer, at
    if text:
        out.append({"items": text})

    text, entries, sets = "", 0, 0
    def put(piece: str) -> None:
        nonlocal text
        longer = f"{text};{piece}" if text else piece
        if fits({"add": longer}):
            text = longer
            return
        if text:
            out.append({"add": text})
        while not fits({"add": piece}):                       # an entry that lists dozens of items: + goes on with it
            cut = len(piece)
            while not fits({"add": piece[:cut]}):
                cut = piece.rfind(",", 0, cut)
                if cut < 0:
                    raise ValueError("an entry too long for one line")
            out.append({"add": piece[:cut]})
            piece = "+" + piece[cut + 1:]
        text = piece
    for s in table.sets:
        rows = [row for e in s.entries if e.items for row in _entry(e, number)]
        if not rows:
            continue
        sets += 1
        put("S" + ":".join([*map(_n, (s.weight, s.min_items, s.max_items, s.items_power)), "1" if s.items_without_replacement else "0"]))
        for row in rows:
            entries += 1
            put(row)
    if text:
        out.append({"add": text})
    out.append({"commit": path, "n": f"{len(keys)}:{sets}:{entries}", "mark": said})
    return out


def read(sent: List[Dict[str, Any]]) -> CrateLoot:
    """The table those lines stand for, as the mod puts it together (the fake mod and the tests use it). ValueError when it isn't complete."""
    items: List[str] = []
    pieces: List[str] = []
    for a in sent:
        for part in filter(None, str(a.get("items", "")).split(";")):
            at, _, names = part.partition(":")
            items += [at.replace("~", CORE) + n for n in names.split(",") if n]
        for piece in filter(None, str(a.get("add", "")).split(";")):
            if piece.startswith("+") and pieces:
                pieces[-1] += "," + piece[1:]
            else:
                pieces.append(piece)
    sets: List[ItemSet] = []
    for piece in pieces:
        if piece.startswith("S"):
            w, lo, hi, power, once = piece[1:].split(":")
            sets.append(ItemSet([], float(lo), float(hi), float(power), float(w), once == "1"))
            continue
        p = piece.split(":")
        if len(p) not in (9, 13) or not sets:
            raise ValueError(f"bad piece {piece!r}")
        numbers: List[int] = []
        weights: List[float] = []
        for token in p[-1].split(","):
            run, _, weight = token.partition("*")
            first, _, last = run.partition("-")
            for n in range(int(first), int(last or first) + 1):
                if not 1 <= n <= len(items):
                    raise ValueError(f"no item {n}")
                numbers.append(n)
                weights.append(float(weight or 1))
        tail = p[8:12] if len(p) == 13 else ["1", "0", "0", ""]
        extra = {"QualityPower": float(p[5]), "ChanceToActuallyGiveItem": float(p[7]), "MinRandomQuality": float(tail[1]), "RequiresMinQuality": float(tail[2]), "bIgnoreQuantityMultipliers": "i" in tail[3]}
        sets[-1].entries.append(ItemEntry([items[n - 1].rsplit("/", 1)[-1] + "_C" for n in numbers], weights, float(p[0]), float(p[1]), float(p[2]), float(tail[0]), float(p[3]), float(p[4]),
                                          p[6] == "1", 0.0, "s" in tail[3], 0.0, "g" in tail[3], extra=extra))
    lo, hi, power, once = str(sent[0]["sets"]).split(":")
    if str(sent[-1].get("n")) != f"{len(items)}:{len(sets)}:{sum(len(s.entries) for s in sets)}":
        raise ValueError("incomplete")
    return CrateLoot(sent[0]["begin"].rsplit("/", 1)[-1].split(".")[-1], sets, float(lo), float(hi), float(power), once == "1")
