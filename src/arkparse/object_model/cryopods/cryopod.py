import json
import os
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID
from enum import Enum
from typing import List, Optional, TYPE_CHECKING

from arkparse import AsaSave
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.object_model.misc.__parsed_object_base import ParsedObjectBase
from arkparse.object_model.equipment.saddle import Saddle
from arkparse.object_model.dinos.tamed_dino import TamedDino
from arkparse.parsing import ArkBinaryParser
from arkparse.object_model.misc.inventory_item import InventoryItem
from arkparse.parsing.struct.ark_custom_item_data import ArkCustomItemData
from arkparse.parsing.struct.actor_transform import ActorTransform
from arkparse.logging import ArkSaveLogger
from arkparse.utils.import_file import store_export_info

# legacy classes 
from arkparse.parsing._legacy_parsing.ark_binary_parser import ArkBinaryParser as LegacyArkBinaryParser
from arkparse.parsing._legacy_parsing.ark_property import ArkProperty as LegacyArkProperty

if TYPE_CHECKING:
    from arkparse.object_model.dinos.dino_id import DinoId
    from arkparse.object_model.misc.inventory import Inventory

@contextmanager
def _parser_logging():
    """Everything the parser reads goes into the log, for the second look at what couldn't be read. Afterwards it is as it was, also when that fails too."""
    was = ArkSaveLogger._log_level_states.get(ArkSaveLogger.LogTypes.PARSER.value, False) if ArkSaveLogger._log_level_states else False
    ArkSaveLogger.set_log_level(ArkSaveLogger.LogTypes.PARSER, True)
    try:
        yield
    finally:
        ArkSaveLogger.set_log_level(ArkSaveLogger.LogTypes.PARSER, was)


