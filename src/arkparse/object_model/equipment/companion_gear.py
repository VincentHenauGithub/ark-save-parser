from typing import Optional
from uuid import UUID

from arkparse import AsaSave
from arkparse.enums import ArkEquipmentStat

from .__equipment_by_class import EquipmentByClass


class CompanionGear(EquipmentByClass):
    """What an Armadoggo wears next to its saddle, such as the medpack. All of it has durability, only the extra armor has armor."""

    durability: Optional[float] = None
    armor: Optional[float] = None

    _FIELDS = {ArkEquipmentStat.DURABILITY: ("durability", "Durability"),
               ArkEquipmentStat.ARMOR: ("armor", "Armor")}

    def __init__(self, uuid: UUID = None, save: AsaSave = None):
        super().__init__(uuid, save=save)
        self.class_name = "companion_gear"
