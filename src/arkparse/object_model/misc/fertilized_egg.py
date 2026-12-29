import math
from typing import List, Optional
from uuid import UUID

from arkparse.classes.egg_species import dino_of_egg
from arkparse.enums import ArkStat
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.object_model.dinos.dino import GeneTrait
from arkparse.object_model.dinos.stats import StatPoints
from arkparse.object_model.misc.inventory_item import InventoryItem
from arkparse.parsing.struct import ActorTransform
from arkparse.parsing.struct.ark_dino_ancestor_entry import ArkDinoAncestor, ArkDinoAncestorEntry
from arkparse.saves.asa_save import AsaSave


class FertilizedEgg(InventoryItem):
    """A fertilized egg, or an embryo or seed that holds an unborn dino in the same way: what will
    hatch from it and where it is. The names are those of `Pregnancy` where they mean the same."""

    PROPERTIES = ["EggNumberOfLevelUpPointsApplied", "EggColorSetIndices"]

    base_stat_points: StatPoints
    mutated_stat_points: StatPoints
    mutations_maternal: int
    mutations_paternal: int
    color_set_indices: List[int]
    gender_override: Optional[int]
    """1 is a female and 2 a male; None (Maeguana eggs, some of wild nests) says nothing."""
    ancestors: List[ArkDinoAncestorEntry]
    """The lines of both parents, oldest first, as `DinoAncestors` will be on the dino; empty for an egg of a wild nest."""
    ancestors_male: List[ArkDinoAncestorEntry]
    gene_traits: List[GeneTrait]
    description: Optional[str]
    """The text the game shows, "Parents:" with the names and levels of the mother and then the father."""
    durability: Optional[float]
    """From 0 to 1, None when the save doesn't have it."""
    next_spoiling_time: Optional[float]
    """In game time (the clock of `save.save_context.game_time`), as the save has it."""
    nest_location: Optional[ActorTransform]
    """Where the egg of a wild nest lay when somebody took it, None for other eggs."""
    dropped_item: Optional[ArkGameObject]
    """The object that holds the egg on the ground. Only known for eggs from `EggApi`."""

    def __init__(self, uuid: UUID = None, save: AsaSave = None):
        self.dropped_item = None
        super().__init__(uuid, save=save)

    def __init_props__(self):
        super().__init_props__()
        obj = self.object
        if obj is None:
            return
        self.base_stat_points = StatPoints(obj, "EggNumberOfLevelUpPointsApplied")
        self.mutated_stat_points = StatPoints(obj, "EggNumberMutationsApplied")
        self.base_stat_points.type = "NumberOfLevelUpPointsApplied"          # so that its level counts the first one too
        self.mutated_stat_points.type = "NumberOfMutationsAppliedTamed"
        self.mutations_maternal = obj.get_property_value("EggRandomMutationsFemale", 0)
        self.mutations_paternal = obj.get_property_value("EggRandomMutationsMale", 0)
        self.color_set_indices = [obj.get_property_value("EggColorSetIndices", 0, position=i) for i in range(6)]
        self.gender_override = obj.get_property_value("EggGenderOverride")
        self.ancestors = obj.get_property_value("EggDinoAncestors") or []
        self.ancestors_male = obj.get_property_value("EggDinoAncestorsMale") or []
        self.gene_traits = [GeneTrait(t) for t in obj.get_property_value("EggDinoGeneTraits") or []]
        self.description = obj.get_property_value("CustomItemDescription")
        self.durability = obj.get_property_value("SavedDurability")
        spoils = obj.get_property_value("NextSpoilingTime")
        self.next_spoiling_time = None if spoils is None or not math.isfinite(spoils) else spoils
        nest = obj.get_property_value("OriginalItemDropLocation")
        self.nest_location = None if nest is None else ActorTransform(vector=nest)

    @staticmethod
    def is_one(obj: ArkGameObject) -> bool:
        """Whether an object is an item with an unborn dino. Crop plots, the cryo hospital and a
        companion's data have such properties too, but are no items."""
        return obj.has_property("ItemID") and any(obj.has_property(name) for name in FertilizedEgg.PROPERTIES)

    @staticmethod
    def from_object(obj: ArkGameObject, save: AsaSave = None, dropped_item: ArkGameObject = None) -> "FertilizedEgg":
        egg = FertilizedEgg()
        egg.object = obj
        egg.save = save
        egg.dropped_item = dropped_item
        egg.__init_props__()
        return egg

    # ---- what hatches from it ----

    @property
    def dino_class(self) -> Optional[str]:
        """The blueprint of the dino that comes out, None for an egg class that isn't known (of a mod).
        An embryo of the general kind, or an egg of the Propagator mod, names the class itself."""
        for data in self.object.get_property_value("CustomItemDatas") or []:
            for reference in data.classes:
                path = str(reference.value or "").split(" ")[-1]
                if "/" in path:
                    return path
        return dino_of_egg(self.object.blueprint)

    @property
    def species(self) -> Optional[str]:
        """The short name of `dino_class`, as `get_short_name()` gives it for a dino."""
        dino = self.dino_class
        return None if dino is None else ArkGameObject(uuid=self.object.uuid, blueprint=dino).get_short_name()

    @property
    def is_embryo(self) -> bool:
        """An embryo, or the seed of a Spirit Bear."""
        return any(kind in self.object.blueprint for kind in ("_Embryo_", "_Seed_"))

    @property
    def is_female(self) -> Optional[bool]:
        """The sex of the dino, None when the egg doesn't say."""
        return {1: True, 2: False}.get(self.gender_override)

    @property
    def level(self) -> int:
        """The level the dino hatches with."""
        return self.base_stat_points.get_level() + self.mutated_stat_points.get_level()

    def get_stat(self, stat: ArkStat, base: bool = True, mutated: bool = True) -> int:
        """The points in a stat: those of the parents, those of mutations, or both together."""
        return (self.base_stat_points.get_stat(stat) if base else 0) + \
               (self.mutated_stat_points.get_stat(stat) if mutated else 0)

    @property
    def is_bred(self) -> bool:
        """Whether its parents are known; those of a wild nest's egg aren't."""
        return bool(self.ancestors)

    @property
    def mother(self) -> Optional[ArkDinoAncestor]:
        """The mother, by the name she had at the mating and her dino id."""
        return self.ancestors[-1].female if self.ancestors else None

    @property
    def father(self) -> Optional[ArkDinoAncestor]:
        """The father, by the name he had at the mating and his dino id."""
        return self.ancestors[-1].male if self.ancestors else None

    # ---- where it is ----

    @property
    def container(self) -> Optional[ArkGameObject]:
        """The structure, dino or player that has the egg, None if it lies on the ground."""
        if self.owner_inv_uuid is None or self.save is None:
            return None
        return self.save.get_container_of_inventory(self.owner_inv_uuid)

    @property
    def is_on_ground(self) -> bool:
        return self.dropped_item is not None

    @property
    def location(self) -> Optional[ActorTransform]:
        """Where its container stands or it lies itself, None when the save doesn't tell."""
        holder = self.dropped_item or self.container
        if holder is None or holder.uuid not in self.save.save_context.actor_transforms:
            return None
        return self.save.save_context.actor_transforms[holder.uuid]

    @property
    def tribe_id(self) -> Optional[int]:
        """The team its container or the egg on the ground belongs to. Small numbers are the game's own: wild nests."""
        holder = self.dropped_item or self.container
        return None if holder is None else holder.get_property_value("TargetingTeam")

    @property
    def owner_name(self) -> Optional[str]:
        """The owner's name as the container has it, None on the ground."""
        holder = self.container
        if holder is None:
            return None
        names = (holder.get_property_value(name) for name in ("OwnerName", "TribeName", "PlayerName"))
        return next((name for name in names if name), None)

    def spoils_in(self) -> Optional[float]:
        """Seconds of game time from the save until `next_spoiling_time`, None when that isn't known."""
        if self.next_spoiling_time is None or self.save is None:
            return None
        return max(0.0, self.next_spoiling_time - self.save.save_context.game_time)

    def __str__(self) -> str:
        sex = {True: "female", False: "male", None: "sex unknown"}[self.is_female]
        return f"FertilizedEgg({self.species or self.get_short_name()}, lv={self.level}, {sex})"

    def to_json_obj(self, include_owner_inv_uuid=True):
        def points(stats: StatPoints):
            return {name: value for name, value in vars(stats).items() if name != "type" and value}

        container, location = self.container, self.location
        json_obj = {
            "UUID": str(self.object.uuid),
            "ItemArchetype": self.object.blueprint,
            "ItemID": self.id_.to_json_obj() if self.id_ is not None else None,
            "ItemQuantity": self.quantity,
            "DinoClass": self.dino_class,
            "Species": self.species,
            "IsEmbryo": self.is_embryo,
            "IsFemale": self.is_female,
            "Level": self.level,
            "BaseStatPoints": points(self.base_stat_points),
            "MutatedStatPoints": points(self.mutated_stat_points),
            "MutationsMaternal": self.mutations_maternal,
            "MutationsPaternal": self.mutations_paternal,
            "ColorSetIndices": self.color_set_indices,
            "GeneTraits": [str(trait) for trait in self.gene_traits],
            "Mother": self.mother.to_json_obj() if self.mother else None,
            "Father": self.father.to_json_obj() if self.father else None,
            "Description": self.description,
            "Durability": self.durability,
            "NextSpoilingAtGameTime": self.next_spoiling_time,
            "OnGround": self.is_on_ground,
            "ContainerUUID": str(container.uuid) if container is not None else None,
            "ContainerClass": container.blueprint if container is not None else None,
            "TribeID": self.tribe_id,
            "OwnerName": self.owner_name,
            "Location": {"x": location.x, "y": location.y, "z": location.z} if location is not None else None,
        }
        if include_owner_inv_uuid and self.owner_inv_uuid is not None:
            json_obj["OwnerInventoryUUID"] = str(self.owner_inv_uuid)
        return json_obj
