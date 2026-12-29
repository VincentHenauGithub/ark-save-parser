from typing import Optional

from .structure import Structure
from .structure_with_inventory import StructureWithInventory


class Sign(Structure):

    @property
    def text(self) -> Optional[str]:
        """None when nothing was written on it."""
        return self.object.get_property_value("SignText")


class SignWithInventory(Sign, StructureWithInventory):
    pass


class Bed(Structure):
    """A bed or sleeping bag. One with an inventory, such as the Tek bed, is a BedWithInventory."""

    @property
    def name(self) -> Optional[str]:
        """The name it was given, None without one."""
        return self.object.get_property_value("BedName")

    @property
    def bed_id(self) -> Optional[int]:
        return self.object.get_property_value("BedID")

    @property
    def player_id(self) -> Optional[int]:
        """The player a sleeping bag belongs to. Beds don't have one."""
        return self.object.get_property_value("LinkedPlayerID")

    @property
    def player_name(self) -> Optional[str]:
        return self.object.get_property_value("LinkedPlayerName")

    @property
    def next_use_at(self) -> Optional[float]:
        """In game time, like `save.save_context.game_time`. None when it was never used."""
        return self.object.get_property_value("NextAllowedUseTime")


class BedWithInventory(Bed, StructureWithInventory):
    pass


class DeathBag(StructureWithInventory):
    """What a player or a dino left behind when it died."""

    @property
    def player_id(self) -> Optional[int]:
        """The id of the player who died, as in ArkPlayer.id_. None for the bag of anything else."""
        return self.object.get_property_value("DeathCacheCharacterID")

    @property
    def created_at(self) -> Optional[float]:
        """In game time, like `save.save_context.game_time`. Only known for the bag of a player."""
        return self.object.get_property_value("DeathCacheCreationTime")
