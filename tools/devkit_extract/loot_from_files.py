"""Loot tables, and the items in them, straight from the DevKit's .uasset files, without the editor: for tables an update of the game brought.

    python tools/devkit_extract/loot_from_files.py check                  # reads the tables vanilla.json has and compares
    python tools/devkit_extract/loot_from_files.py add <class> [...]      # adds tables vanilla.json doesn't have yet
    python tools/devkit_extract/loot_from_files.py items [<class> ...]    # items they name, and these, into items.json, and recipes, stacks and weights that changed

Makes the records ``loot_in_editor.py`` makes and leaves the rest to ``build_from_raw``, so both roads give the same tables.
What a file doesn't say comes from the class it is made from, as in the game; what no file says is the game's own default, which
``build_from_raw`` fills in. ``check`` shows whether that holds: a table that differs was read wrongly or changed by an update.
Reads the DevKit only.
"""
from __future__ import annotations

import argparse
import json
import os
import struct
import sys
import tempfile
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "src"))
CONTENT = Path("H:/ARKDevkitBeta/Projects/ShooterGame/Content")
ASSETS = ROOT / "src" / "arkparse" / "assets" / "loot"
# as in the files -> as the editor's Python calls them
PROPS = {"ItemSets": "item_sets", "AdditionalItemSets": "additional_item_sets", "ItemSetsOverride": "item_sets_override",
         "AdditionalItemSetsOverride": "additional_item_sets_override", "MinItemSets": "min_item_sets", "MaxItemSets": "max_item_sets",
         "NumItemSetsPower": "num_item_sets_power", "bSetsRandomWithoutReplacement": "sets_random_without_replacement",
         "MinQualityMultiplier": "min_quality_multiplier", "MaxQualityMultiplier": "max_quality_multiplier", "ItemSet": "item_set"}
ITEM = {"DescriptiveNameBase": "descriptive_name_base", "MaxItemQuantity": "max_item_quantity", "BaseItemWeight": "base_item_weight",
        "BaseCraftingResourceRequirements": "base_crafting_resource_requirements"}
KEPT = PROPS.keys() | ITEM.keys()
NUMBERS = {"FloatProperty": "<f", "DoubleProperty": "<d", "IntProperty": "<i", "UInt32Property": "<I", "Int64Property": "<q",
           "Int16Property": "<h", "UInt16Property": "<H", "Int8Property": "<b"}

# an entry's own defaults: the editor leaves them out, the files hold them (the rest has its default in arkparse's ItemEntry)
DEFAULTS = {"QualityPower": 1, "ChanceToActuallyGiveItem": 1, "RequiresMinQuality": 0, "MinRandomQuality": 0, "bIgnoreQuantityMultipliers": False}


class NotUnderstood(Exception):
    pass


