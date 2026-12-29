"""The vanilla loot repository: every crate and loot inventory of the game, as extracted from the DevKit.

``assets/loot/vanilla.json`` holds one record per loot source (supply crates, dino-drop and other loot
inventories) with the source's own roll settings and its item sets *inlined*: a set that points at a shared
``LootItemSet_*`` asset is copied in, because a Game.ini override cannot reference set assets. Each record
can become a :class:`~arkparse.config.loot.model.CrateLoot`, the starting point of an override.

``assets/loot/classes.json`` lists item, engram, creature and spawn-container class names for pickers and the
validator.

Built by ``tools/devkit_extract/loot.py`` (:func:`build_from_raw`).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from ..ue_struct import StructSyntaxError, class_name, parse_struct
from .model import CrateLoot, ItemSet

ASSETS = Path(__file__).resolve().parent.parent.parent / "assets" / "loot"

# top content folder -> map it belongs to ("" = shared by several maps)
AREAS = {
    "PrimalEarth": "Shared (The Island and others)", "Aberration": "Aberration", "ScorchedEarth": "Scorched Earth", "Extinction": "Extinction",
    "Genesis": "Genesis: Part 1", "Genesis2": "Genesis: Part 2", "Valguero": "Valguero", "Fjordur": "Fjordur",
    "LostColony": "Lost Colony", "Ragnarok": "Ragnarok", "TheCenter": "The Center", "CrystalIsles": "Crystal Isles",
    "Astraeos": "Astraeos", "Aquatica": "Aquatica", "FjordurOfficial": "Fjordur", "TidesOfFortune": "Tides of Fortune",
    "Frontier": "Frontier pack", "Wasteland": "Wasteland pack", "ASA": "Shared (Ascended creatures)",
    "LostIsland": "Lost Island", "EndGame": "Genesis / end game",
}


def _area(path: str) -> str:
    parts = path.strip("/").split("/")
    if len(parts) > 3 and parts[0] == "Game" and parts[1] in ("Mods", "Packs"):
        return parts[2]       # /Game/Mods/Astraeos/..., /Game/Packs/TidesOfFortune/...
    return parts[1] if len(parts) > 2 and parts[0] == "Game" else ""


def kind_of(name: str, native: str) -> str:
    n = name.lower()
    if native == "PrimalInventoryComponent" or "inventorycomponent" in n:
        return "dino_drop" if "drop" in n or "boss" in n else "inventory"
    if "artifact" in n:
        return "artifact"
    if "beaver" in n or "dam" in n:
        return "beaver_dam"
    if "cave" in n:
        return "cave"
    if "ocean" in n or "underwater" in n:
        return "ocean"
    if "boss" in n or "tekcave" in n:
        return "boss"
    if "supplycrate" in n or "crate" in n:
        return "supply_drop"
    return "other"


@dataclass
class LootSource:
    name: str                     # class name, e.g. SupplyCrate_Level03_C (what an override names)
    path: str                     # asset class path
    kind: str                     # supply_drop | cave | ocean | boss | dino_drop | beaver_dam | artifact | inventory | other
    area: str                     # top content folder (PrimalEarth, Aberration, ...)
    loot: CrateLoot               # roll settings + inlined sets
    quality: List[float] = field(default_factory=lambda: [1.0, 1.0])   # the source's own quality multiplier
    parent: str = ""
    issues: List[str] = field(default_factory=list)

    @property
    def map(self) -> str:
        return AREAS.get(self.area, self.area)

    def to_dict(self) -> dict:
        return {"name": self.name, "path": self.path, "kind": self.kind, "area": self.area, "map": self.map,
                "quality": self.quality, "parent": self.parent, "issues": self.issues, "loot": self.loot.to_dict()}

    @classmethod
    def from_dict(cls, d: dict) -> "LootSource":
        return cls(d["name"], d["path"], d["kind"], d.get("area", ""), CrateLoot.from_dict(d["loot"]),
                   d.get("quality", [1.0, 1.0]), d.get("parent", ""), d.get("issues", []))

    def override(self) -> CrateLoot:
        """A fresh copy of this source's table, ready to edit into a ``ConfigOverrideSupplyCrateItems`` line."""
        return CrateLoot.from_dict(self.loot.to_dict())