class EmbeddedCryopodData:
    class Item:
        DINO_AND_STATUS = 0
        SADDLE = 1
        COSTUME = 2
        HAT = 3
        GEAR = 4
        PET = 5

    custom_data: ArkCustomItemData
    
    def __init__(self, custom_item_data: ArkCustomItemData):
        self.custom_data = custom_item_data

    def __unembed__(self, item):
        parser = None
        try:
            if item == self.Item.DINO_AND_STATUS:
                bts = self.custom_data.byte_arrays[0].data if len(self.custom_data.byte_arrays) > 0 else b""

                if len(bts) != 0:
                    is_legacy = ArkBinaryParser.is_legacy_compressed_data(bts)

                    ArkSaveLogger.parser_log(f"Unembedding cryopod data, size: {len(bts)} bytes, legacy: {is_legacy}")
                    ParserClass: type[ArkBinaryParser] | type[LegacyArkBinaryParser] = LegacyArkBinaryParser if is_legacy else ArkBinaryParser
                    parser: ArkBinaryParser = ParserClass.from_deflated_data(bts)
                    parser.in_cryopod = True

                    # The embedded objects carry name ids absent from the save's
                    # name table, so unknown names are fabricated for this whole
                    # block (the debug re-parse in the except branch included).
                    with parser.save_context.unknown_names_allowed():
                        try:
                            objects: List[ArkGameObject] = []
                            if not is_legacy:
                                parser.skip_bytes(8)  # Skip the first 8 bytes (header)
                            nr_of_obj = parser.read_uint32()
                            ArkSaveLogger.parser_log(f"Number of embedded objects: {nr_of_obj}")
                            for _ in range(nr_of_obj):
                                objects.append(ArkGameObject(binary_reader=parser, from_custom_bytes=True))
                            for obj in objects:
                                # parser.position += 8 if is_legacy else 0
                                obj.read_props_at_offset(parser, legacy=is_legacy)
                        except Exception as e:
                            ArkSaveLogger.error_log(f"Error reading embedded cryopod data:")
                            parser.structured_print()
                            ArkSaveLogger.parser_log(f"Made structured print of parser at error")
                            try:
                                with _parser_logging():
                                    objects = []
                                    parser.position = 4 if is_legacy else 12
                                    for _ in range(nr_of_obj):
                                        objects.append(ArkGameObject(binary_reader=parser, from_custom_bytes=True))
                                    for obj in objects:
                                        # parser.position += 8 if is_legacy else 0
                                        obj.read_props_at_offset(parser, legacy=is_legacy)
                            except Exception as _:
                                pass
                            raise e

                    if is_legacy:
                        ArkSaveLogger.parser_log("Parsed legacy cryopod data")

                    # What the objects' property positions refer to, for set_dino_id.
                    self.inflated_data = None if is_legacy else parser.byte_buffer
                    return objects[0], objects[1]

                return None, None
            elif item == self.Item.SADDLE:
                bts = self.custom_data.byte_arrays[1].data if len(self.custom_data.byte_arrays) > 1 else b""
                if len(bts) > 10:
                    parser = ArkBinaryParser(bts)
                    first_int = parser.read_uint32()
                    if first_int > 6:
                        second_int = parser.read_uint32()
                        if second_int == 7:
                            parser.skip_bytes(8)
                            ArkSaveLogger.parser_log("Detected modern saddle data in cryopod")
                        else:
                            raise Exception("Unsupported embedded data version for saddle")
                    else:
                        parser = LegacyArkBinaryParser(bts)
                        PropType = LegacyArkProperty
                        parser.skip_bytes(4)
                        ArkSaveLogger.objects_log("Detected legacy saddle data in cryopod")
                    with parser.save_context.unknown_names_allowed():
                        try:
                            obj = ArkGameObject(binary_reader=parser, no_header=True)
                        except Exception as e:
                            ArkSaveLogger.error_log(f"Error reading saddle data: {e}")
                            parser.structured_print()
                            parser.store()
                            with _parser_logging():
                                obj = ArkGameObject(binary_reader=parser, no_header=True)
                            raise e

                    props_to_purge = ['ItemQuantity', 'ItemStatValues', 'bAllowRemovalFromInventory', 'SteamUserItemID', 'CustomItemName', 'OriginalItemDropLocation', 'EggGenderOverride', 'ItemCustomClass', 'EggDinoAncestors', \
                                      'NextSpoilingTime', 'ClusterSpoilingTimeUTC', 'CustomItemDatas', 'EggNumberMutationsApplied', 'EggNumberOfLevelUpPointsApplied', 'bHideFromInventoryDisplay', 'CustomItemColors', 'CustomCosmeticAuthVars', \
                                      'CraftQueue', 'ExpirationTimeUTC', 'bIsBlueprint', 'bAllowRemovalFromSteamInventory', 'NextCraftCompletionTime', 'EggDinoGeneTraits', 'bFromSteamInventory', 'EggDinoAncestorsMale', 'bIsRepairing', \
                                      'EggColorSetIndices', 'ItemColorID', 'SlotIndex', 'bIsFoodRecipe', 'bIsInitialItem', 'OwnerPlayerDataId', 'LastSpoilingTime', 'CustomCosmeticModSkinVariantID', 'EggRandomMutationsFemale', \
                                      'ItemProfileVersion', 'PreSkinItemColorID', 'bIsCustomRecipe', 'AssociatedDinoID2', 'CustomCosmeticModSkinReplacementID', 'bIsFromAllClustersInventory', 'bDoApplyOriginalColorsWhenUnskinned', \
                                      'UploadEarliestValidTime', 'EggTamedIneffectivenessModifier', 'AssociatedDinoID1', 'WeaponClipAmmo', 'EggRandomMutationsMale']
                                      
                    new_props = []
                    for prop in obj.properties:
                        if prop.name not in props_to_purge:
                            new_props.append(prop)
                    obj.properties = new_props
                    obj.blueprint = obj.blueprint.replace("BlueprintGeneratedClass ", "")
                    
                    return obj
                return None 
            else:
                ArkSaveLogger.warning_log(f"Unsupported item type: {item}")
            
            return None
    
        except Exception as e:
            if "Unsupported embedded data version" not in str(e):
                ArkSaveLogger.error_log(f"Error unembedding item {item}: {e}")
            raise e
    
    def get_dino_obj(self):
        return self.__unembed__(self.Item.DINO_AND_STATUS)
    
    def get_saddle_obj(self):
        return self.__unembed__(self.Item.SADDLE)