class Package:
    """One .uasset: its names, imports, exports, and the properties of an export."""

    def __init__(self, data: bytes):
        self.b, self.p = data, 0
        if self.i32() != -1641380927:
            raise NotUnderstood("not a package")
        legacy = self.i32()
        self.p += 4 if legacy != -4 else 0
        ue4 = self.ue4 = self.i32()
        self.v = self.i32() if legacy <= -8 else 0
        self.p += 4
        if not 400 <= ue4 <= 410 and ue4 < 520:                 # the first are ARK: Survival Evolved's, nothing here is from between
            raise NotUnderstood(f"saved by an old editor ({ue4})")
        if self.v >= 1016:
            self.p += 24                                        # hash, size of the header
        for _ in range(self.i32()):
            self.p += 20
            if legacy >= -5:
                self.string()
        if self.v < 1016:
            self.p += 4
        self.string()
        self.p += 4
        names, names_at = self.i32(), self.i32()
        soft, soft_at = (self.i32(), self.i32()) if self.v >= 1008 else (0, 0)
        if ue4 >= 520:
            self.string()
            self.p += 8
        exports, exports_at, imports, imports_at = (self.i32() for _ in range(4))
        self.names, self.p = [], names_at
        for _ in range(names):
            self.names.append(self.string())
            self.p += 4 if ue4 >= 520 else 0
        self.soft, self.p = [], soft_at
        for _ in range(soft):
            self.soft.append(self.soft_path())
        self.imports, self.p = [], imports_at
        for _ in range(imports):
            self.name(), (kind := self.name())
            outer, name = self.i32(), self.name()
            if ue4 >= 520:
                self.name()
            if self.v >= 1003:
                self.p += 4
            self.imports.append((kind, outer, name))
        self.exports, self.p = [], exports_at
        for _ in range(exports):
            cls, sup, _, outer = (self.i32() for _ in range(4)) if ue4 >= 520 else (self.i32(), self.i32(), 0, self.i32())
            name = self.name()
            self.p += 4
            if ue4 < 520:
                at = (self.i32(), self.i32())[1]
                self.p += 12 + 16 + 4 + 4
                self.exports.append((cls, sup, outer, name, at))
                continue
            at = struct.unpack_from("<qq", data, self.p)[1]
            self.p += 28 + (16 if self.v < 1005 else 0) + (4 if self.v >= 1006 else 0) + 12 + (4 if self.v >= 1003 else 0) + 20
            self.p += 16 if self.v >= 1010 else 0
            self.exports.append((cls, sup, outer, name, at))

    def i32(self) -> int:
        self.p += 4
        return struct.unpack_from("<i", self.b, self.p - 4)[0]

    def u8(self) -> int:
        self.p += 1
        return self.b[self.p - 1]

    def string(self) -> str:
        n = self.i32()
        raw = self.b[self.p:self.p + abs(n) * (1 if n > 0 else 2)]
        self.p += len(raw)
        return raw.decode("latin1" if n > 0 else "utf-16le").rstrip("\0")

    def name(self) -> str:
        n, extra = self.i32(), self.i32()
        if not 0 <= n < len(self.names):
            raise NotUnderstood(f"name {n} at {self.p}")
        return self.names[n] + (f"_{extra - 1}" if extra else "")

    def soft_path(self) -> str:
        package, asset = (self.name(), self.name()) if self.v >= 1007 else (self.name(), "")
        self.string()
        return "" if package == "None" else f"{package}.{asset}" if asset else package

    def path(self, index: int) -> str:
        """The path of an object, "" for none."""
        if index == 0:
            return ""
        outer, name = self.imports[-index - 1][1:] if index < 0 else self.exports[index - 1][2:4]
        above = self.path(outer)
        return f"{above}.{name}" if above else name

    def defaults(self) -> tuple:
        """The properties of the class's default object, and the path of the class above it."""
        for cls, _, _, name, at in self.exports:
            if name.startswith("Default__"):
                self.p = at
                if self.v >= 1011 and self.u8():
                    raise NotUnderstood("overridden properties")
                got = self.properties()
                sparse = self.i32() if self.ue4 >= 520 and self.p + 12 <= len(self.b) else 0        # the values that all objects of a class share stand behind them, in a list of their own
                if sparse < 0 and -sparse <= len(self.imports) and self.imports[-sparse - 1][0].endswith("ScriptStruct"):
                    got.update(self.properties())
                return got, self.path(self.exports[cls - 1][1])
        raise NotUnderstood("no default object")

    def kind(self) -> tuple:
        return self.name(), [self.kind() for _ in range(self.i32())]

    def properties(self) -> dict:
        """{name: value}; a property of a kind that no loot table uses is left out."""
        out = {}
        while (prop := self.name()) != "None":
            truth = None
            if self.v >= 1012:
                kind, inner = self.kind()
                size, flags = self.i32(), self.u8()
                self.p += (4 if flags & 1 else 0) + (16 if flags & 2 else 0)
                if flags & 4:
                    raise NotUnderstood("property extensions")
                truth = bool(flags & 16)
            else:
                kind, size = self.name(), self.i32()
                self.p += 4
                inner = []
                if kind == "StructProperty":
                    inner = [(self.name(), [])]
                    self.p += 16 if self.ue4 >= 520 else 0
                elif kind == "BoolProperty":
                    truth = bool(self.u8())
                elif kind in ("ByteProperty", "EnumProperty", "ArrayProperty", "SetProperty", "OptionalProperty"):
                    inner = [(self.name(), [])]
                elif kind == "MapProperty":
                    inner = [(self.name(), []), (self.name(), [])]
                if self.ue4 >= 520 and self.u8():
                    self.p += 16
            end = self.p + size
            if kind == "BoolProperty":
                out[prop] = truth
            elif prop in KEPT or self.inside:
                out[prop] = self.value(kind, inner, end)
                if self.p != end:
                    raise NotUnderstood(f"{prop}: {end - self.p} bytes left of {size}")
            self.p = end
        return out

    inside = 0

    def value(self, kind: str, inner: list, end: int):
        if kind in NUMBERS:
            v, = struct.unpack_from(NUMBERS[kind], self.b, self.p)
            self.p += struct.calcsize(NUMBERS[kind])
            return v
        if kind == "StrProperty":
            return self.string()
        if kind == "NameProperty":
            return self.name()
        if kind in ("ObjectProperty", "ClassProperty"):
            return Ref(self.path(self.i32()))
        if kind in ("SoftObjectProperty", "SoftClassProperty"):
            return Ref(self.soft[self.i32()] if self.v >= 1008 else self.soft_path())
        if kind == "StructProperty":
            self.inside += 1
            v = self.properties()
            self.inside -= 1
            return v
        if kind == "ArrayProperty":
            n, (of, more) = self.i32(), inner[0]
            if of == "StructProperty" and self.ue4 >= 520 and self.v < 1012:        # UE5's older form says once what the elements are
                self.name(), self.name()
                self.p += 8
                self.name()
                self.p += 16
                if self.u8():
                    self.p += 16
            if of == "BoolProperty":
                return [bool(self.u8()) for _ in range(n)]
            return [self.value(of, more, end) for _ in range(n)]
        raise NotUnderstood(f"a {kind}")


