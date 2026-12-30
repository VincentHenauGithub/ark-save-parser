from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Optional
from uuid import UUID
import json
from pathlib import Path
import random
import re

from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.object_model.misc.__parsed_object_base import ParsedObjectBase
from arkparse.object_model.misc.object_owner import ObjectOwner
from arkparse.parsing import ArkBinaryParser
from arkparse.parsing.struct.object_reference import ObjectReference, class_path
from arkparse.parsing.struct import ActorTransform, MapCoords
from arkparse import AsaSave
from arkparse.utils.json_utils import DefaultJsonEncoder

_DOOR = re.compile(r"(door|gate)(?!way|frame)", re.IGNORECASE)     # not doorways and frames, they have no lock


@dataclass
class Structure(ParsedObjectBase):
    owner: ObjectOwner
    id_: int #StructureID
    max_health: float#MaxHealth
    current_health: float#Health

    location: ActorTransform

    linked_structure_uuids: List[str]#LinkedStructures
    linked_structures = List["Structure"]

    # timestamps
    original_creation_time: float #OriginalCreationTime
    last_enter_stasis_time: float #LastEnterStasisTime
    has_reset_decay_time: bool #bHasResetDecayTime
    saved_when_stasised: bool #bSavedWhenStasised

    # other
    was_placement_snapped: bool #bWasPlacementSnapped
    last_in_ally_range_time_serialized: float #LastInAllyRangeTimeSerialized

    #?
    #StructuresPlacedOnFloor
    #PrimarySnappedStructureChild
    #BedID
    #NextAllowedUseTime
    #PlacedOnFloorStructure
    #LinkedPlayerID
    #LinkedPlayerName
    #bInitializedRotation
    #DoorOpenState
    #CurrentOpenMode
    #CurrentItemCount
    #MyInventoryComponent
    #NetDestructionTime

    def __init__(self, uuid: UUID, save: AsaSave):
        super().__init__(uuid, save=save)

        properties = self.object
        self.owner = ObjectOwner(properties)

        self.id_ = properties.get_property_value("StructureID")
        self.max_health = properties.get_property_value("MaxHealth")
        self.current_health = properties.get_property_value("Health", self.max_health)

        self.location = None

        linked: List[ObjectReference] = properties.get_array_property_value("LinkedStructures", [])
        # Null references, and references a hibernated piece keeps to pieces the save
        # no longer holds (by name, see arkparse.saves.hibernation), have no UUID.
        self.linked_structure_uuids = [UUID(link.value) for link in linked
                                       if link is not None and link.type == ObjectReference.TYPE_UUID and link.value]
        self.linked_structures = []

        self.original_creation_time = properties.get_property_value("OriginalCreationTime")
        self.last_enter_stasis_time = properties.get_property_value("LastEnterStasisTime")
        self.has_reset_decay_time = properties.get_property_value("bHasResetDecayTime", False)
        self.saved_when_stasised = properties.get_property_value("bSavedWhenStasised", False)

        self.was_placement_snapped = properties.get_property_value("bWasPlacementSnapped", False)
        self.last_in_ally_range_time_serialized = properties.get_property_value("LastInAllyRangeTimeSerialized")

    # What a structure is doing. These are read from the object when asked for, so they
    # cost a full parse nothing and follow an edit. The save leaves a property out while
    # it is at the default of its class: where that default is known it is returned,
    # where it isn't, None.

    @property
    def is_locked(self) -> Optional[bool]:
        """Doors and gates start locked, containers unlocked. None: nothing in the save
        says so, as for walls and other pieces without a lock."""
        locked = self.object.get_property_value("bIsLocked")
        if locked is not None:
            return locked
        if _DOOR.search(self.object.blueprint.rsplit(".", 1)[-1]):
            return True
        return False if self.object.has_property("MyInventoryComponent") else None

    @property
    def is_pin_locked(self) -> bool:
        return self.object.get_property_value("bIsPinLocked", False)

    @property
    def is_powered(self) -> bool:
        """It gets power. Also False for what doesn't use any, generators included."""
        return self.object.get_property_value("bIsPowered", False)

    @property
    def is_activated(self) -> bool:
        """It is switched on. Also False for what has no switch."""
        return self.object.get_property_value("bContainerActivated", False)

    @property
    def skin(self) -> Optional[str]:
        """The class of the skin on it, None without one."""
        return class_path(self.object.get_property_value("StructureSkinClass"))

    @property
    def colors(self) -> Dict[int, int]:
        """The color id per painted region (0 to 5)."""
        return {p.position: p.value for p in self.object.properties if p.name == "StructureColors"}

    @property
    def placed_at(self) -> Optional[datetime]:
        """When it was placed, by the clock of the server: the save doesn't hold the time zone."""
        stamp = self.object.get_property_value("OriginalPlacedTimeStamp")
        return datetime.strptime(stamp, "%Y.%m.%d-%H.%M.%S") if stamp else None

    @property
    def saddle_dino_uuid(self) -> Optional[UUID]:
        """The dino whose platform saddle it stands on, None for a structure on the ground."""
        dino = self.object.get_property_value("SaddleDino")
        if dino is None or dino.type != ObjectReference.TYPE_UUID or not dino.value:
            return None
        return UUID(dino.value)

    def set_actor_transform(self, actor_transform: ActorTransform):
        self.location = actor_transform

    def set_max_health(self, health: float, heal: bool = True):
        """Set the structure's MaxHealth (added when the structure doesn't store one yet) and,
        with `heal`, its current Health to match."""
        from arkparse.parsing.object_properties import set_properties
        props = {"MaxHealth": float(health)}
        if heal:
            props["Health"] = float(health)
        set_properties(self.save, self.object.uuid, **props)
        self._binary = None
        self.object = self.save.get_game_object_by_id(self.object.uuid)
        self.max_health = float(health)
        if heal:
            self.current_health = float(health)

    def heal(self):
        if self.current_health == self.max_health:
            return
        if self.object.find_property("Health") is None:
            return
        self.current_health = self.max_health
        self.binary.replace_float(self.object.find_property("Health"), float(self.max_health))
        self.update_binary()

    def set_pincode(self, pin_code: int):
        if not self.object.has_property("CurrentPinCode"):
            raise ValueError("This structure does not have a pincode property.")
        self.binary.replace_u32(self.object.find_property("CurrentPinCode"), pin_code)
        self.update_binary()

    def reidentify(self, new_uuid: UUID = None, update=True):
        new_id = random.randint(0, 2**31 - 1)
        self.id_ = new_id
        self.binary.replace_u32(self.object.find_property("StructureID"), new_id)
        # Beds, sleeping bags and tek teleporters are listed as spawn / teleport points by
        # BedID: copies sharing one show up as a single point (or none) in game.
        bed = self.object.find_property("BedID")
        if bed is not None:
            self.binary.replace_u32(bed, random.randint(0, 2**31 - 1))
        super().reidentify(new_uuid, update=update)

    def _refuse_if_hibernated(self, action: str):
        if self.is_hibernated:
            raise ValueError(f"{self.object.blueprint} ({self.object.uuid}) is in the hibernation store: "
                             f"it can be read, not {action}")

    def remove_from_save(self, save: AsaSave):
        self._refuse_if_hibernated("removed")
        save.remove_obj_from_db(self.object.uuid)

    def is_owned_by(self, owner: ObjectOwner):
        if self.owner.id_ is not None and self.owner.id_ == owner.id_:
            return True
        elif self.owner.player_name is not None and self.owner.player_name == owner.player_name:
            return True
        elif self.owner.tribe_name is not None and self.owner.tribe_name == owner.tribe_name:
            return True
        elif self.owner.tribe_id is not None and self.owner.tribe_id == owner.tribe_id:
            return True
        elif self.owner.original_placer_id is not None and self.owner.original_placer_id == owner.original_placer_id:
            return True
        return False
    
    # def set_owner(self, owner: ObjectOwner, save: AsaSave):
    #     self.owner = owner
    #     save.update_game_object(self.object)

    def store_binary(self, path: Path, loc_only=False, prefix: str = "str_"):
        if not loc_only:
            super().store_binary(path, prefix=prefix)
        self.location.store_json(path, self.object.uuid)

    def __str__(self):
        return f"Structure ({self.get_short_name()}): owned by {self.owner.player_name} {self.current_health}/{self.max_health} {self.location}"
    
    def to_string_complete(self):
        parts = [
            f"Last in ally range time: {self.last_in_ally_range_time_serialized}",
            f"Owner: {self.owner}",
            f"Location: {self.location}",
            f"Max health: {self.max_health}",
            f"Current health: {self.current_health}",
            f"Linked structures: {self.linked_structures}",
            f"Linked structure uuids: {self.linked_structure_uuids}",
            f"Original creation time: {self.original_creation_time}",
            f"Last enter stasis time: {self.last_enter_stasis_time}",
            f"Has reset decay time: {self.has_reset_decay_time}",
            f"Saved when stasised: {self.saved_when_stasised}",
            f"Was placement snapped: {self.was_placement_snapped}",
            f"Last in ally range time serialized: {self.last_in_ally_range_time_serialized}",
        ]
        return "\n".join(parts)

    def get_linked_structures_str(self):
        result = []
        if self.linked_structure_uuids is not None and len(self.linked_structure_uuids) > 0:
            for linked_structure in self.linked_structure_uuids:
                result.append(linked_structure.__str__())
        return result
    
    @property
    def map_coordinates(self) -> MapCoords:
        if self.location is not None:
            return self.location.as_map_coords(self.save.map)
        return None

    def to_json_obj(self):
        # Grab already set properties
        json_obj = { "UUID": self.object.uuid.__str__(),
                     "ItemArchetype": self.object.blueprint,
                     "StructureID": self.id_,
                     "MaxHealth": self.max_health,
                     "Health": self.current_health,
                     "bSavedWhenStasised": self.saved_when_stasised,
                     "bWasPlacementSnapped": self.was_placement_snapped,
                     "bHasResetDecayTime": self.has_reset_decay_time,
                     "LastInAllyRangeTimeSerialized": self.last_in_ally_range_time_serialized,
                     "LastEnterStasisTime": self.last_enter_stasis_time,
                     "OriginalCreationTime": self.original_creation_time }

        if self.is_hibernated:
            json_obj["bIsHibernated"] = True

        # Grab linked structure IDs if there are some
        linked_structures = self.get_linked_structures_str()
        if linked_structures is not None and len(linked_structures) > 0:
            json_obj["LinkedStructureUUIDs"] = linked_structures

        # Grab inventory UUID if it exists
        if self.object.has_property("MyInventoryComponent"):
            inv_comp: ObjectReference = self.object.get_property_value("MyInventoryComponent")
            if inv_comp is not None and inv_comp.value is not None:
                json_obj["InventoryUUID"] = inv_comp.value

        # Grab owner inventory UUID if it exists
        if self.object.has_property("OwnerInventory"):
            owner_inv: ObjectReference = self.object.get_property_value("OwnerInventory")
            if owner_inv is not None and owner_inv.value is not None:
                json_obj["OwnerInventoryUUID"] = owner_inv.value

        # Grab location if it exists
        if self.location is not None:
            json_obj["ActorTransformX"] = self.location.x
            json_obj["ActorTransformY"] = self.location.y
            json_obj["ActorTransformZ"] = self.location.z

        # Grab owner if it exists
        if self.owner is not None:
            json_obj["OwningPlayerID"] = self.owner.id_
            json_obj["OwningPlayerName"] = self.owner.player_name
            json_obj["TargetingTeam"] = self.owner.tribe_id
            json_obj["OwnerName"] = self.owner.tribe_name
            json_obj["OriginalPlacerPlayerID"] = self.owner.original_placer_id

        # Grab remaining properties if any
        if self.object.properties is not None and len(self.object.properties) > 0:
            for prop in self.object.properties:
                if prop is not None:
                    if prop.name is not None and \
                            len(prop.name) > 0 and \
                            "LinkedStructures" not in prop.name and \
                            "StructureID" not in prop.name and \
                            "MaxHealth" not in prop.name and \
                            "Health" not in prop.name and \
                            "bSavedWhenStasised" not in prop.name and \
                            "bWasPlacementSnapped" not in prop.name and \
                            "bHasResetDecayTime" not in prop.name and \
                            "LastInAllyRangeTimeSerialized" not in prop.name and \
                            "LastEnterStasisTime" not in prop.name and \
                            "OriginalCreationTime" not in prop.name and \
                            "MyInventoryComponent" not in prop.name and \
                            "OwnerInventory" not in prop.name:
                        json_obj[prop.name] = self.object.get_property_value(prop.name)

        return json_obj

    def to_json_str(self):
        return json.dumps(self.to_json_obj(), default=lambda o: o.to_json_obj() if hasattr(o, 'to_json_obj') else None, indent=4, cls=DefaultJsonEncoder)
