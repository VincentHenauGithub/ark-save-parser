from typing import Dict, Optional

from arkparse.classes import Resources

from .structure_with_inventory import StructureWithInventory

# How long one lasts, in seconds, with the server's FuelConsumptionIntervalMultiplier at 1.
BURN_SECONDS: Dict[str, float] = {
    Resources.Crafted.gasoline: 3600,
    Resources.Basic.element: 64800,
}


class Generator(StructureWithInventory):
    """A generator, by the name of its class: the save has nothing else that tells one
    from a forge or a torch."""

    @property
    def has_fuel(self) -> bool:
        """There is fuel in it. False while the last piece still burns."""
        return self.object.get_property_value("bHasFuel", False)

    @property
    def burning_seconds(self) -> float:
        """What was left of the piece that burns, when the game last looked (`fuel_checked_at`).
        That piece is no longer in the inventory."""
        return self.object.get_property_value("CurrentFuelTimeCache", 0.0)

    @property
    def fuel_checked_at(self) -> Optional[float]:
        """In game time, like `save.save_context.game_time`. Long ago when nobody was near."""
        return self.object.get_property_value("LastCheckedFuelTime")

    def seconds_left(self, interval_multiplier: float = 1.0, burn_seconds: Dict[str, float] = None) -> Optional[float]:
        """How long it runs from the moment of the save, or would once switched on.

        `interval_multiplier` is the server's FuelConsumptionIntervalMultiplier. None when it
        holds something of which the burn time isn't known: add that to `burn_seconds`.
        """
        lasts = {**BURN_SECONDS, **(burn_seconds or {})}
        seconds = self.burning_seconds
        for item in (self.inventory.items.values() if self.inventory is not None else ()):
            if item.object.blueprint not in lasts:
                return None
            seconds += item.quantity * lasts[item.object.blueprint] * interval_multiplier
        if self.is_activated and self.fuel_checked_at is not None:
            seconds -= max(0.0, self.save.save_context.game_time - self.fuel_checked_at)
        return max(0.0, seconds)