class Ref(str):
    """The path of a class or object."""


def file_of(path: str) -> Path:
    return CONTENT / (path.split(".")[0][len("/Game/"):] + ".uasset")


LOST = set()


@lru_cache(maxsize=None)
def moved(path: str) -> str:
    """Where a class is now: a renamed one leaves a file that points on. One without a file is as it was, and named in ``LOST``."""
    if not path.startswith("/Game/") or not file_of(path).exists():
        if path:
            LOST.add(path)
        return path
    if file_of(path).stat().st_size > 20_000:                   # those that point on are 3 KB
        return path
    package = Package(file_of(path).read_bytes())
    if not any(package.path(e[0]).endswith(".ObjectRedirector") for e in package.exports):
        return path
    to, = (package.path(-i - 1) for i, x in enumerate(package.imports) if x[0].endswith("BlueprintGeneratedClass"))
    return moved(to)


@lru_cache(maxsize=None)
def native_of(path: str) -> str:
    """The class of the game's program a class is made from."""
    if not path.startswith("/Game/"):
        return path.rsplit(".", 1)[-1]
    return native_of(Package(file_of(moved(path)).read_bytes()).defaults()[1])


@lru_cache(maxsize=None)
def table(path: str) -> dict:
    """The loot (or item) properties of a class, with those of the classes above it."""
    if not path.startswith("/Game/"):
        return {}                                               # the game's program: its defaults are in no file
    if (now := moved(path)) != path:
        return table(now)                                       # renamed: this file only points on
    own, above = Package(file_of(path).read_bytes()).defaults()
    got = {**table(above), **{k: v for k, v in own.items() if k in KEPT}}
    if "ItemSet" in own:                                        # of a struct the file has what differs from the class above; a list is whole
        got["ItemSet"] = {"ItemSetOverride": Ref(""), **table(above).get("ItemSet", {}), **own["ItemSet"]}
    return got


def text(v) -> str:
    """A value as the editor's ``export_text`` writes it."""
    if isinstance(v, dict):                                     # nothing in it: the editor doesn't write it either
        return "(" + ",".join(f"{k}={text(x)}" for k, x in v.items()
                              if x != [] and (x != "" or isinstance(x, Ref)) and DEFAULTS.get(k) != x) + ")"
    if isinstance(v, list):
        return "(" + ",".join(text(x) for x in v) + ")"
    if isinstance(v, Ref):
        return f"\"/Script/Engine.BlueprintGeneratedClass'{moved(v)}'\"" if v else "None"
    if isinstance(v, (bool, int)):
        return str(v)
    if isinstance(v, float):
        return f"{v:.6f}"
    return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'


def item_record(path: str) -> dict:
    """What ``items_in_editor.py`` writes for one item. A stack of 1 and a weight of 0.5 are the game's own defaults: 325 known items say so."""
    props = {"MaxItemQuantity": 1, "BaseItemWeight": 0.5, **{k: v for k, v in table(path).items() if k in ITEM}}
    return {"path": path, "name": path.rsplit(".", 1)[1],
            **{ITEM[k]: [{"struct": text(x)} for x in v] if isinstance(v, list) else v for k, v in props.items()}}