class Repository:
    def __init__(self, sources: Iterable[LootSource], classes: Optional[dict] = None, about: Optional[dict] = None):
        self.sources: Dict[str, LootSource] = {s.name.lower(): s for s in sources}
        self.classes = classes or {}
        self.about = about or {}
        self._item_names = None

    @classmethod
    def load(cls, folder: Path = ASSETS) -> "Repository":
        v = json.loads((folder / "vanilla.json").read_text(encoding="utf-8"))
        c = folder / "classes.json"
        classes = json.loads(c.read_text(encoding="utf-8")) if c.exists() else {}
        return cls([LootSource.from_dict(d) for d in v["sources"]], classes, v.get("about"))

    def __len__(self):
        return len(self.sources)

    def __iter__(self):
        return iter(self.sources.values())

    def get(self, name: str) -> Optional[LootSource]:
        return self.sources.get(class_name(name).lower())

    def by_kind(self, kind: str) -> List[LootSource]:
        return [s for s in self if s.kind == kind]

    def by_area(self) -> Dict[str, List[LootSource]]:
        out: Dict[str, List[LootSource]] = {}
        for s in self:
            out.setdefault(s.area, []).append(s)
        return out

    def search(self, text: str) -> List[LootSource]:
        t = text.lower()
        return [s for s in self if t in s.name.lower() or any(t in x.lower() for st in s.loot.sets
                                                              for e in st.entries for x in e.items)]

    def item_names(self) -> set:
        if self._item_names is None:
            self._item_names = {(x["name"] if isinstance(x, dict) else x).lower() for x in self.classes.get("items", [])}
        return self._item_names

    def known_item(self, cls: str) -> Optional[bool]:
        """``True``/``False`` when the class list is loaded, ``None`` when it is not available."""
        names = self.item_names()
        return (class_name(cls).lower() in names) if names else None

    def sources_with_item(self, cls: str) -> List[LootSource]:
        c = class_name(cls).lower()
        return [s for s in self if any(c == x.lower() for st in s.loot.sets for e in st.entries for x in e.items)]


@lru_cache(maxsize=1)
def default_repository() -> Repository:
    return Repository.load()


# ------------------------------------------------------------------------------------------- building

def _struct_text(v) -> Optional[str]:
    if isinstance(v, dict) and "struct" in v:
        return v["struct"]
    return None


def _obj(v) -> str:
    if isinstance(v, dict) and v.get("object"):
        return v["object"]
    return ""


def _num(v, default):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _set_from_text(text: str, issues: List[str], where: str) -> Optional[ItemSet]:
    try:
        s = parse_struct(text)
    except (ValueError, StructSyntaxError) as e:
        issues.append(f"{where}: unreadable set ({e})")
        return None
    if not isinstance(s, dict):
        return None
    return ItemSet.from_struct(s)


