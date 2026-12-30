import copy
#TamedTimeStamp
import json
import time
from uuid import UUID
from typing import Collection, TYPE_CHECKING, Optional, List
from pathlib import Path

from arkparse.object_model.dinos.dino_id import DinoId
from arkparse.saves.asa_save import AsaSave
from arkparse.parsing import ArkBinaryParser
from arkparse.object_model.misc.dino_owner import DinoOwner
from arkparse.object_model.misc.inventory import Inventory
from arkparse.object_model.dinos.breeding import Pregnancy
from arkparse.object_model.dinos.dino import Dino
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.parsing.struct.object_reference import ObjectReference
from arkparse.parsing import ActorTransform
from arkparse.parsing.struct.ark_dino_ancestor_entry import ArkDinoAncestorEntry

from arkparse.utils.json_utils import DefaultJsonEncoder

if TYPE_CHECKING:
    from arkparse.object_model.cryopods.cryopod import Cryopod

# Team id of dinos in the world that anybody can claim. Cryopod mods give it to the dinos they hold, too.
PLACEHOLDER_TEAM = 2000000000
# Teams below this are the game's own: those of wild dinos.
FIRST_TRIBE_TEAM = 50000

class TamedDino(Dino):
    owner: DinoOwner
    inv_uuid: UUID
    _inventory: Inventory
    tamed_name: str
    percentage_imprinted: float
    cryopod: "Cryopod"
    neutered: bool

    @property
    def percentage_imprinted(self):
        return self.stats._percentage_imprinted
    
    @property
    def location(self) -> ActorTransform:
        if self.cryopod is not None and self._location.in_cryopod:
            container = self.save.get_container_of_inventory(self.cryopod.owner_inv_uuid)
            if container is not None and container.location is not None:
                # A copy: the container itself is in the world, not in a cryopod.
                self._location = copy.copy(container.location)
                self._location.in_cryopod = True

        return self._location
    
    def __init_props__(self):
        self._inventory = None
        super().__init_props__()

        self.cryopod = None
        self.tamed_name = self.object.get_property_value("TamedName", "NONE")
        inv_uuid: ObjectReference = self.object.get_property_value("MyInventoryComponent")
        self.owner = DinoOwner(self.object)
        self.neutered = self.object.get_property_value("bNeutered", False)


        if inv_uuid is None:
            self.inv_uuid = None
            self._inventory = None
        else:
            try:
                self.inv_uuid = UUID(inv_uuid.value)
            except AttributeError:
                self.inv_uuid = None
                self._inventory = None

    def __init__(
        self,
        uuid: UUID = None,
        save: AsaSave = None,
        bypass_inventory: bool = True,
        selected_property_names: Optional[Collection[str]] = None,
    ):
        self.inv_uuid = None
        self._inventory = None
        super().__init__(uuid, save=save, selected_property_names=selected_property_names)

        if self.inv_uuid is not None and not bypass_inventory:
            self._inventory = Inventory(self.inv_uuid, save=save)

    @property
    def inventory(self) -> Inventory:
        if self._inventory is None and self.inv_uuid is not None:
            self._inventory = Inventory(self.inv_uuid, save=self.save)
        return self._inventory

    def __str__(self) -> str:
        return "Dino(type={}, lv={}, owner={})".format(self.get_short_name(), self.stats.current_level, str(self.owner.tribe))
    
    def is_ancestor_of(self, other: "TamedDino") -> bool:
        if other is None or other.object is None or self.object is None:
            return False

        ancestors: List[ArkDinoAncestorEntry] = other.object.get_property_value("DinoAncestors", [])
        ancestors_m: List[ArkDinoAncestorEntry] = other.object.get_property_value("DinoAncestorsMale", [])

        for anc in ancestors:
            if anc.female.id_ == self.id_ or anc.male.id_ == self.id_:
                return True
        for anc in ancestors_m:
            if anc.female.id_ == self.id_ or anc.male.id_ == self.id_:
                return True
            
        return False
    
    @property
    def generation(self) -> int:
        ancestors: List[ArkDinoAncestorEntry] = self.object.get_property_value("DinoAncestors", [])
        ancestors_m: List[ArkDinoAncestorEntry] = self.object.get_property_value("DinoAncestorsMale", [])
        return max(len(ancestors), len(ancestors_m)) + 1
    
    @property
    def ancestor_ids(self) -> set[DinoId]:
        if self.object is None:
            return set()
        ancestors: List[ArkDinoAncestorEntry] = self.object.get_property_value("DinoAncestors", [])
        ancestors_m: List[ArkDinoAncestorEntry] = self.object.get_property_value("DinoAncestorsMale", [])
        ids = set()
        for anc in ancestors:
            ids.add(anc.female.id_)
            ids.add(anc.male.id_)
        for anc in ancestors_m:
            ids.add(anc.female.id_)
            ids.add(anc.male.id_)
        return ids

    @property
    def owning_team(self) -> Optional[int]:
        """The team that owns this dino.

        Cryopod mods store PLACEHOLDER_TEAM as the team of a dino they hold; its
        owner is then whoever holds the cryopod. None when that can't be found.
        """
        team = self.owner.target_team if self.owner is not None else None
        if team is not None and team != PLACEHOLDER_TEAM:
            return team
        if self.cryopod is None or self.cryopod.owner_inv_uuid is None or self.save is None:
            return None
        holder = self.save.get_container_of_inventory(self.cryopod.owner_inv_uuid)
        holder_team = holder.get_property_value("TargetingTeam") if holder is not None else None
        return holder_team if holder_team != PLACEHOLDER_TEAM else None
    
    @property
    def is_unclaimed(self) -> bool:
        """Whether a dino in the world was tamed or born but belongs to nobody: a baby not claimed yet, one
        that can be claimed again, or one back in a team of the game. A cryopod always has a holder."""
        team = self.object.get_property_value("TargetingTeam")
        return not self.is_cryopodded and team is not None and (team == PLACEHOLDER_TEAM or team < FIRST_TRIBE_TEAM)

    @property
    def taming_effectiveness(self) -> Optional[float]:
        """How well it was tamed, 0 to 1. The save only holds what was lost, so a dino without a loss
        gives 1. None when the save has no status of the dino."""
        if self.stats is None or self.stats.object is None:
            return None
        return 1 / (1 + self.stats.object.get_property_value("TamedIneffectivenessModifier", 0.0))

    @property
    def downloaded_at(self) -> Optional[float]:
        """When it last arrived from another server, in game time (the clock of `save.save_context.game_time`).
        None if it never did, but also for some that did: `get_uploaded_from_server_name` knows more of them.
        A dino in a cryopod can carry the time of the server it came from, which may lie ahead."""
        return self.object.get_property_value("DinoDownloadedAtTime")

    @property
    def mating_enabled(self) -> bool:
        """Whether mating is switched on in the dino's menu. A cryopod doesn't keep it: False there."""
        return self.object.get_property_value("bEnableTamedMating", False)

    @property
    def next_mating_time(self) -> Optional[float]:
        """When the dino may mate again, None if it never had to wait. In the world this is in game
        time (the clock of `save.save_context.game_time`), in a cryopod in real time (UTC, seconds
        since 1970). `mating_ready_in` takes care of the difference."""
        return self.object.get_property_value("NextAllowedMatingTime")

    def mating_ready_in(self, utc_now: Optional[float] = None) -> Optional[float]:
        """The seconds until the wait after the last mating is over, 0 when it is.

        A dino in the world waits in game time, which stands still while the server is off, so the
        answer is about the moment of the save. A dino in a cryopod waits in real time. `utc_now`
        (seconds since 1970) is the moment to answer for; it changes nothing for a dino in the
        world. Left out, it is the moment of the save as the cryopod knows it, from the two clocks
        it noted when the dino went in. The time the server was off since then is missing from
        that, so the wait can come out too long, never too short; `DinoApi.get_save_time_utc` is closer.
        A cryopod that noted no clocks (some mods) is answered for now.

        None for a dino that is in no save (uploaded to a cluster), unless it has nothing to wait for.
        """
        ready = self.next_mating_time
        if ready is None:
            return 0.0
        if self.is_cryopodded:
            now = utc_now if utc_now is not None else self._cryopod_time_utc()
        else:
            now = self.save.save_context.game_time if self.save is not None else None
        return max(0.0, ready - now) if now is not None else None

    def _cryopod_time_utc(self) -> float:
        offset = self.cryopod.utc_offset if self.cryopod is not None else None
        if offset is None or self.save is None:
            return time.time()
        return self.save.save_context.game_time + offset

    def can_mate(self, utc_now: Optional[float] = None) -> bool:
        """Whether nothing in the save keeps this dino from mating: it is grown up, alive, somebody's, not
        neutered, not pregnant, and its wait is over (see `mating_ready_in`, also for `utc_now`).
        Not in the save, so not looked at: whether its species breeds at all, and a partner. Mating
        may still have to be switched on (`mating_enabled`), and a dino in a cryopod has to come out."""
        return (not self.object.get_property_value("bIsBaby", False) and not self.neutered and not self.is_dead
                and not self.is_unclaimed and not self.is_pregnant and self.mating_ready_in(utc_now) == 0)

    @property
    def pregnancy(self) -> Optional[Pregnancy]:
        """How far the dino is and what it carries, None if it isn't pregnant. No dino in a cryopod
        has one: a cryopod doesn't keep it."""
        return Pregnancy.of(self.object)

    @property
    def is_pregnant(self) -> bool:
        return self.object.get_property_value("BabyGestationProgress", 0.0) > 0

    def add_experience(self, amount: float):
        self.stats.add_experience(amount)

    @staticmethod
    def from_object(dino_obj: ArkGameObject, status_obj: ArkGameObject, cryopod: "Cryopod" = None):
        d: TamedDino = TamedDino()
        d.object = dino_obj
        d.__init_props__()

        d.cryopod = cryopod
        Dino.from_object(dino_obj, status_obj, d)

        return d
    
    def remove_from_save(self):
        if self.inventory is not None:
            for item in [*self.inventory.items.keys(), *self.inventory.equipped_items]:
                self.save.remove_obj_from_db(item)
            self.save.remove_obj_from_db(self.inv_uuid)
        super().remove_from_save()

    def store_binary(self, path: Path, name = None, prefix = "obj_", no_suffix=False, force_inventory=False):
        if self.inventory is None and force_inventory:
            raise ValueError("Cannot store TamedDino without inventory.")
        # print(self.inventory)
        if self.inventory is not None:
            self.inventory.store_binary(path, name, no_suffix=no_suffix)
        # print(f"Storing TamedDino {self.object.uuid} at {path}")
        return super().store_binary(path, name, prefix, no_suffix)

    def to_json_obj(self, utc_now: Optional[float] = None):
        """`utc_now`: the moment `CanMate` and `MatingReadyIn` are about, see `mating_ready_in`."""
        json_obj = super().to_json_obj()
        if self.cryopod is not None and self.cryopod.object is not None and self.cryopod.object.uuid is not None:
            json_obj["CryopodUUID"] = self.cryopod.object.uuid.__str__()
        json_obj["TamingEffectiveness"] = self.taming_effectiveness
        json_obj["CanMate"] = self.can_mate(utc_now)
        json_obj["MatingReadyIn"] = self.mating_ready_in(utc_now)
        pregnancy = self.pregnancy
        json_obj["Pregnancy"] = pregnancy.to_json_obj() if pregnancy is not None else None
        return json_obj
    
    def set_owner(self, owner: DinoOwner):
        self.owner.replace_with(owner, self.binary)
        self.update_binary()

    def set_name(self, name: str):
        # A tame that was never named has no TamedName property at all (ARK
        # leaves out the empty default), so it is rewritten rather than replaced:
        # in place if present, otherwise directly before TamedTimeStamp, where
        # named tames carry it.
        current = next((p for p in self.object.properties if p.name == "TamedName"), None)
        if current is not None:
            position = current.name_position
            self.binary.set_position(position)
            self.binary.snip_bytes(len(current.bytes))
        else:
            anchor = next((p for anchor_name in ("TamedTimeStamp", "bServerInitializedDino", "bIsFemale")
                           for p in self.object.properties if p.name == anchor_name), None)
            if anchor is None:
                raise ValueError(f"Dino {self.object.uuid} has no property to place TamedName before")
            position = anchor.name_position
            for table_name in ("TamedName", "StrProperty"):
                if self.save.save_context.get_name_id(table_name) is None:
                    self.save.add_name_to_name_table(table_name)

        self.binary.insert_string_property(position, "TamedName", name)
        self.tamed_name = name
        self.update_binary()
        self.update_object()

    def add_item(self, item: UUID):        
        if self.inventory is None:
            raise ValueError("Cannot add item to TamedDino without inventory!")
        self.inventory.add_item(item)
        return True
    
    def set_neutered(self, neutered: bool):
        self.set_properties(bNeutered=neutered)

    def set_imprint(self, percentage: float, imprinter_name: Optional[str] = None):
        """Imprint the dino, 0 to 100. The game knows the imprinter by an account id beside the
        name; it is dropped with a new name, so it never points at somebody else."""
        self.stats.set_imprint(percentage)
        if imprinter_name is not None and imprinter_name != self.object.get_property_value("ImprinterName"):
            self.set_properties(ImprinterName=imprinter_name or None, ImprinterPlayerUniqueNetId=None)

    def create_inventory(self, class_: Optional[str] = None) -> Inventory:
        """Give a dino without an inventory (just tamed or generated) an empty one, as the game would
        when it loads the dino. `class_` is only needed for a species `dino_factory` has none for."""
        from .dino_factory import add_inventory
        if self.inv_uuid is None or not self.save.is_in_db(self.inv_uuid):
            add_inventory(self, class_)
            self.reload()
        return self.inventory
    
    def remove_item(self, item: UUID):
        self.inventory.remove_item(item)
        self.update_binary()
        self.save.remove_obj_from_db(item)

    def to_json_str(self):
        return json.dumps(self.to_json_obj(), default=lambda o: o.to_json_obj() if hasattr(o, 'to_json_obj') else None, indent=4, cls=DefaultJsonEncoder)