def record(path: str) -> dict:
    """What ``loot_in_editor.py`` writes for one class."""
    props = {}
    for k, v in table(path).items():
        if k not in PROPS:
            continue
        if k.endswith("Override"):
            v = {"object": moved(v)} if v else None
        elif k == "ItemSet":
            v = {"struct": text(v)}
        elif isinstance(v, list):
            v = [{"struct": text(x)} for x in v]
        props[PROPS[k]] = v
    return {"path": path, "name": path.rsplit(".", 1)[1][:-2], "native": native_of(path), "props": props}


def refs(v):
    """The set assets a table names."""
    if isinstance(v, dict):
        for k, x in v.items():
            if k.endswith("Override") and isinstance(x, Ref) and x:
                yield moved(x)
            else:
                yield from refs(x)
    elif isinstance(v, list):
        for x in v:
            yield from refs(x)


def read(paths: list) -> tuple:
    """The tables of these classes as ``vanilla.json`` holds them, and what couldn't be read."""
    from arkparse.config.loot.repository import build_from_raw
    records, failed, todo, seen = [], {}, list(paths), set(paths)
    while todo:
        path = todo.pop()
        try:
            records.append(record(path))
            more = set(refs(table(path))) - seen
        except (NotUnderstood, OSError, struct.error, IndexError) as e:
            failed[path] = repr(e)
            continue
        seen |= more
        todo += more
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "list.json").write_text(json.dumps({"names": {}}), encoding="utf-8")
        (d / "raw_000.json").write_text(json.dumps({"records": records}), encoding="utf-8")
        build_from_raw(d, d / "out")
        return json.loads((d / "out" / "vanilla.json").read_text(encoding="utf-8"))["sources"], failed


def items_in(v):
    """The paths of the items a table names."""
    if isinstance(v, dict):
        for k, x in v.items():
            yield from ((moved(i) for i in x if i) if k == "Items" else items_in(x))
    elif isinstance(v, list):
        for x in v:
            yield from items_in(x)


def differences(a, b, at="") -> list:
    if isinstance(a, dict) and isinstance(b, dict):
        return [x for k in dict.fromkeys([*a, *b]) for x in differences(a.get(k), b.get(k), f"{at}.{k}")]
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [x for i, (p, q) in enumerate(zip(a, b)) for x in differences(p, q, f"{at}[{i}]")]
    if isinstance(a, float) and isinstance(b, (int, float)) and abs(a - b) <= 1e-5 * max(1, abs(a)):
        return []
    return [] if a == b else [f"{at}: {str(a)[:150]} -> {str(b)[:150]}"]


def check() -> int:
    known = json.loads((ASSETS / "vanilla.json").read_text(encoding="utf-8"))["sources"]
    got, failed = read([s["path"] for s in known])
    got, same = {s["path"]: s for s in got}, 0
    for s in known:
        if s["path"] in failed or s["path"] not in got:
            print("NOT READ", s["name"], failed.get(s["path"], "no loot"))
        elif d := differences(s, got[s["path"]]):
            print("DIFFERS", s["name"], len(d), *d[:4], sep="\n    ")
        else:
            same += 1
    from arkparse.config.gamedata import ITEMS_FILE, build_items
    items, right, gone = json.loads(ITEMS_FILE.read_text(encoding="utf-8")), 0, 0
    for name, was in items.items():
        try:
            now = json.loads(json.dumps(build_items([item_record(was["path"])])[name]))
        except (NotUnderstood, OSError, struct.error, IndexError, KeyError) as e:
            gone += 1
            print("ITEM NOT READ", was["path"], repr(e)[:100])
            continue
        if d := differences(was, now):
            print("ITEM DIFFERS", name, *d[:4], sep="\n    ")
        else:
            right += 1
    print(right, "of", len(items), "items the same,", gone, "not read")
    print(same, "of", len(known), "the same;", {p: e for p, e in failed.items() if p not in {s["path"] for s in known}})
    return 0


def files_of(want: set) -> dict:
    """Class names without _C -> the paths of the files with that name."""
    files = {}
    for folder, _, inside in os.walk(CONTENT):                  # once: a search per class takes minutes
        for f in want & {f[:-7] for f in inside if f.endswith(".uasset")}:
            files.setdefault(f, []).append(f"/Game/{Path(folder).relative_to(CONTENT).as_posix()}/{f}.{f}_C")
    return files