def build_from_raw(work: Path, out_dir: Path) -> dict:
    """Turn the editor's raw dump (``list.json`` + ``raw_*.json``) into ``vanilla.json`` and ``classes.json``."""
    work, out_dir = Path(work), Path(out_dir)
    listing = json.loads((work / "list.json").read_text(encoding="utf-8"))
    records = []
    for p in sorted(work.glob("raw_[0-9][0-9][0-9].json")):
        records += json.loads(p.read_text(encoding="utf-8"))["records"]
    by_path = {r["path"]: r for r in records}

    # shared set assets: PrimalSupplyCrateItemSet (CDO item_set) and PrimalSupplyCrateItemSets (CDO item_sets)
    def shared_sets(path: str, issues: List[str], where: str, seen=()) -> List[ItemSet]:
        rec = by_path.get(path) or by_path.get(path + "_C")
        if rec is None:
            issues.append(f"{where}: set asset {path.rsplit('/', 1)[-1]} was not extracted")
            return []
        props = rec.get("props", {})
        out = []
        if _struct_text(props.get("item_set")):
            st = _set_from_text(_struct_text(props["item_set"]), issues, where)
            if st:
                out.append(st)
        for v in props.get("item_sets") or []:
            out += resolve_set(v, issues, where, seen + (path,))
        for st in out:
            st.source = st.source or class_name(path)
        return out

    def resolve_set(v, issues, where, seen=()) -> List[ItemSet]:
        text = _struct_text(v)
        if not text:
            return []
        st = _set_from_text(text, issues, where)
        if st is None:
            return []
        ref = st.extra.pop("ItemSetOverride", None)
        ref_path = _ref_path(ref)
        if ref_path and ref_path not in seen:
            shared = shared_sets(ref_path, issues, where, seen)
            if shared:
                # the override replaces the inline set's contents but the crate's set weight still applies
                for s in shared:
                    if st.weight != 1.0 and s.weight == 1.0:
                        s.weight = st.weight
                return shared
        return [st]

    sources, item_sets_count, issues_total = [], 0, 0
    for r in records:
        props = r.get("props") or {}
        nat = r.get("native", "")
        if nat in ("PrimalSupplyCrateItemSet", "PrimalSupplyCrateItemSets"):
            continue
        issues: List[str] = []
        if r.get("error"):
            issues.append("not extracted: " + r["error"].strip().splitlines()[-1][:200])
        sets: List[ItemSet] = []
        own = props.get("item_sets") or []
        ovr = _obj(props.get("item_sets_override"))
        if ovr:
            sets += shared_sets(_class_path(ovr), issues, r["name"])
        else:
            for v in own:
                sets += resolve_set(v, issues, r["name"])
        add_ovr = _obj(props.get("additional_item_sets_override"))
        if add_ovr:
            sets += shared_sets(_class_path(add_ovr), issues, r["name"])
        for v in props.get("additional_item_sets") or []:
            sets += resolve_set(v, issues, r["name"])
        if not sets and r.get("error") is None and not own:
            continue  # an inventory without loot
        for st in sets:
            for e in st.entries:
                if e.weights_mismatch:
                    issues.append(f"set '{st.name}', entry '{e.name}': {len(e.items)} items but {len(e.weights)} weights")
        loot = CrateLoot(
            crate=r["name"],
            sets=sets,
            min_sets=_num(props.get("min_item_sets"), 1.0),
            max_sets=_num(props.get("max_item_sets"), 1.0),
            sets_power=_num(props.get("num_item_sets_power"), 1.0),
            sets_without_replacement=bool(props.get("sets_random_without_replacement", False)),
        )
        q = [_num(props.get("min_quality_multiplier"), 1.0), _num(props.get("max_quality_multiplier"), 1.0)]
        name = r["name"] if r["name"].endswith("_C") else r["name"] + "_C"
        src = LootSource(name, r["path"], kind_of(r["name"], nat), _area(r["path"]), loot, q,
                         (r.get("parent") or "").rsplit(".", 1)[-1].strip("'\""), issues)
        sources.append(src)
        item_sets_count += len(sets)
        issues_total += len(issues)

    sources.sort(key=lambda s: (s.area, s.kind, s.name.lower()))
    out_dir.mkdir(parents=True, exist_ok=True)
    about = {"extracted_from": "ARK DevKit", "sources": len(sources), "item_sets": item_sets_count}
    (out_dir / "vanilla.json").write_text(
        json.dumps({"about": about, "sources": [s.to_dict() for s in sources]}, separators=(",", ":")),
        encoding="utf-8")
    classes = {k: sorted({x["name"] for x in v}) for k, v in listing["names"].items()}
    # items whose native class the registry scan did not match (item traits, ...) are real: loot names them
    referenced = {i for s in sources for st in s.loot.sets for e in st.entries for i in e.items}
    classes["items"] = sorted(set(classes.get("items", [])) | referenced)
    (out_dir / "classes.json").write_text(json.dumps(classes, separators=(",", ":")), encoding="utf-8")
    item_records = [r for p in sorted(work.glob("items_[0-9][0-9][0-9].json"))
                    for r in json.loads(p.read_text(encoding="utf-8"))["records"]]
    if item_records:
        from ..gamedata import ITEMS_FILE, build_items
        ITEMS_FILE.parent.mkdir(parents=True, exist_ok=True)
        ITEMS_FILE.write_text(json.dumps(build_items(item_records), separators=(",", ":")), encoding="utf-8")
    kinds: Dict[str, int] = {}
    for s in sources:
        kinds[s.kind] = kinds.get(s.kind, 0) + 1
    return {"sources": len(sources), "item_sets": item_sets_count, "issues": issues_total, "kinds": kinds,
            "classes": {k: len(v) for k, v in classes.items()}}


def _ref_path(ref) -> str:
    """Asset path of an ``ItemSetOverride=BlueprintGeneratedClass'/Game/.../X.X_C'`` value ('' for None)."""
    if ref is None:
        return ""
    s = str(ref).strip()
    if s in ("", "None"):
        return ""
    if "'" in s:
        s = s.split("'", 1)[1].rsplit("'", 1)[0].strip('"')
    return s if s.startswith("/") else ""


def _class_path(obj_path: str) -> str:
    """``/Game/X/Y.Y_C`` from an object path that may carry a class prefix or a ``Default__`` CDO name."""
    s = _ref_path(obj_path) or obj_path
    s = re.sub(r"\.Default__", ".", s)
    return s
