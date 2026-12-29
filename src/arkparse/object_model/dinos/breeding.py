from dataclasses import dataclass
from typing import List, Optional

from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.parsing.struct.ark_dino_ancestor_entry import ArkDinoAncestor, ArkDinoAncestorEntry

from .stats import StatPoints


@dataclass
class Pregnancy:
    """How far a pregnant dino is and what she carries, as the save has it.

    `percentage` is how far she was at `updated_at`, a moment in game time (the clock of
    `save.save_context.game_time`). That can be long before the save (days, in the
    saves seen), so she may be further than this once the game loads her. How long it still takes isn't in the save:
    it depends on the species and the server's rates.
    """
    percentage: float
    updated_at: Optional[float]
    base_stat_points: StatPoints
    mutated_stat_points: StatPoints
    mutations_maternal: int
    mutations_paternal: int
    color_set_indices: List[int]
    # The number the game keeps when the baby's sex was decided beforehand, else None. On an egg
    # 1 is a female and 2 a male (see `FertilizedEgg`); no save shows a birth that proves it here.
    gender_override: Optional[int]
    # The baby's lines, oldest first, as `DinoAncestors` and `DinoAncestorsMale` will be on it.
    ancestors: List[ArkDinoAncestorEntry]
    ancestors_male: List[ArkDinoAncestorEntry]

    @staticmethod
    def of(dino: ArkGameObject) -> Optional["Pregnancy"]:
        """The pregnancy of a dino, None if she isn't pregnant. Only the progress tells: what
        the last baby was stays on its mother after the birth."""
        progress = dino.get_property_value("BabyGestationProgress", 0.0)
        if not progress > 0:
            return None
        mutated = StatPoints(dino, "GestationEggNumberOfMutationsApplied")
        base = StatPoints(dino, "GestationEggNumberOfLevelUpPointsApplied")
        base.type = "NumberOfLevelUpPointsApplied"          # so that its level counts the first one too
        mutated.type = "NumberOfMutationsAppliedTamed"
        return Pregnancy(
            percentage=progress * 100,
            updated_at=dino.get_property_value("LastUpdatedGestationAtTime"),
            base_stat_points=base,
            mutated_stat_points=mutated,
            mutations_maternal=dino.get_property_value("GestationEggRandomMutationsFemale", 0),
            mutations_paternal=dino.get_property_value("GestationEggRandomMutationsMale", 0),
            color_set_indices=[dino.get_property_value("GestationEggColorSetIndices", 0, position=i) for i in range(6)],
            gender_override=dino.get_property_value("GestationGenderOverride"),
            ancestors=dino.get_property_value("NextBabyDinoAncestors", []),
            ancestors_male=dino.get_property_value("NextBabyDinoAncestorsMale", []),
        )

    @property
    def level(self) -> int:
        """The level the baby is born with."""
        return self.base_stat_points.get_level() + self.mutated_stat_points.get_level()

    @property
    def father(self) -> Optional[ArkDinoAncestor]:
        """The father, by the name he had at the mating and his dino id."""
        return self.ancestors[-1].male if self.ancestors else None

    def __str__(self) -> str:
        return f"Pregnancy({self.percentage:.1f}%, lv={self.level}, father={self.father.name if self.father else None})"

    def to_json_obj(self):
        def points(stats: StatPoints):
            return {name: value for name, value in vars(stats).items() if name != "type" and value}

        return {
            "Percentage": self.percentage,
            "UpdatedAtGameTime": self.updated_at,
            "Level": self.level,
            "BaseStatPoints": points(self.base_stat_points),
            "MutatedStatPoints": points(self.mutated_stat_points),
            "MutationsMaternal": self.mutations_maternal,
            "MutationsPaternal": self.mutations_paternal,
            "ColorSetIndices": self.color_set_indices,
            "GenderOverride": self.gender_override,
            "Father": self.father.to_json_obj() if self.father else None,
        }
