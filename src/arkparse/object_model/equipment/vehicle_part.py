from typing import Any, Dict, Optional
from uuid import UUID

from arkparse import AsaSave
from arkparse.enums import ArkEquipmentStat
from arkparse.object_model.ark_game_object import ArkGameObject

from .__equipment_by_class import EquipmentByClass
from .__game_stats import game_base


class VehiclePart(EquipmentByClass):
    """A part of the BattleRig. All but the chassis have durability, a percentage; turrets have damage, also a percentage.

    Two numbers are given as they are saved, since it isn't known what the game shows for them: ``raw_generic_quality``
    (all parts but the chassis and the armor plate) and ``raw_armor`` (only the armor plate)."""

    durability: Optional[float] = None
    damage: Optional[float] = None
    raw_generic_quality: Optional[int] = None
    raw_armor: Optional[int] = None

    _FIELDS = {ArkEquipmentStat.DURABILITY: ("durability", "Durability"),
               ArkEquipmentStat.DAMAGE: ("damage", "Damage")}
    _PERCENT_OF_BASE = (ArkEquipmentStat.DAMAGE,)
    _MAX = {ArkEquipmentStat.DURABILITY: 800.0, ArkEquipmentStat.DAMAGE: 500.0}

    @classmethod
    def _raw_stats(cls, obj: ArkGameObject) -> Dict[str, Optional[int]]:
        fields = {"raw_generic_quality": ArkEquipmentStat.GENERIC_QUALITY, "raw_armor": ArkEquipmentStat.ARMOR}
        return {field: cls._saved(obj, stat) if game_base(obj.blueprint, stat.value) is not None else None for field, stat in fields.items()}

    @classmethod
    def json_stats(cls, obj: ArkGameObject) -> Dict[str, Any]:
        raw, names = cls._raw_stats(obj), {"raw_generic_quality": "RawGenericQuality", "raw_armor": "RawArmor"}
        return {**super().json_stats(obj), **{names[field]: value for field, value in raw.items() if value is not None}}

    def __init_props__(self):
        super().__init_props__()

        for field, value in self._raw_stats(self.object).items():
            setattr(self, field, value)

    def __init__(self, uuid: UUID = None, save: AsaSave = None):
        super().__init__(uuid, save=save)
        self.class_name = "vehicle_part"

    def to_json_obj(self):
        return {**super().to_json_obj(), **{k: v for k, v in self.json_stats(self.object).items() if k.startswith("Raw")}}
