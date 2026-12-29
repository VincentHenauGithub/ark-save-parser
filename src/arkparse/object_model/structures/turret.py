from enum import IntEnum
from typing import Optional, Union

from .structure import Structure
from .structure_with_inventory import StructureWithInventory

# Turrets of which saves show the defaults: these never store them. Of others, such as
# those of mods, a setting that is left out is not known.
_USES_BULLETS = ("TurretBaseBP", "TurretTek", "TeslaCoil")
_KNOWN = _USES_BULLETS + ("TurretPlant",)


class TurretRange(IntEnum):
    LOW = 0
    MEDIUM = 1
    HIGH = 2


class TurretTargets(IntEnum):
    """In the order of the turret's own menu. That a number means the entry at that
    place is assumed."""
    ALL = 0
    SURVIVORS_AND_TAMED = 1
    SURVIVORS = 2
    WILD = 3
    TAMED = 4
    SURVIVORS_AND_MOUNTS = 5


def _as(enum, number: Optional[int]):
    return enum(number) if number in enum._value2member_map_ else number


class Turret(Structure):
    """A turret. One with an inventory is a TurretWithInventory; Plant Species X has none."""

    def _is_a(self, names) -> bool:
        return any(name in self.object.blueprint for name in names)

    @property
    def bullets(self) -> Optional[int]:
        """The bullets (or shards) left in all, 0 when it is empty. None when the save
        doesn't say: Plant Species X, manned turrets and some of mods."""
        return self.object.get_property_value("NumBullets", 0 if self._is_a(_USES_BULLETS) else None)

    @property
    def range(self) -> Union[TurretRange, int, None]:
        """None when the save doesn't say, a plain number when it isn't one of the known ones."""
        return _as(TurretRange, self.object.get_property_value(
            "RangeSetting", TurretRange.HIGH if self._is_a(_KNOWN) else None))

    @property
    def targets(self) -> Union[TurretTargets, int, None]:
        """None when the save doesn't say, a plain number when it isn't one of the known ones."""
        return _as(TurretTargets, self.object.get_property_value(
            "AISetting", TurretTargets.SURVIVORS_AND_TAMED if self._is_a(_KNOWN) else None))

    @property
    def warning_setting(self) -> Optional[int]:
        """The game's number for its warning. None while it is at the default, which isn't known."""
        return self.object.get_property_value("WarningSetting")


class TurretWithInventory(Turret, StructureWithInventory):
    pass