class Cryopod(InventoryItem): 
    class CryopodType(Enum):
        NORMAL = "Normal"
        SCS = "SCS"
        PELAYORIS = "Pelayoris"
        DINO_DEPOT = "Dino Depot"
        
    embedded_data: EmbeddedCryopodData
    dino: TamedDino
    saddle: Saddle
    costume: any
    type: CryopodType

    def _parse(self):
        if self.object is None:
            # ArkSaveLogger.warning_log("Cryopod object is None, cannot parse embedded data")
            return
        
        dino_data = self.dino_data_of(self.object)

        self.embedded_data = EmbeddedCryopodData(dino_data) if dino_data is not None else None

        if self.embedded_data is None:
            self.dino = None
            self.saddle = None
            return
        
        dino_obj, status_obj = self.embedded_data.get_dino_obj()
        
        if dino_obj is not None and status_obj is not None:
            self.dino = TamedDino.from_object(dino_obj, status_obj, self)
            self.dino.save = self.save
            self.dino.is_cryopodded = True
            self.dino._location.in_cryopod = True

        # Parse saddle if any.
        saddle_obj = self.embedded_data.get_saddle_obj()
        if saddle_obj is not None:
            self.saddle = Saddle.from_object(saddle_obj)
            if self.saddle is not None:
                # Associate save to the saddle.
                self.saddle.save = self.save

        self.type = None
        if "SCSCryopod" in self.object.blueprint:
            self.type = self.CryopodType.SCS
        elif "Mod_C" in self.object.blueprint:
            self.type = self.CryopodType.PELAYORIS
        elif "ItemDinoball.ItemDinoball_C" in self.object.blueprint:
            self.type = self.CryopodType.DINO_DEPOT
        else:
            self.type = self.CryopodType.NORMAL

        super().__init_props__()


    def __init__(self, uuid: UUID = None, save: AsaSave = None):
        super().__init__(uuid, save=save)
        self.dino = None
        self.saddle = None
        self.costume = None
        self.embedded_data = None
    
        self._parse()
        

    @staticmethod
    def dino_data_of(obj: ArkGameObject):
        """The part of a cryopod's CustomItemDatas that is about the dino, None if there is none."""
        datas = obj.get_array_property_value("CustomItemDatas") or []
        at = 2 if "Mod_C" in obj.blueprint else 0               # the Pelayoris mod puts its own first
        return datas[at] if len(datas) > at else None

    @staticmethod
    def utc_offset_of(dino_data) -> Optional[float]:
        """`utc_offset`, from what `dino_data_of` gives: without reading the dino itself."""
        doubles = dino_data.doubles if dino_data is not None else []
        if len(doubles) < 7 or doubles[0] <= 0 or doubles[6] <= 0:
            return None
        return doubles[6] - doubles[0]

    def is_empty(self):
        return self.dino is None

    @property
    def utc_offset(self) -> Optional[float]:
        """Real time (UTC, seconds since 1970) minus game time at the moment the dino went in, from
        the clocks the game notes in the cryopod; None if there are none (empty, or some mods').
        Game time stands still while the server is off, so this grows over the life of a server."""
        return self.utc_offset_of(self.embedded_data.custom_data if self.embedded_data is not None else None)

    def __str__(self):
        if self.is_empty():
            return "Cryopod(empty)"
        
        return "Cryopod(dino={}, lv={}, saddle={}, type={})".format(self.dino.get_short_name(), self.dino.stats.current_level, "no saddle" if self.saddle is None else self.saddle.get_short_name(), self.type.value if self.type is not None else "Unknown")

    def to_json_obj(self, utc_now: Optional[float] = None):
        """`utc_now`: the moment the dino's `CanMate` and `MatingReadyIn` are about (`DinoApi.get_save_time_utc`). Left out, they
        go by the clocks of this cryopod alone, and the wait can be too long (see `TamedDino.mating_ready_in`)."""
        base = super().to_json_obj()

        if self.is_empty():
            return base
        
        base["Dino"] = self.dino.to_json_obj(utc_now) if self.dino is not None else None
        base["Saddle"] = self.saddle.to_json_obj() if self.saddle is not None else None
        base["CryopodType"] = self.type.value if self.type is not None else None
        
        return base

    @staticmethod
    def from_object(obj: ArkGameObject, blueprint: Optional[str] = "/Game/Extinction/CoreBlueprints/Weapons/PrimalItem_WeaponEmptyCryopod.PrimalItem_WeaponEmptyCryopod_C"):
        cryo = Cryopod()
        cryo.object = obj
        cryo.object.blueprint = blueprint
        cryo._parse()

        return cryo

    VANILLA_BLUEPRINT = "/Game/Extinction/CoreBlueprints/Weapons/PrimalItem_WeaponEmptyCryopod.PrimalItem_WeaponEmptyCryopod_C"

    @staticmethod
    def from_dino(dino: TamedDino, inventory: Optional["Inventory"] = None, remove_from_world: bool = True,
                  discard_inventory: bool = False) -> "Cryopod":
        """Put a dino from the world into a new cryopod, created in the dino's save.

        With `inventory` the cryopod is placed in it; otherwise it belongs to no
        inventory yet and can be added to one later with
        `inventory.add_item(cryopod.uuid)`. The dino leaves the world unless
        `remove_from_world` is False.

        Only the dino and its status component go into the cryopod -- there is no
        room for its inventory -- so a dino carrying items (an equipped saddle
        included, see `Inventory.equipped_items`) is refused unless
        `discard_inventory` is set, which deletes them with it.
        """
        from arkparse.object_model.cryopods import embedded_writer as writer

        save = dino.save
        if dino.cryopod is not None:
            raise ValueError(f"{dino} is already in a cryopod")
        if dino.stats is None or dino.stats.object is None:
            raise ValueError(f"{dino} has no status component to put in the cryopod")
        items = [*dino.inventory.items, *dino.inventory.equipped_items] if dino.inventory is not None else []
        if items and not discard_inventory:
            raise ValueError(f"{dino} carries {len(items)} item(s) (an equipped saddle included), which a cryopod "
                             "cannot hold; remove them first or pass discard_inventory=True")

        data = writer.build_cryopod_data(dino)

        uuid, _ = ParsedObjectBase._generate(save, os.path.join("templates", "item", "cryopod_dino"))
        item = InventoryItem(uuid, save)
        item.reidentify(uuid, update=False)

        binary = writer.replace_custom_item_data(bytearray(item.binary.byte_buffer),
                                                 item.object.find_property("CustomItemDatas"),
                                                 data.to_bytes(writer.save_name_writer(save)))
        item.binary.byte_buffer = bytes(binary)
        item.update_object()
        item.binary.replace_u32(item.object.find_property("AssociatedDinoID1"), dino.id_.id1)
        item.binary.replace_u32(item.object.find_property("AssociatedDinoID2"), dino.id_.id2)
        item.binary.replace_float(item.object.find_property("SavedDurability"), 1.0)
        item.binary.replace_double(item.object.find_property("LastAutoDurabilityDecreaseTime"),
                                   save.save_context.game_time)
        item.update_binary()

        if inventory is not None:
            inventory.add_item(uuid)
        if remove_from_world:
            dino.remove_from_save()

        return Cryopod(uuid, save)

    def custom_dino_data(self) -> Optional[ArkCustomItemData]:
        """The CustomItemData element that holds the dino (`None` for an empty cryopod)."""
        datas = self.object.get_array_property_value("CustomItemDatas") if self.object is not None else None
        if not datas:
            return None
        if "Mod_C" in self.object.blueprint:
            return datas[2] if len(datas) > 2 else None
        return datas[0]

    def release_dino(self, location: "ActorTransform", discard_saddle: bool = False,
                     utc_now: Optional[float] = None) -> TamedDino:
        """Take the dino out of the cryopod and put it in the world at `location`.

        The dino and its status component become save objects again (see
        `embedded_writer.build_world_dino`), with new UUIDs and a new actor name;
        the dino keeps its DinoID. The cryopod is taken out of its inventory and
        deleted. A saddle stored in the cryopod can't come along (the released
        dino has no inventory yet), so such a cryopod is refused unless
        `discard_saddle` is set.
        """
        from uuid import uuid4
        from arkparse.object_model.cryopods import embedded_writer as writer
        from arkparse.object_model.misc.inventory import Inventory

        if self.is_empty():
            raise ValueError("The cryopod is empty")
        if self.saddle is not None and not discard_saddle:
            raise ValueError(f"The cryopod also holds a saddle ({self.saddle.get_short_name()}), which the released "
                             "dino can't take along; pass discard_saddle=True to release it without")
        data = self.custom_dino_data()
        dino_uuid, status_uuid = uuid4(), uuid4()
        dino_binary, status_binary, _ = writer.build_world_dino(data, self.save, dino_uuid, status_uuid,
                                                                     (location.x, location.y, location.z), utc_now)

        # The transform goes in first: an object is read (and kept) as it is added.
        self.save.add_actor_transforms(dino_uuid.bytes + location.to_bytes())
        self.save.read_actor_locations()
        self.save.add_obj_to_db(status_uuid, status_binary)
        self.save.add_obj_to_db(dino_uuid, dino_binary)

        if self.owner_inv_uuid is not None:
            inventory = Inventory(self.owner_inv_uuid, self.save)
            if inventory.object is not None:
                inventory.remove_item(self.uuid)
        self.save.remove_obj_from_db(self.uuid)

        return TamedDino(dino_uuid, save=self.save)

    def reidentify_dino(self, dino_id: Optional["DinoId"] = None):
        """Give the dino in the cryopod a new identity: a new DinoID (random unless
        `dino_id` is given) and new UUIDs for it and its status component, as
        `Dino.reidentify` does for a dino in the world."""
        from uuid import uuid4
        from arkparse.object_model.cryopods import embedded_writer as writer
        from arkparse.object_model.dinos.dino_id import DinoId

        datas = self.object.get_array_property_value("CustomItemDatas")
        if self.is_empty() or len(datas) != 1:
            raise NotImplementedError("Only vanilla cryopods holding a dino can be reidentified")
        data = datas[0]
        embedded = EmbeddedCryopodData(data)
        dino_obj, _ = embedded.get_dino_obj()
        if embedded.inflated_data is None:
            raise NotImplementedError("Cryopods from before the UE5.5 update can't be reidentified")

        dino_id = dino_id if dino_id is not None else DinoId.generate()
        inflated = bytearray(embedded.inflated_data)
        for name, value in (("DinoID1", dino_id.id1), ("DinoID2", dino_id.id2)):
            prop = dino_obj.find_property(name)
            inflated[prop.value_position:prop.value_position + 4] = value.to_bytes(4, "little")

        # Both object headers carry the dino's UUID; the status component's own
        # UUID closes its property block, which ends where the name table starts.
        names_offset = int.from_bytes(data.byte_arrays[0].data[8:12], "little")
        status_uuid = bytes(inflated[names_offset - 20:names_offset - 4])
        inflated = inflated.replace(dino_obj.uuid.bytes, uuid4().bytes).replace(status_uuid, uuid4().bytes)

        data.byte_arrays[0].data = ArkBinaryParser.to_deflated_data(bytes(inflated), names_offset)
        data.byte_arrays[0].size = len(data.byte_arrays[0].data)

        binary = writer.replace_custom_item_data(bytearray(self.binary.byte_buffer),
                                                 self.object.find_property("CustomItemDatas"),
                                                 data.to_bytes(writer.save_name_writer(self.save)))
        self.binary.byte_buffer = bytes(binary)
        self.update_object()
        self.binary.replace_u32(self.object.find_property("AssociatedDinoID1"), dino_id.id1)
        self.binary.replace_u32(self.object.find_property("AssociatedDinoID2"), dino_id.id2)
        self.update_binary()
        self.update_object()
        self._parse()

    def store_binary(self, path: Path, name: str = None, prefix: str = "cryo_", no_suffix: bool = False):
        """Export the cryopod, dino included, for `DinoApi.import_cryopod`.

        The names are located while parsing rather than by scanning the bytes for
        name ids (as other exports do), which could also match inside the packed dino.
        """
        from arkparse.object_model.cryopods.embedded_writer import parse_with_name_positions

        binary = self.binary.byte_buffer
        _, positions = parse_with_name_positions(binary, self.uuid, self.blueprint, self.save.save_context)
        names = {position: self.save.save_context.get_name(int.from_bytes(binary[position:position + 4], "little"))
                 for position in positions}

        name = name if name is not None else str(self.uuid)
        path.mkdir(parents=True, exist_ok=True)
        (path / (f"{prefix}{name}.bin" if not no_suffix else f"{prefix}{name}")).write_bytes(binary)
        (path / f"{prefix}{name}_n.json").write_text(json.dumps(names, indent=4))
        store_export_info(path, f"{prefix}{name}", self.save.save_context)


