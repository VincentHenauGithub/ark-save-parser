from typing import Dict, List, Optional, Tuple, Union
from uuid import UUID

from arkparse.enums import ArkDinoTrait, ArkStat
from arkparse.logging import ArkSaveLogger
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.object_model.misc.fertilized_egg import FertilizedEgg
from arkparse.parsing import GameObjectReaderConfiguration
from arkparse.saves.asa_save import AsaSave


class EggApi:
    """The fertilized eggs of a save, and the embryos and seeds that hold an unborn dino in the same
    way: in structures, dinos and players, and on the ground. `get_all` reads the save once."""

    def __init__(self, save: AsaSave):
        self.save = save
        self._eggs: Optional[Dict[UUID, FertilizedEgg]] = None

    def _dropped_items(self) -> Dict[UUID, ArkGameObject]:
        """What lies on the ground, by the item it holds."""
        config = GameObjectReaderConfiguration(
            blueprint_name_filter=lambda name: name is not None and "DroppedItemGeneric" in name)
        dropped = {}
        for actor in self.save.get_game_objects(config).values():
            item = actor.get_property_value("MyItem")
            if item is not None and item.value:
                dropped[UUID(item.value)] = actor
        return dropped

    def get_all(self) -> Dict[UUID, FertilizedEgg]:
        """Every egg, embryo and seed (`is_embryo` tells them apart)."""
        if self._eggs is None:
            objects = self.save.get_game_objects(GameObjectReaderConfiguration(property_names=FertilizedEgg.PROPERTIES))
            dropped = self._dropped_items()
            eggs = {}
            for key, obj in objects.items():
                if not FertilizedEgg.is_one(obj):
                    continue
                try:
                    eggs[key] = FertilizedEgg.from_object(obj, self.save, dropped.get(key))
                except Exception as e:
                    if not ArkSaveLogger._allow_invalid_objects:
                        raise
                    ArkSaveLogger.error_log(f"Failed to parse egg {key}: {e}")
            self._eggs = eggs
        return dict(self._eggs)

    def get_all_filtered(self, dino_classes: Union[str, List[str]] = None, level_lower_bound: int = None,
                         level_upper_bound: int = None, stat_minimum: int = None, stats: List[ArkStat] = None,
                         traits: List[ArkDinoTrait] = None, is_female: bool = None, is_bred: bool = None,
                         is_embryo: bool = None, is_on_ground: bool = None, tribe_id: int = None,
                         container_uuid: UUID = None) -> Dict[UUID, FertilizedEgg]:
        """The eggs that fit everything given.

        `dino_classes` are the blueprints of what hatches (such as `Classes.dinos.rex`). `stat_minimum`
        counts the points of the parents and of mutations together, in any of `stats` (all when left
        out). An egg that doesn't tell its sex fits neither value of `is_female`."""
        if isinstance(dino_classes, str):
            dino_classes = [dino_classes]

        def fits(egg: FertilizedEgg) -> bool:
            return ((dino_classes is None or egg.dino_class in dino_classes)
                    and (level_lower_bound is None or egg.level >= level_lower_bound)
                    and (level_upper_bound is None or egg.level <= level_upper_bound)
                    and (stat_minimum is None or any(egg.get_stat(s) >= stat_minimum for s in stats or ArkStat))
                    and (traits is None or any(t.trait in traits for t in egg.gene_traits))
                    and (is_female is None or egg.is_female is is_female)
                    and (is_bred is None or egg.is_bred is is_bred)
                    and (is_embryo is None or egg.is_embryo is is_embryo)
                    and (is_on_ground is None or egg.is_on_ground is is_on_ground)
                    and (tribe_id is None or egg.tribe_id == tribe_id)
                    and (container_uuid is None or getattr(egg.container, "uuid", None) == container_uuid))

        return {key: egg for key, egg in self.get_all().items() if fits(egg)}

    def get_best_egg_for_stat(self, dino_classes: Union[str, List[str]] = None, stat: ArkStat = None,
                              base_stat: bool = False, mutated_stat: bool = False,
                              **filters) -> Tuple[Optional[FertilizedEgg], Optional[int], Optional[ArkStat]]:
        """The egg with the most points in a stat, how many, and the stat (the best of all when `stat`
        is left out); where it is are its `container` and `location`. With `base_stat` or
        `mutated_stat` only those points count. `filters` are those of `get_all_filtered`."""
        if base_stat and mutated_stat:
            raise ValueError("Cannot specify both base_stat and mutated_stat")

        best = (None, None, None)
        for egg in self.get_all_filtered(dino_classes, **filters).values():
            for s in ArkStat if stat is None else [stat]:
                value = egg.get_stat(s, base=not mutated_stat, mutated=not base_stat)
                if best[1] is None or value > best[1]:
                    best = (egg, value, s)
        return best

    def count_by_species(self, eggs: Dict[UUID, FertilizedEgg] = None) -> Dict[Optional[str], int]:
        """How many eggs there are of each species, stacks counted by their quantity; None for unknown ones."""
        counts: Dict[Optional[str], int] = {}
        for egg in (self.get_all() if eggs is None else eggs).values():
            counts[egg.species] = counts.get(egg.species, 0) + egg.quantity
        return counts
