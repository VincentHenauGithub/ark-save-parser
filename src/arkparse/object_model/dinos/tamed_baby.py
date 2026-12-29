from typing import Collection, Optional
from enum import Enum
from uuid import UUID

from arkparse.saves.asa_save import AsaSave
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.parsing import ArkBinaryParser
from .baby import Baby
from .tamed_dino import TamedDino


class CuddleType(Enum):
    """What a baby wants for its next cuddle."""
    PET = "PET"
    FOOD = "FOOD"
    WALK = "WALK"


class TamedBaby(TamedDino, Baby):
    """A tamed baby in the world. (One in a cryopod is a `TamedDino`: a cryopod keeps nothing about
    cuddles.) Grown-up dinos keep the values of their last cuddle, so only a baby has them here."""

    def __init_props__(self):
        super().__init_props__()

    def __init__(
        self,
        uuid: UUID = None,
        save: AsaSave = None,
        selected_property_names: Optional[Collection[str]] = None,
    ):
        super().__init__(uuid, save=save, selected_property_names=selected_property_names)

    @property
    def next_cuddle_time(self) -> Optional[float]:
        """When the baby wants its next cuddle, in game time (the clock of
        `save.save_context.game_time`). None when it wants no more: it is fully imprinted."""
        return self.object.get_property_value("BabyNextCuddleTime")

    @property
    def cuddle_in(self) -> Optional[float]:
        """The seconds of game time from the save until the next cuddle, 0 when the baby wants it
        now, None when it wants no more."""
        at = self.next_cuddle_time
        return max(0.0, at - self.save.save_context.game_time) if at is not None else None

    @property
    def wants_cuddle(self) -> bool:
        """Whether the baby was waiting for a cuddle at the moment of the save. One that is dead, or that
        nobody has claimed, waits for none, whatever `cuddle_in` says."""
        return self.cuddle_in == 0 and not self.is_dead and not self.is_unclaimed

    @property
    def cuddle_type(self) -> Optional[CuddleType]:
        """What the next cuddle is, None when the baby wants no more."""
        if self.next_cuddle_time is None:
            return None
        value = self.object.get_property_value("BabyCuddleType")
        return CuddleType(value.enum_value) if value is not None else CuddleType.PET    # the game leaves its default out

    @property
    def cuddle_food(self) -> Optional[str]:
        """The blueprint of the food it wants, when the next cuddle is food."""
        if self.cuddle_type is not CuddleType.FOOD:
            return None         # the food of an earlier or a later cuddle can be there all the same
        food = self.object.get_property_value("BabyCuddleFood")
        return food.value.removeprefix("BlueprintGeneratedClass ") if food is not None and food.value else None

    def to_json_obj(self, utc_now: Optional[float] = None):
        json_obj = super().to_json_obj(utc_now)
        cuddle = self.cuddle_type
        json_obj["WantsCuddle"] = self.wants_cuddle
        json_obj["CuddleIn"] = self.cuddle_in
        json_obj["CuddleType"] = cuddle.value if cuddle is not None else None
        json_obj["CuddleFood"] = self.cuddle_food
        return json_obj

    @staticmethod
    def from_object(dino_obj: ArkGameObject, status_obj: ArkGameObject):
        b: TamedBaby = TamedBaby()
        b.object = dino_obj
        b.__init_props__()

        TamedDino.from_object(dino_obj, status_obj, b)
        Baby.from_object(dino_obj, status_obj, b)

        return b