def add(names: list) -> int:
    vanilla = json.loads((ASSETS / "vanilla.json").read_text(encoding="utf-8"))
    classes = json.loads((ASSETS / "classes.json").read_text(encoding="utf-8"))
    have = {s["name"].lower() for s in vanilla["sources"]}      # to the game double and Double are one class
    want = {n.removesuffix("_C") for n in names}
    files = files_of(want)
    wrong = {n: files.get(n, []) for n in want if len(files.get(n, [])) != 1 or f"{n}_C".lower() in have}
    if wrong:
        raise SystemExit(f"nothing added: already there, or not one file: {wrong}")
    paths = sorted(p for (p,) in files.values())
    new, failed = read(paths)
    if failed or len(new) != len(paths):
        raise SystemExit(f"nothing added: {failed or 'a class without loot'}")
    vanilla["sources"] = sorted(vanilla["sources"] + new, key=lambda s: (s["area"], s["kind"], s["name"].lower()))
    vanilla["about"].update(sources=len(vanilla["sources"]), item_sets=sum(len(s["loot"]["sets"]) for s in vanilla["sources"]))
    items = {i for s in new for st in s["loot"]["sets"] for e in st["entries"] for i in e["items"]}
    print("named, but without a file here:", sorted(LOST))
    print(len(new), "tables added; items new to classes.json:", sorted(items - set(classes["items"])))
    classes["items"] = sorted(set(classes["items"]) | items)
    for name, data in (("vanilla.json", vanilla), ("classes.json", classes)):
        (ASSETS / name).write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    return 0


def add_items(names: list) -> int:
    from arkparse.config.gamedata import ITEMS_FILE, build_items
    known = json.loads(ITEMS_FILE.read_text(encoding="utf-8"))
    want = {n.removesuffix("_C") for n in names}
    files = files_of(want) if want else {}
    wrong = {n: files.get(n, []) for n in want if len(files.get(n, [])) != 1 or f"{n}_C" in known}
    if wrong:
        raise SystemExit(f"nothing added: already there, or not one file: {wrong}")
    todo, seen = [s["path"] for s in json.loads((ASSETS / "vanilla.json").read_text(encoding="utf-8"))["sources"]], set()
    named = {p for (p,) in files.values()}
    while todo:
        path = todo.pop()
        if path not in seen:
            seen.add(path)
            named |= set(items_in(table(path)))
            todo += refs(table(path))
    new = build_items([item_record(p) for p in sorted(named) if p.rsplit(".", 1)[1] not in known])
    if nameless := [k for k, v in new.items() if not v["display"].strip()]:
        raise SystemExit(f"nothing added: without a name: {nameless}")
    for name, was in known.items():                             # an update of the game changes recipes; another name is only told
        try:
            now = json.loads(json.dumps(build_items([item_record(was["path"])])[name]))
        except (NotUnderstood, OSError, struct.error, IndexError, KeyError):
            continue                                            # renamed or gone: saves can still hold it
        for k in ("display", "stack", "weight", "craft"):
            if differences(was[k], now[k]):
                print("NOT CHANGED" if k == "display" else "CHANGED", name, k, was[k], "->", now[k])
                if k != "display":
                    was[k] = now[k]
    print(len(new), "items added:", {k: v["display"] for k, v in new.items()})
    called = {}
    for k, v in {**known, **new}.items():
        called.setdefault(v["display"].strip().lower(), []).append(k)
    print("one name for several items:", [v for v in called.values() if len(v) > 1 and new.keys() & set(v)])
    ITEMS_FILE.write_text(json.dumps(dict(sorted({**known, **new}.items())), separators=(",", ":")), encoding="utf-8")
    classes = json.loads((ASSETS / "classes.json").read_text(encoding="utf-8"))      # what the loot check knows
    classes["items"] = sorted(set(classes["items"]) | new.keys())
    (ASSETS / "classes.json").write_text(json.dumps(classes, separators=(",", ":")), encoding="utf-8")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["check", "add", "items"])
    ap.add_argument("names", nargs="*")
    a = ap.parse_args()
    sys.exit(check() if a.step == "check" else add_items(a.names) if a.step == "items" else add(a.names))
