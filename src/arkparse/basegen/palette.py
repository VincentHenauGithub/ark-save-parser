"""Templates for generated pieces, harvested from a "palette" spot in a save.

You build one of every piece the generator may use near a sign whose text contains
"palette". `harvest` finds the sign, takes one structure of every class around it
and stores each (with its inventory) as a template in the save's own object format.
`TemplateStore` reads them back.
"""
from __future__ import annotations

import json
import math
import shutil
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Union
from uuid import UUID

from arkparse.api.structure_api import StructureApi
from arkparse.object_model.structures import Structure, StructureWithInventory
from arkparse.parsing.game_object_reader_configuration import GameObjectReaderConfiguration
from arkparse.saves.asa_save import AsaSave

from .categories import category_of, class_name
from .sockets import class_key, shape_key

AnyStructure = Union[Structure, StructureWithInventory]
TEMPLATE_FILE = "template.json"


def sign_text(structure: AnyStructure) -> str:
    return str(structure.object.get_property_value("SignText") or "")


def find_signs(save: AsaSave, text: str = "palette") -> List[AnyStructure]:
    """Signs whose text contains `text` (any case)."""
    api = StructureApi(save)
    signs = api.get_all(GameObjectReaderConfiguration(
        blueprint_name_filter=lambda name: name is not None and "Sign" in name))
    return [s for s in signs.values() if text.lower() in sign_text(s).lower()]


def structures_near(save: AsaSave, centre: AnyStructure, radius: float) -> Dict[UUID, AnyStructure]:
    """Structures within `radius` uu of `centre` (found from the actor transforms, so
    only those are parsed), with their inventories."""
    c = centre.location
    near = {u for u, t in save.save_context.actor_transforms.items()
            if not t.in_cryopod and math.dist((t.x, t.y, t.z), (c.x, c.y, c.z)) <= radius}
    api = StructureApi(save)
    return api.get_all(GameObjectReaderConfiguration(uuid_filter=lambda u: u in near), bypass_inventory=False)


@dataclass
class HarvestReport:
    marker: Optional[UUID]
    folder: Path
    templates: Dict[str, Path] = field(default_factory=dict)  # class key -> template folder
    seen: Counter = field(default_factory=Counter)             # class key -> how many were near the marker
    skipped: List[str] = field(default_factory=list)           # why pieces were left out

    def missing(self, wanted: Iterable[str]) -> List[str]:
        """Which of `wanted` (classes or blueprints) have no template."""
        return sorted({class_key(w) for w in wanted} - set(self.templates))


def _pick(candidates: List[AnyStructure]) -> AnyStructure:
    # Prefer an undamaged piece, then a stable choice.
    return sorted(candidates, key=lambda s: (-(s.current_health or 0) / (s.max_health or 1), str(s.object.uuid)))[0]


def harvest(save: AsaSave, folder: Path, radius: float = 6000.0, text: str = "palette",
            marker: Optional[AnyStructure] = None, same_owner: bool = True,
            keep: Callable[[AnyStructure], bool] = lambda s: True) -> HarvestReport:
    """Store one template per structure class found within `radius` uu of the palette
    sign (or of `marker`), replacing older templates of the same class in `folder`."""
    if marker is None:
        signs = find_signs(save, text)
        if not signs:
            raise ValueError(f"No sign with '{text}' on it in this save")
        if len(signs) > 1:
            raise ValueError(f"{len(signs)} signs with '{text}' on them; keep one, or pass the marker")
        marker = signs[0]
    folder = Path(folder)
    report = HarvestReport(marker.object.uuid, folder)

    by_class: Dict[str, List[AnyStructure]] = {}
    for s in structures_near(save, marker, radius).values():
        if s.object.uuid == marker.object.uuid:
            continue
        if s.location is None:
            report.skipped.append(f"{s.object.uuid} ({class_name(s.object.blueprint)}): no transform")
            continue
        if same_owner and marker.owner is not None and not s.is_owned_by(marker.owner):
            report.skipped.append(f"{s.object.uuid} ({class_name(s.object.blueprint)}): other owner")
            continue
        if not keep(s):
            continue
        by_class.setdefault(class_key(s.object.blueprint), []).append(s)

    folder.mkdir(parents=True, exist_ok=True)
    for key, candidates in sorted(by_class.items()):
        chosen = _pick(candidates)
        target = folder / key
        if target.exists():
            shutil.rmtree(target)
        if isinstance(chosen, StructureWithInventory) and chosen.inventory is None:
            report.skipped.append(f"{chosen.object.uuid} ({key}): its inventory is missing, stored without one")
            Structure.store_binary(chosen, target)
        else:
            chosen.store_binary(target)
        blueprint = chosen.object.blueprint
        (target / TEMPLATE_FILE).write_text(json.dumps({
            "blueprint": blueprint, "class": key, "shape": shape_key(blueprint),
            "category": category_of(blueprint).value, "uuid": str(chosen.object.uuid),
            "inventory": str(chosen.inventory.object.uuid) if isinstance(chosen, StructureWithInventory)
            and chosen.inventory is not None else None,
            "max_health": chosen.max_health, "save_version": save.save_context.save_version,
            "harvested_at": time.time(), "seen": len(candidates),
        }, indent=2))
        report.templates[key] = target
        report.seen[key] = len(candidates)
    return report


