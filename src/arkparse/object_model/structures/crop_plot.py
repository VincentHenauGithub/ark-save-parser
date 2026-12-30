from typing import Optional

from arkparse.parsing.struct.object_reference import class_path
from .structure_with_inventory import StructureWithInventory


class CropPlot(StructureWithInventory):

    @property
    def crop(self) -> Optional[str]:
        """The class of the seed that was planted, None when nothing is."""
        return class_path(self.object.get_property_value("PlantedCrop"))

    @property
    def phase(self) -> Optional[str]:
        """Seedling, Midling, Growthling or Fruiting, None when nothing is planted. The first
        is left out of the save, its name is the game's."""
        if self.crop is None:
            return None
        phase = self.object.get_property_value("CurrentCropPhase")
        return phase.enum_value if phase is not None else "Seedling"

    @property
    def is_fertilized(self) -> bool:
        return self.object.get_property_value("bIsFertilized", False)

    @property
    def is_watered(self) -> bool:
        """The game's own flag. A plot can hold water without it."""
        return self.object.get_property_value("bIsWatered", False)

    @property
    def water(self) -> Optional[float]:
        """The water in it. None when the save doesn't say (every plot seen so far does)."""
        return self.object.get_property_value("WaterAmount")

    @property
    def has_fruit(self) -> bool:
        return self.object.get_property_value("bHasFruitItems", False)

    @property
    def greenhouse_pieces(self) -> int:
        """The greenhouse structures around it that count."""
        return self.object.get_property_value("NumGreenHouseStructures", 0)

    @property
    def phase_fertilizer(self) -> Optional[float]:
        """The game's CropPhaseFertilizerCache. What it counts isn't known."""
        return self.object.get_property_value("CropPhaseFertilizerCache")
