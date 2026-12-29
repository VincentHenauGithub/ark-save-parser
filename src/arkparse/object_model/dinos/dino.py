import json
import struct
from datetime import datetime
from uuid import UUID
from typing import Collection, Dict, List, Optional, TYPE_CHECKING
import random

from arkparse.object_model.misc.__parsed_object_base import ParsedObjectBase
from arkparse.saves.asa_save import AsaSave
from arkparse.parsing.struct.actor_transform import ActorTransform, MapCoords
from arkparse.parsing.struct.ark_vector import ArkVector
from arkparse.parsing.struct.ark_rotator import ArkRotator
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.classes.dino_names import game_name
from arkparse.enums import ArkDinoTrait
from arkparse.utils.json_utils import DefaultJsonEncoder
from .dino_ai_controller import DinoAiController
from arkparse.logging import ArkSaveLogger

from .stats import DinoStats
from ...parsing import ArkBinaryParser
from ...parsing.struct import ObjectReference
from .dino_id import DinoId

if TYPE_CHECKING:
    from arkparse.object_model.misc.dino_owner import DinoOwner
    from .tamed_dino import TamedDino

# Bookkeeping of the wild spawning and herding systems -- the spawn zone a wild
# dino counts towards, the volume it is kept in, its herd and the wild-baby
# state -- which no tamed dino in the test saves carries. Taming drops them.
WILD_ONLY_PROPERTIES = frozenset({
    "DirectLinkNPCZoneManager", "bIncrementedZoneManagerDirectLink", "SaveDestroyWildDinosUnderVersion",
    "HardLimitWildDinoToVolume", "LimitWildDinoToVolumenTag", "WildLimitTargetVolume",
    "WildFollowerRefs", "WildFollowingParentRef", "bIsAWildFollowerKnownServerside", "bIsParentWildDino",
    "ForcedWildBabyAge", "bBabyInitiallyUnclaimed", "bIgnoreNPCCountVolumes_0x0",
    "WildAggroResponseOffset", "bForceDisablingTaming", "RequiredTamingFoodIndex",
})

class GeneTrait:
    """A gene trait of a dino. `trait` is None for one that isn't in `ArkDinoTrait` (of a mod, or newer
    than arkparse); `name` has it as the save does."""

    def __init__(self, trait: str):
        self.name, _, level = trait.partition("[")
        self.level: int = int(level[:-1]) if level.endswith("]") else 0
        self.trait: Optional[ArkDinoTrait] = ArkDinoTrait._value2member_map_.get(self.name)

    def __str__(self):
        return f"{self.name}[{self.level}]"
    
    def __eq__(self, other):
        if not isinstance(other, GeneTrait):
            return False
        
        return self.name == other.name and self.level == other.level