class TemplateStore:
    """Harvested templates, one folder per class."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)

    def classes(self) -> List[str]:
        if not self.folder.exists():
            return []
        return sorted(p.name for p in self.folder.iterdir() if (p / TEMPLATE_FILE).exists())

    def info(self, cls: str) -> dict:
        return json.loads((self.folder / class_key(cls) / TEMPLATE_FILE).read_text())

    def path(self, cls: str) -> Path:
        p = self.folder / class_key(cls)
        if not (p / TEMPLATE_FILE).exists():
            raise KeyError(f"No template for {cls}")
        return p

    def has(self, cls: str) -> bool:
        return (self.folder / class_key(cls) / TEMPLATE_FILE).exists()

    def missing(self, wanted: Iterable[str]) -> List[str]:
        return sorted({class_key(w) for w in wanted if not self.has(w)})


class TemplateChain:
    """Several template stores in order: a class's template comes from the first that has
    it (the harvested palette before templates taken from exports, say)."""

    def __init__(self, stores):
        self.stores = list(stores)

    def _first(self, cls: str) -> Optional[TemplateStore]:
        return next((s for s in self.stores if s.has(cls)), None)

    def has(self, cls: str) -> bool:
        return self._first(cls) is not None

    def path(self, cls: str) -> Path:
        store = self._first(cls)
        if store is None:
            raise KeyError(f"No template for {cls}")
        return store.path(cls)

    def info(self, cls: str) -> dict:
        store = self._first(cls)
        if store is None:
            raise KeyError(f"No template for {cls}")
        return store.info(cls)

    def classes(self) -> List[str]:
        return sorted({c for s in self.stores for c in s.classes()})

    def missing(self, wanted: Iterable[str]) -> List[str]:
        return sorted({class_key(w) for w in wanted if not self.has(w)})


def harvest_classes(save: AsaSave, folder: Path, wanted: Iterable[str], replace: bool = False,
                    keep: Callable[[AnyStructure], bool] = lambda s: True) -> HarvestReport:
    """Store one template per class in `wanted` (class names, ``Gate_Metal_C`` say) taken
    from anywhere in `save`, for pieces no palette has (gates, forcefields, plant turrets):
    the least damaged one with a whole inventory. Classes already in `folder` are kept
    unless `replace`."""
    folder = Path(folder)
    report = HarvestReport(None, folder)
    store = TemplateStore(folder)
    todo = {class_key(w) for w in wanted if replace or not store.has(w)}
    if not todo:
        return report
    api = StructureApi(save)
    found = api.get_all(GameObjectReaderConfiguration(
        blueprint_name_filter=lambda name: name is not None and class_key(name) in todo), bypass_inventory=False)
    by_class: Dict[str, List[AnyStructure]] = {}
    for s in found.values():
        if s.location is None or not keep(s):
            continue
        if isinstance(s, StructureWithInventory) and s.inventory is None:
            continue
        by_class.setdefault(class_key(s.object.blueprint), []).append(s)
    folder.mkdir(parents=True, exist_ok=True)
    for key, candidates in sorted(by_class.items()):
        chosen = _pick(candidates)
        target = folder / key
        if target.exists():
            shutil.rmtree(target)
        chosen.store_binary(target)
        blueprint = chosen.object.blueprint
        (target / TEMPLATE_FILE).write_text(json.dumps({
            "blueprint": blueprint, "class": key, "shape": shape_key(blueprint),
            "category": category_of(blueprint).value, "uuid": str(chosen.object.uuid),
            "inventory": str(chosen.inventory.object.uuid) if isinstance(chosen, StructureWithInventory)
            and chosen.inventory is not None else None,
            "max_health": chosen.max_health, "save_version": save.save_context.save_version,
            "harvested_at": time.time(), "seen": len(candidates),
        }, indent=2))
        report.templates[key] = target
        report.seen[key] = len(candidates)
    return report
