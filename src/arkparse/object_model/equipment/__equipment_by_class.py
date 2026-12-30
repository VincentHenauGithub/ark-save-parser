import json
from typing import Dict, List, Optional
from uuid import UUID

from arkparse import AsaSave
from arkparse.enums import ArkEquipmentStat
from arkparse.logging import ArkSaveLogger
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.utils.json_utils import DefaultJsonEncoder

from .__equipment import Equipment
from .__game_stats import game_base, game_scale, raw_value


class EquipmentByClass(Equipment):
    """Equipment of which each class has stats of its own: a turret does damage, wheels don't.

    ``_FIELDS`` names the attribute and the JSON key of each stat the kind can have. An attribute is None when the item's
    class doesn't use that stat, by the game's own table (``__game_stats``)."""

    _FIELDS: Dict[ArkEquipmentStat, tuple[str, str]] = {}
    # Shown like a weapon's damage: a percentage, 100 for a plain item.
    _PERCENT_OF_BASE: tuple[ArkEquipmentStat, ...] = ()
    # The game shows no more than this, whatever the saved number is.
    _MAX: Dict[ArkEquipmentStat, float] = {}

    @classmethod
    def stats_of(cls, bp: str) -> List[ArkEquipmentStat]:
        """The stats that items of this class have."""
        return [stat for stat in cls._FIELDS if game_base(bp, stat.value) is not None]

    @classmethod
    def shown_value(cls, bp: str, stat: ArkEquipmentStat, internal_value: int) -> float:
        """What the game shows for a saved stat value."""
        if stat not in cls.stats_of(bp):
            raise ValueError(f"Stat {stat} is not valid for {bp}")
        value = cls._base(bp, stat) * (1 + game_scale(bp, stat.value) * internal_value)
        return round(min(value, cls._MAX.get(stat, value)), 1)

    @classmethod
    def json_stats(cls, obj: ArkGameObject) -> Dict[str, Optional[float]]:
        """The stats of an item by their JSON keys, only those its class has."""
        return {cls._FIELDS[stat][1]: cls.shown_value(obj.blueprint, stat, cls._saved(obj, stat)) for stat in cls.stats_of(obj.blueprint)}

    @classmethod
    def _base(cls, bp: str, stat: ArkEquipmentStat) -> float:
        return 100.0 if stat in cls._PERCENT_OF_BASE else game_base(bp, stat.value)

    @staticmethod
    def _saved(obj: ArkGameObject, stat: ArkEquipmentStat) -> int:
        return obj.get_property_value("ItemStatValues", position=stat.value, default=0)

    def __init_props__(self):
        super().__init_props__()

        has = self.stats_of(self.object.blueprint)
        for stat, (field, _) in self._FIELDS.items():
            setattr(self, field, self.get_actual_value(stat, self._saved(self.object, stat)) if stat in has else None)

    def __init__(self, uuid: UUID = None, save: AsaSave = None):
        super().__init__(uuid, save=save)

    @classmethod
    def from_object(cls, obj: ArkGameObject):
        item = cls()
        item.object = obj
        item.__init_props__()

        return item

    @staticmethod
    def generate_from_template(class_: str, save: AsaSave, is_bp: bool):
        raise ValueError(f"Cannot generate {class_}: there is no template for this kind of equipment")

    def get_implemented_stats(self) -> list:
        return self.stats_of(self.object.blueprint)

    def get_average_stat(self, __stats = []) -> float:
        values = __stats + [self.get_internal_value(stat) for stat in self.get_implemented_stats()]
        return sum(values) / len(values) if values else 0

    def get_actual_value(self, stat: ArkEquipmentStat, internal_value: int) -> float:
        return self.shown_value(self.object.blueprint, stat, internal_value)

    def get_internal_value(self, stat: ArkEquipmentStat) -> int:
        bp = self.object.blueprint
        if stat not in self.stats_of(bp):
            raise ValueError(f"Stat {stat} is not valid for {bp}")
        return raw_value(getattr(self, self._FIELDS[stat][0]), self._base(bp, stat), game_scale(bp, stat.value))

    def set_stat(self, stat: ArkEquipmentStat, value: float):
        if stat not in self.get_implemented_stats():
            raise ValueError(f"Stat {stat} is not valid for {self.object.blueprint}")
        field = self._FIELDS[stat][0]
        setattr(self, field, min(value, self._MAX.get(stat, value)))
        if self._set_internal_stat_value(self.get_internal_value(stat), stat):
            setattr(self, field, self.get_actual_value(stat, 65535))
            ArkSaveLogger.warning_log(f"{field} clipped to {getattr(self, field)} for {self.object.blueprint}")

    def __str__(self):
        stats = "".join(f"{key}: {value} - " for key, value in self.json_stats(self.object).items())
        return f"{type(self).__name__}: {self.get_short_name()} - {stats}" + super().__str__().lstrip()

    def to_json_obj(self):
        json_obj = super().to_json_obj()
        json_obj.update({self._FIELDS[stat][1]: getattr(self, self._FIELDS[stat][0]) for stat in self.get_implemented_stats()})
        json_obj["ImplementedStats"] = self.get_implemented_stats()

        return json_obj

    def to_json_str(self):
        return json.dumps(self.to_json_obj(), default=lambda o: o.to_json_obj() if hasattr(o, 'to_json_obj') else None, indent=4, cls=DefaultJsonEncoder)