class Dino(ParsedObjectBase):
    id_: DinoId = None

    is_female: bool = False
    is_cryopodded: bool = False
    is_dead: bool = False

    ai_controller: DinoAiController = None

    gene_traits: List[GeneTrait] = []
    stats: DinoStats = DinoStats()
    _location: ActorTransform = ActorTransform()
    _rotation: ArkRotator = None

    #saddle: Saddle
    def __init_props__(self):
        super().__init_props__()

        self.is_female = self.object.get_property_value("bIsFemale", False)

        # Special case for Lumina:
        if hasattr(self.object, "blueprint"):
            if "/Lumina/" in self.object.blueprint:
                self.is_female = True
        elif hasattr(self.object, "class_name"):
            if "/Lumina/" in self.object.class_name:
                self.is_female = True


        self.id_ = DinoId.from_data(self.object)
        self.gene_traits = [GeneTrait(t) for t in self.object.get_array_property_value("GeneTraits")]
        self.is_dead = self.object.get_property_value("bIsDead", False)
        self._location = ActorTransform(vector=self.object.get_property_value("SavedBaseWorldLocation"))
    
    def __init__(
        self,
        uuid: UUID = None,
        save: AsaSave = None,
        selected_property_names: Optional[Collection[str]] = None,
    ):
        super().__init__(uuid, save=save, selected_property_names=selected_property_names)

        if save is not None and self.object.get_property_value("MyCharacterStatusComponent") is not None:
            stat_uuid = self.object.get_property_value("MyCharacterStatusComponent").value
            self.stats = DinoStats(
                UUID(stat_uuid),
                save=save,
                selected_property_names=selected_property_names,
            )

        if save is not None and self.object.get_property_value("Owner") is not None:
            if self.save.is_in_db(UUID(self.object.get_property_value("Owner").value)):
                ai_uuid = self.object.get_property_value("Owner").value
                self.ai_controller = DinoAiController(UUID(ai_uuid), save=save)

    def __str__(self) -> str:
        return f"Dino(type={self.get_short_name()}, lv={self.stats.current_level}, gender={'Female' if self.is_female else 'Male'}, cryopodded={self.is_cryopodded}, dead={self.is_dead}, id=({self.id_}), location=({self._location}, gene_traits={str([str(t) for t in self.gene_traits])}))"
    
    def __eq__(self, other) -> bool:
        if not isinstance(other, Dino):
            return False
        
        return self.object.uuid == other.object.uuid and self.id_ == other.id_

    @property
    def game_name(self) -> Optional[str]:
        """The game's own name of this dino, such as `Bloodstalker` for the class BogSpider; None when arkparse doesn't know it (mods)."""
        return game_name(getattr(self.object, "blueprint", None) or getattr(self.object, "class_name", None) or "")

    def get_game_name(self) -> str:
        """The game's own name of this dino, or the short class name where `game_name` is None."""
        return self.game_name or self.get_short_name()

    @property
    def location(self) -> ActorTransform:
        if self._rotation is None:
            full_location = self.save.get_actor_transform(self.object.uuid)
            if full_location is not None:
                self._location = full_location
                self._rotation = ArkRotator(pitch=self._location.pitch, roll=self._location.roll, yaw=self._location.yaw)
        return self._location
    
    @property
    def rotation(self) -> ArkRotator:
        if self._rotation is not None:
            return self._rotation
        full_location = self.save.get_actor_transform(self.object.uuid)
        if full_location is not None:
            self._location = full_location
            self._rotation = ArkRotator(pitch=self._location.pitch, roll=self._location.roll, yaw=self._location.yaw)
        return ArkRotator(pitch=self._location.pitch, roll=self._location.roll, yaw=self._location.yaw)

    @property
    def map_coordinates(self) -> MapCoords:
        location = self.location
        if location is not None:
            return location.as_map_coords(self.save.map)
        else:
            return None
        
    @staticmethod
    def from_object(dino_obj: ArkGameObject, status_obj: ArkGameObject, dino: "Dino" = None):
        if dino is not None:
            d = dino
        else:
            d: Dino = Dino()
            d.object = dino_obj
            d.__init_props__()

        d.stats = DinoStats.from_object(status_obj)
        d.stats.object = status_obj

        return d
    
    def __eq__(self, other):
        if not isinstance(other, Dino):
            return False
        
        return self.id_ == other.id_

    def remove_from_save(self):
        self.save.remove_obj_from_db(self.stats.uuid)

        if self.ai_controller is not None:
            self.save.remove_obj_from_db(self.ai_controller.uuid)

        self.save.remove_obj_from_db(self.object.uuid)

    def __get_gene_trait_bytes(self, trait: GeneTrait, save: AsaSave) -> bytes:
        trait = str(trait)
        trait_id = save.save_context.get_name_id(trait)

        gene_trait_id = save.save_context.get_name_id("GeneTraits")

        if gene_trait_id is None:
            save.add_name_to_name_table("GeneTraits")

        if trait_id is None:
            save.add_name_to_name_table(trait)
            trait_id = save.save_context.get_name_id(trait)
        
        return trait_id.to_bytes(4, byteorder="little") + b'\x00\x00\x00\x00'  
    
    def clear_gene_traits(self, save: AsaSave):
        gt = self.object.get_property_value("GeneTraits")
        self.gene_traits = []

        if gt is None:
            return

        self.binary.set_property_position("GeneTraits")
        self.binary.replace_array("GeneTraits", "NameProperty", None)
        self.object = ArkGameObject(self.object.uuid, self.object.blueprint, self.binary)

        self.update_binary()

    def remove_gene_trait(self, trait: ArkDinoTrait, save: AsaSave):
        self.gene_traits = [t for t in self.gene_traits if t.trait != trait]

        gt = self.object.get_property_value("GeneTraits")

        if gt is None:
            return
        
        new_genes = [self.__get_gene_trait_bytes(t, save) for t in self.gene_traits]
        self.binary.set_property_position("GeneTraits")
        self.binary.replace_array("GeneTraits", "NameProperty", new_genes if len(new_genes) > 0 else None)
        self.object = ArkGameObject(self.object.uuid, self.object.blueprint, self.binary)

        self.update_binary()

    def add_gene_trait(self, trait: ArkDinoTrait, level: int, save: AsaSave):
        self.gene_traits.append(GeneTrait(f"{trait.value}[{level}]"))
        gt = self.object.get_property_value("GeneTraits")

        if gt is None:
            self.binary.set_property_position("SavedBaseWorldLocation")
            self.binary.insert_array("GeneTraits", "NameProperty", [self.__get_gene_trait_bytes(self.gene_traits[-1], save)], 1, 0)
        else:
            new_genes = [self.__get_gene_trait_bytes(t, save) for t in self.gene_traits]
            self.binary.set_property_position("GeneTraits")
            self.binary.replace_array("GeneTraits", "NameProperty", new_genes)
        
        self.object = ArkGameObject(self.object.uuid, self.object.blueprint, self.binary)

        self.update_binary()

    def set_mutation_counts(self, male: Optional[int] = None, female: Optional[int] = None):
        """The mutation counters of the father's and the mother's side; None leaves one as it is.
        They are only the tally: the points themselves are `stats.set_mutated_points`."""
        counts = {"RandomMutationsMale": male, "RandomMutationsFemale": female}
        self.set_properties(**{name: int(count) for name, count in counts.items() if count is not None})

    def make_baby(self, age: float = 0.0) -> "Dino":
        """Make this dino a baby of `age`, from 0 (newborn) to just under 1 (grown up). It grows on
        from the moment of the save. Returned as a Baby or TamedBaby, which replaces this object."""
        from .baby import Baby
        from .tamed_baby import TamedBaby
        from .tamed_dino import TamedDino

        if not 0 <= age < 1:
            raise ValueError("The age of a baby goes from 0 (newborn) to just under 1 (grown up)")
        self.set_properties(bIsBaby=True, BabyAge=float(age), LastUpdatedBabyAgeAtTime=(
            "DoubleProperty", struct.pack("<d", self.save.save_context.game_time)))
        return (TamedBaby if isinstance(self, TamedDino) else Baby)(self.object.uuid, save=self.save)

    def get_color_set_indices(self) -> List[int]:
        colorSetIndices: List[int] = []
        for i in range(6):
            colorSetIndices.append(self.object.get_property_value("ColorSetIndices", 0, position=i))
        return colorSetIndices

    def get_color_set_names(self) -> List[str]:
        colorSetNames: List[str] = []
        for i in range(6):
            colorSetNames.append(self.object.get_property_value("ColorSetNames", "None", position=i))
        return colorSetNames

    def get_uploaded_from_server_name(self) -> str:
        server_name = self.object.get_property_value("UploadedFromServerName", None)
        if server_name is not None and server_name.startswith("\n"):
            server_name = server_name[1:]
        return server_name

    def to_json_obj(self):
        # Grab already set properties
        json_obj = { "UUID": self.object.uuid.__str__(),
                     "DinoID1": self.id_.id1,
                     "DinoID2": self.id_.id2,
                     "bIsCryopodded": self.is_cryopodded,
                     "bIsFemale": self.is_female,
                     "ShortName": self.get_short_name(),
                     "GameName": self.get_game_name(),
                     "IsGameNameKnown": self.game_name is not None,
                     "ClassName": "dino",
                     "ItemArchetype": self.object.blueprint if hasattr(self.object, "blueprint") else self.object.class_name if hasattr(self.object, "class_name") else "Unknown" }

        # Grab dino location if it exists
        if self._location is not None:
            json_obj["ActorTransformX"] = self._location.x
            json_obj["ActorTransformY"] = self._location.y
            json_obj["ActorTransformZ"] = self._location.z

        # Grab dino inventory UUID if it exists
        if self.object.has_property("MyInventoryComponent"):
            inv_comp = self.object.get_property_value("MyInventoryComponent")
            if inv_comp is not None and inv_comp.value is not None:
                json_obj["InventoryUUID"] = inv_comp.value

        # Grab owner inventory UUID if it exists
        if self.object.has_property("OwnerInventory"):
            owner_inv: ObjectReference = self.object.get_property_value("OwnerInventory")
            if owner_inv is not None and owner_inv.value is not None:
                json_obj["OwnerInventoryUUID"] = owner_inv.value

        # Grab stats if they exists
        if self.stats is not None:
            json_obj["BaseLevel"] = self.stats.base_level
            json_obj["CurrentLevel"] = self.stats.current_level
            if self.stats.base_stat_points is not None:
                json_obj["BaseStatPoints"] = self.stats.base_stat_points.to_string_all()
            if self.stats.added_stat_points is not None:
                json_obj["AddedStatPoints"] = self.stats.added_stat_points.to_string_all()
            if self.stats.mutated_stat_points is not None:
                json_obj["MutatedStatPoints"] = self.stats.mutated_stat_points.to_string_all()
            if self.stats.stat_values is not None:
                json_obj["StatValues"] = self.stats.stat_values.to_string_all()

        # Grab gene traits if they exists
        if self.gene_traits is not None:
            json_obj["GeneTraits"] = [str(t) for t in self.gene_traits]

        # Grab colors if they exists
        color_set_indices = self.get_color_set_indices()
        if color_set_indices is not None:
            json_obj["ColorSetIndices"] = color_set_indices.__str__()
        color_set_names = self.get_color_set_names()
        if color_set_names is not None:
            json_obj["ColorSetNames"] = color_set_names.__str__()

        # Grab remaining properties if any
        if self.object.properties is not None and len(self.object.properties) > 0:
            for prop in self.object.properties:
                if prop is not None and \
                        prop.name is not None and \
                        len(prop.name) > 0 and \
                        "DinoID1" not in prop.name and \
                        "DinoID2" not in prop.name and \
                        "bIsFemale" not in prop.name and \
                        "SavedBaseWorldLocation" not in prop.name and \
                        "MyInventoryComponent" not in prop.name and \
                        "OwnerInventory" not in prop.name and \
                        "GeneTraits" not in prop.name and \
                        "ColorSetIndices" not in prop.name and \
                        "ColorSetNames" not in prop.name:
                    json_obj[prop.name] = self.object.get_property_value(prop.name)

        return json_obj

    def to_json_str(self):
        return json.dumps(self.to_json_obj(), default=lambda o: o.to_json_obj() if hasattr(o, 'to_json_obj') else None, indent=4, cls=DefaultJsonEncoder)

    def store_binary(self, path, name = None, prefix = "obj_", no_suffix=False):
        loc_name = name if name is not None else str(self.object.uuid)
        self.stats.store_binary(path, name, prefix="status_", no_suffix=no_suffix)
        if self.ai_controller is not None:
            self.ai_controller.store_binary(path, name, prefix="ai_", no_suffix=no_suffix)
        self.location.store_json(path, loc_name)
        return super().store_binary(path, name, prefix=prefix, no_suffix=no_suffix)

    def set_location(self, location: ActorTransform):
        current_location = self.object.find_property("SavedBaseWorldLocation")
        
        if current_location is None:
            raise ValueError("SavedBaseWorldLocation property not found in the object")

        as_vector: ArkVector = ArkVector(x=location.x, y=location.y, z=location.z)
        self.binary.replace_struct_property(current_location, as_vector.to_bytes())
        self.object = ArkGameObject(self.object.uuid, self.object.blueprint, self.binary)

        self.save.modify_actor_transform(self.object.uuid, location.to_bytes())
        self.update_binary()
        self._location = location
        self._rotation = ArkRotator(pitch=location.pitch, roll=location.roll, yaw=location.yaw)

    def heal(self):
        self.stats.heal()

    def feed(self):
        self.stats.feed()

    def wake_up(self):
        self.stats.wake_up()

    def disable_wandering(self):
        """
        Disables the wandering behavior of the dino.
        """
        if self.object.has_property("bEnableTamedWandering"):
            self.binary.replace_boolean(self.object.find_property("bEnableTamedWandering"), False)
            self.update_binary()

    def reidentify(self, new_uuid: UUID = None, update=True):
        self.id_ = DinoId.generate()
        self.id_.replace(self.binary, self.object)

        current_time_stamp = self.save.save_context.game_time

        for prop in [
            "TamingLastFoodConsumptionTime",
            "TamedAtTime",
            "LastTameConsumedFoodTime",
            "LastInAllyRangeSerialized",
            "LastTimeUpdatedCharacterStatusComponent",
            "LastEnterStasisTime",
            "OriginalCreationTime",
            "LastUpdatedBabyAgeAtTime",
            "LastEggSpawnChanceTime",
            
            
        ]:
            p = self.object.find_property(prop)
            if p is not None:
                self.binary.replace_double(p, current_time_stamp)

        super().reidentify(new_uuid, update=update)

    def tame(self, owner: "DinoOwner", name: Optional[str] = None, server_name: Optional[str] = None) -> "TamedDino":
        """Make this wild dino a tame of `owner`, as if it had just been tamed in game.

        The dino keeps its DinoID, level, stats, colors and location, and gets
        what the game writes on a fresh tame: the team it belongs to
        (`owner.target_team`, the tribe id), the tamer (`owner.tamer_string`,
        by default the tribe name), the tribe name, the tame time stamps and
        passive aggression, and on its status component the flags that allow
        level-ups. A tribe-only owner (`DinoOwner.from_profile(tribe, None)`)
        gives a tribe-owned tame, as the game makes them; with a player
        (`owner.id_` / `owner.player`) the dino is owned by that player.
        `server_name` is recorded as the server it was tamed on, `name` set with
        `TamedDino.set_name`. The bookkeeping of the wild spawning and herding
        systems (`WILD_ONLY_PROPERTIES`) is dropped.

        Left to the game: the dino's inventory (like a dino released from a
        cryopod, it has none until the game creates one) and its color names.

        The dino is changed in the save and returned as a TamedDino (a
        TamedBaby for a baby), which replaces this object.
        """
        from arkparse.object_model.cryopods.embedded_writer import save_name_writer
        from .tamed_dino import TamedDino
        from .tamed_baby import TamedBaby

        save = self.save
        if save.save_context.uses_legacy_object_format():
            raise NotImplementedError(f"Taming dinos needs a save of version 14 or newer "
                                      f"(this save is version {save.save_context.save_version})")
        obj = ArkGameObject(self.object.uuid, self.object.blueprint, self.binary)
        if obj.has_property("TamedTimeStamp") or obj.has_property("TamingTeamID"):
            raise ValueError(f"{self} is already tamed")
        if owner.target_team is None:
            raise ValueError("The owner has no team to tame the dino into (DinoOwner.target_team)")
        if self.stats is None or self.stats.object is None or self.stats.binary is None:
            raise ValueError(f"{self} has no status component")

        writer = save_name_writer(save)
        game_time = save.save_context.game_time
        tamer = owner.tamer_string if owner.tamer_string is not None else owner.tribe
        tamer_team = owner.tamer_tribe_id if owner.tamer_tribe_id is not None else owner.target_team

        def string(prop: str, value: Optional[str]) -> bytes:
            # The game leaves out empty strings, its default.
            return writer.property(prop, ("StrProperty",), writer.string(value)) if value else b""

        def integer(prop: str, value: Optional[int]) -> bytes:
            return writer.property(prop, ("IntProperty",), struct.pack("<i", value)) if value is not None else b""

        def double(prop: str, value: float) -> bytes:
            return writer.property(prop, ("DoubleProperty",), struct.pack("<d", value))

        # Each group goes before the first of its anchors the dino has, which is
        # where tamed dinos carry them.
        groups = [
            (("LastTameConsumedFoodTime", "LastEggSpawnChanceTime", "LastInAllyRangeSerialized",
              "UntamedPoopTimeCache", "RequiredTameAffinity", "DinoID1"),
             [string("TamerString", tamer),
              string("TamedTimeStamp", datetime.now().strftime("%Y.%m.%d-%H.%M.%S")),
              string("OwningPlayerName", owner.player),
              string("TamedOnServerName", server_name),
              double("TamingLastFoodConsumptionTime", game_time),
              double("TamedAtTime", game_time)]),
            (("UntamedPoopTimeCache", "RequiredTameAffinity", "DinoID1"),
             [b"" if obj.has_property("LastUpdatedBabyAgeAtTime") else double("LastUpdatedBabyAgeAtTime", game_time)]),
            (("DinoID1",),
             [integer("TamingTeamID", tamer_team),
              integer("TamedAggressionLevel", 0),  # passive
              integer("OwningPlayerID", owner.id_)]),
            (("MyCharacterStatusComponent", "TargetingTeam"),
             [string("TribeName", owner.tribe)]),
        ]
        edits = [(p.name_position, len(p.bytes), b"") for p in obj.properties if p.name in WILD_ONLY_PROPERTIES]
        team = integer("TargetingTeam", owner.target_team)
        current_team = obj.find_property("TargetingTeam")
        if current_team is not None:
            edits.append((current_team.name_position, len(current_team.bytes), team))
        else:
            groups.append(((), [team]))
        edits += _insertions(obj, groups)
        _apply_edits(self.binary, edits)
        self.update_binary()

        status = self.stats
        status_obj = ArkGameObject(status.object.uuid, status.object.blueprint, status.binary)
        flags = b"".join(writer.property(flag, ("BoolProperty",), b"", flags=0x10)
                         for flag in ("bReplicateGlobalStatusValues", "bAllowLevelUps")
                         if not status_obj.has_property(flag))
        _apply_edits(status.binary, _insertions(status_obj, [
            (("bServerFirstInitialized", "BaseCharacterLevel", "CurrentStatusValues"), [flags])]))
        status.update_binary()

        if obj.get_property_value("bIsBaby", False):
            tamed = TamedBaby(self.object.uuid, save=save)
        else:
            tamed = TamedDino(self.object.uuid, save=save)
        if name:
            tamed.set_name(name)
        return tamed


def _insertions(obj: ArkGameObject, groups) -> List[tuple]:
    """Edits inserting each group of (anchors, property bytes) before the first
    of its anchors `obj` has, or after its last property when it has none."""
    inserts: Dict[int, bytes] = {}
    for anchors, properties in groups:
        anchor = next((p for p in (obj.find_property(a) for a in anchors) if p is not None), None)
        if anchor is not None:
            position = anchor.name_position
        else:
            last = obj.properties[-1]
            position = last.name_position + len(last.bytes)
        inserts[position] = inserts.get(position, b"") + b"".join(properties)
    return [(position, 0, data) for position, data in inserts.items() if data]


def _apply_edits(binary: ArkBinaryParser, edits: List[tuple]):
    """Replace (position, length) by data for each edit. They are applied back to
    front so the positions stay valid; where an insertion and a replacement
    share a position, the insertion goes before the replacement."""
    buffer = bytearray(binary.byte_buffer)
    for position, length, data in sorted(edits, key=lambda e: (e[0], e[1]), reverse=True):
        buffer[position:position + length] = data
    binary.byte_buffer = bytes(buffer)

