from typing import Collection, Dict, List, Optional, Tuple, Union
from uuid import UUID, uuid4
from pathlib import Path
import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

from arkparse.object_model.cryopods.cryopod import Cryopod
from arkparse.object_model.dinos.dino import Dino, DinoStats, DinoId
from arkparse.object_model.dinos.tamed_baby import TamedBaby
from arkparse.object_model.dinos.dino_ai_controller import DinoAiController
from arkparse.object_model.dinos.dino_factory import DinoFactory
from arkparse.object_model.dinos.baby import Baby
from arkparse.object_model.dinos.tamed_dino import TamedDino
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.object_model.misc.dino_owner import DinoOwner

from arkparse.parsing import ArkBinaryParser
from arkparse.saves.asa_save import AsaSave
from arkparse.parsing import GameObjectReaderConfiguration
from arkparse.parsing.struct.actor_transform import MapCoords, ActorTransform
from arkparse.enums import ArkMap, ArkStat, ArkDinoTrait
from arkparse.utils import TEMP_FILES_DIR, ImportFile
from arkparse.logging import ArkSaveLogger
from arkparse.classes.dinos import Dinos
from arkparse.object_model.misc.inventory import Inventory
from arkparse.object_model.misc.inventory_item import InventoryItem
from arkparse.object_model.dinos.pedigree import Pedigree, PedigreeIndex
from arkparse.logging.ark_save_logger import mark_as_worker_thread


def _is_parallel_enabled() -> bool:
    """Check if parallel parsing should be enabled (GIL is disabled)."""
    if hasattr(sys, '_is_gil_enabled'):
        return not sys._is_gil_enabled()
    return False


_PARALLEL_ENABLED = _is_parallel_enabled()

_KNOWN_SPECIAL_CASES = [
    "/Game/PrimalEarth/Items/Raft/Raft_BP.Raft_BP_C",
    "/Game/Mods/Ragnarok/Custom_Assets/Dinos/Polar_Bear/Polar_Bear.Polar_Bear_C",
    "/Game/PrimalEarth/Items/Raft/MotorRaft_BP.MotorRaft_BP_C",
    "/Game/Packs/Wasteland/Vehicles/Car/Car_Vehicle_BP.Car_Vehicle_BP_C",
    "/Game/GalaxyWars/Vehicles/Dropship/DropShipBP.DropShipBP_C",  # Galaxy Wars mod, a tamed creature
    "/Game/Aberration/Dinos/Pteroteuthis/Pteroteuthis_Char_BP.Pteroteuthis_Char_BP_C",
    "/Game/Aberration/Dinos/Pteroteuthis/Pteroteuthis_Char_BP_Surface.Pteroteuthis_Char_BP_Surface_C",
    "/Game/Genesis/Dinos/Swarms/InsectSwarmChar_BP.InsectSwarmChar_BP_C",
    "/Game/Genesis/Dinos/Swarms/MicrobeSwarmChar_BP.MicrobeSwarmChar_BP_C",
    "/Game/LostColony/Dinos/LostChargePet/LostCharge_LanternPet_Char_BP.LostCharge_LanternPet_Char_BP_C",
    "/Game/Water/Vessels/Brig/BrigShipBP.BrigShipBP_C",
    "/Game/Water/Vessels/Brig/BrigShipPlayerFollowingBP_Miniboss.BrigShipPlayerFollowingBP_Miniboss_C",
    "/Game/Water/Vessels/Sloop/SloopShipBP.SloopShipBP_C",
    "/Game/Dragontopia/Dragons/Eclipsar/Lumina/Lumina_Character_BP.Lumina_Character_BP_C",
    "/Game/Dragontopia/Dragons/Eclipsar/Umbra/Umbra_Character_BP.Umbra_Character_BP_C"
]


_CRYOPOD_MARKERS = ("PrimalItem_WeaponEmptyCryopod", "PrimalItem_SCSCryopod",
                    "ItemDinoball.ItemDinoball_C")

# Ship hulls (Brig, Sloop, Trireme, Galleon, ...) are creatures in the save:
# they carry DinoID1/DinoID2 and a DinoCharacterStatusComponent. Seats and other
# parts under the same folder are structures, so only the hull classes match.
_VESSEL_FOLDER = "/Game/Water/Vessels/"
_VESSEL_HULL_MARKERS = ("ShipBP", "ShipPlayerFollowingBP")


def _is_vessel_hull(name: str) -> bool:
    if not name.startswith(_VESSEL_FOLDER):
        return False
    class_name = name.rsplit("/", 1)[-1]
    return any(marker in class_name for marker in _VESSEL_HULL_MARKERS)


def _is_creature_bp(name: str) -> bool:
    return "_Character_" in name or name in _KNOWN_SPECIAL_CASES or _is_vessel_hull(name)

# Properties that only creatures carry, whichever mod they came from. Scanning
# for these finds creatures without having to recognise their class path.
_CREATURE_PROPERTIES = ["DinoID1", "DinoID2"]
_TAMED_PROPERTIES = ["TamedTimeStamp", "TamingTeamID"]

def _is_tamed(obj: ArkGameObject) -> bool:
    return any(obj.get_property_value(name) is not None for name in _TAMED_PROPERTIES)

# Creatures and cryopods are selected by different means, so a scan may take
# more than one configuration and merge what each one returns.
_ReaderConfigs = Union[GameObjectReaderConfiguration, List[GameObjectReaderConfiguration], None]


class DinoApi:
    _DEFAULT_CONFIG = GameObjectReaderConfiguration(
        blueprint_name_filter=lambda name: \
            name is not None and \
                (((("/Creatures/" in name) or ("/Dinos/" in name) or ("/Dragons/" in name) or ("/SDinoVariants/" in name) or ("/AstraeosCreatures/" in name)) and "_Character_" in name) or \
                ("DinoCharacterStatusComponent" in name) or \
                (name in _KNOWN_SPECIAL_CASES) or \
                _is_vessel_hull(name) or \
                any(marker in name for marker in _CRYOPOD_MARKERS)))

    def __init__(self, save: AsaSave):
        self.save = save
        self.all_objects = None
        self.parsed_dinos: Dict[UUID, Dino] = {}
        self.parsed_cryopods: Dict[UUID, Cryopod] = {}
        self._cryopod_offsets: Optional[List[Optional[float]]] = None

    @staticmethod
    def _create_dino(uuid: UUID, save: AsaSave, is_tamed: bool, is_baby: bool, bypass_inventory: bool = True,
                     selected_property_names: Optional[Collection[str]] = None) -> Dino:
        if is_tamed:
            if is_baby:
                return TamedBaby(uuid, save=save, selected_property_names=selected_property_names)
            return TamedDino(uuid, save=save, bypass_inventory=bypass_inventory,
                             selected_property_names=selected_property_names)
        else:
            if is_baby:
                return Baby(uuid, save=save, selected_property_names=selected_property_names)
            return Dino(uuid, save=save, selected_property_names=selected_property_names)

    @staticmethod
    def is_applicable_bp(blueprint: str) -> bool:
        return DinoApi._DEFAULT_CONFIG.blueprint_name_filter(blueprint)

    @staticmethod
    def is_cryopod_bp(blueprint: str) -> bool:
        return blueprint is not None and any(m in blueprint for m in _CRYOPOD_MARKERS)

    def _creature_reader_config(self, property_names: List[str]) -> GameObjectReaderConfiguration:
        """Select creatures by properties that only creatures carry.

        This is a raw byte-pattern scan over each object's blob, so unlike the
        class-path filter it is mod-agnostic: a creature from a mod whose class
        path matches none of the known folder names is still found, without
        having to be listed in _KNOWN_SPECIAL_CASES.
        """
        if all(self.save.save_context.get_name_id(p) is None for p in property_names):
            # No name ids at all yields an empty pattern list, which the reader
            # treats as "no property filter" (i.e. parse the entire save), so
            # fall back to the class-path filter instead.
            ArkSaveLogger.warning_log(
                f"Save has no {' or '.join(property_names)} name entry, "
                "falling back to class-path creature filter")
            return DinoApi._DEFAULT_CONFIG

        return GameObjectReaderConfiguration(property_names=list(property_names))

    @staticmethod
    def _support_reader_config() -> GameObjectReaderConfiguration:
        """Cryopods, plus the status components creatures point at.

        Cryopods stay on the class-path filter: a cryopod carries no creature
        property of its own, since the creature inside it is serialised into
        CustomItemDatas, which thousands of unrelated items carry too.

        Status components are never returned as creatures; they are pulled in so
        that each creature's MyCharacterStatusComponent lookup hits the parse
        cache instead of going back to the database one row at a time.
        """
        return GameObjectReaderConfiguration(
            blueprint_name_filter=lambda name: name is not None and (
                "DinoCharacterStatusComponent" in name or DinoApi.is_cryopod_bp(name)))

    @staticmethod
    def _cryopod_reader_config() -> GameObjectReaderConfiguration:
        """Cryopods that actually hold a creature."""
        return GameObjectReaderConfiguration(
            blueprint_name_filter=lambda name: DinoApi.is_cryopod_bp(name),
            property_names=["CustomItemDatas"],
        )

    def _default_reader_configs(self) -> List[GameObjectReaderConfiguration]:
        return [self._creature_reader_config(_CREATURE_PROPERTIES),
                DinoApi._support_reader_config()]

    def _get_tamed_reader_config(self, include_cryopodded: bool = True,
                                 only_cryopodded: bool = False) -> List[GameObjectReaderConfiguration]:
        """Select tamed creatures, and optionally the cryopods holding them.

        TamedTimeStamp and TamingTeamID are carried by creatures and nothing
        else, so that half of the scan needs no class-path filter at all.
        """
        configs = []
        if not only_cryopodded:
            configs.append(self._creature_reader_config(_TAMED_PROPERTIES))
        if include_cryopodded or only_cryopodded:
            configs.append(DinoApi._cryopod_reader_config())
        return configs

    def get_all_objects(self, config: "_ReaderConfigs" = None) -> Dict[UUID, ArkGameObject]:
        """Objects the dino API works on: creatures, their status components and cryopods.

        Creatures and cryopods are selected in separate passes -- one by the
        properties every creature carries, one by class path -- so ``config`` may
        be a list of configurations whose results are merged.
        """
        reuse = False

        if config is None:
            reuse = True
            if self.all_objects is not None:
                return self.all_objects

            configs = self._default_reader_configs()
        else:
            configs = list(config) if isinstance(config, (list, tuple)) else [config]

        objects: Dict[UUID, ArkGameObject] = {}
        for reader_config in configs:
            objects.update(self.save.get_game_objects(reader_config))

        if reuse:
            self.all_objects = objects

        return objects
    
    def get_by_uuid(self, uuid: UUID) -> Optional[Dino]:
        """One dino, as `get_all` gives it under the same uuid: the uuid of a cryopod gives the dino inside it."""
        obj = self.save.get_game_object_by_id(uuid)
        if obj is None:
            return None

        if _is_creature_bp(obj.blueprint):
            if uuid not in self.parsed_dinos:
                is_baby = obj.get_property_value("bIsBaby", False)
                self.parsed_dinos[uuid] = DinoApi._create_dino(uuid, self.save, _is_tamed(obj), is_baby)
            return self.parsed_dinos[uuid]

        cryopod = self.get_cryopod(uuid) if DinoApi.is_cryopod_bp(obj.blueprint) else None
        return cryopod.dino if cryopod is not None else None

    def get_cryopod(self, uuid: UUID) -> Optional[Cryopod]:
        """One cryopod with the dino inside it, or None if it holds none."""
        if uuid not in self.parsed_cryopods:
            obj = self.save.get_game_object_by_id(uuid)
            if obj is None or obj.get_property_value("bIsEngram", default=False) or obj.get_property_value("CustomItemDatas") is None:
                return None
            self._collect_parsed_cryopod(Cryopod(uuid, save=self.save), uuid, {}, include_babies=True)
        cryopod = self.parsed_cryopods[uuid]
        return cryopod if cryopod.dino is not None else None

    def get_all(self, config: _ReaderConfigs = None, include_cryos: bool = True, include_wild: bool = True, include_tamed: bool = True, include_babies: bool = True, only_cryopodded: bool = False, max_workers: int = 6, bypass_inventory: bool = True) -> Dict[UUID, Dino]:
        ArkSaveLogger.api_log("Retrieving all dinos from save...")

        objects = self.get_all_objects(config)
        
        dinos = {}

        if self.all_objects and len(objects) != len(self.all_objects):
            ArkSaveLogger.api_log(f"Found {len(objects)} dinos, parsing them... (and retrieving inventories)")

        # A caller-supplied selection propagates to the per-dino (and per-status-
        # component) reads below, so only the properties asked for get decoded.
        primary = config[0] if isinstance(config, (list, tuple)) and config else config
        selected_property_names = (
            frozenset(primary.selected_property_names)
            if primary is not None and not isinstance(primary, (list, tuple))
            and primary.selected_property_names
            else None
        )

        # Classify objects into categories for parallel processing
        dino_objects_to_parse: List[Tuple[UUID, ArkGameObject, bool, bool]] = []  # (uuid, obj, is_tamed, is_baby)
        cryopod_objects_to_parse: List[Tuple[UUID, ArkGameObject]] = []  # (uuid, obj)
        
        for key, obj in objects.items():

            if not only_cryopodded and _is_creature_bp(obj.blueprint):
                is_tamed = _is_tamed(obj)
                is_baby = obj.get_property_value("bIsBaby", False)
                
                if obj.uuid in self.parsed_dinos:
                    if ((is_tamed and include_tamed) or (not is_tamed and include_wild)) and (not is_baby or include_babies):
                        dinos[key] = self.parsed_dinos[obj.uuid]
                elif (is_tamed and include_tamed) or (not is_tamed and include_wild):
                    if not is_baby or include_babies:
                        dino_objects_to_parse.append((key, obj, is_tamed, is_baby))
            
            elif ("PrimalItem_SCSCryopod" in obj.blueprint or "PrimalItem_WeaponEmptyCryopod" in obj.blueprint or "ItemDinoball.ItemDinoball_C" in obj.blueprint) and include_cryos and include_tamed:
                if not obj.get_property_value("bIsEngram", default=False) and obj.get_property_value("CustomItemDatas") is not None:
                    if obj.uuid in self.parsed_cryopods:
                        self._collect_cached_cryopod(self.parsed_cryopods[obj.uuid], key, dinos, include_babies)
                    else:
                        cryopod_objects_to_parse.append((key, obj))
        
        # Parse dinos - parallel when GIL is disabled
        if dino_objects_to_parse:
            self._parse_dinos_batch(dino_objects_to_parse, dinos, max_workers, bypass_inventory,
                                    selected_property_names)
        
        # Parse cryopods - parallel when GIL is disabled
        if cryopod_objects_to_parse:
            self._parse_cryopods_batch(cryopod_objects_to_parse, dinos, include_babies, max_workers)

        ArkSaveLogger.api_log(f"Parsed {len(dinos)} dinos")

        return dinos

    def _collect_cached_cryopod(self, cryopod: Cryopod, key: UUID, dinos: Dict[UUID, Dino], include_babies: bool):
        if cryopod.dino is not None:
            is_baby = isinstance(cryopod.dino, TamedBaby)
            if include_babies or not is_baby:
                dinos[key] = cryopod.dino
                self.parsed_dinos[cryopod.dino.uuid] = cryopod.dino

    def _collect_parsed_cryopod(self, cryopod: Cryopod, key: UUID, dinos: Dict[UUID, Dino], include_babies: bool):
        self.parsed_cryopods[cryopod.uuid] = cryopod
        if cryopod.dino is not None:
            cryopod.dino.is_cryopodded = True
            is_baby = isinstance(cryopod.dino, TamedBaby)
            if include_babies or not is_baby:
                dinos[key] = cryopod.dino
                self.parsed_dinos[cryopod.dino.uuid] = cryopod.dino

    def _parse_dinos_batch(self, dino_objects_to_parse: List[Tuple[UUID, ArkGameObject, bool, bool]], dinos: Dict[UUID, Dino], max_workers: int, bypass_inventory: bool = True,
                           selected_property_names: Optional[Collection[str]] = None):
        if _PARALLEL_ENABLED and max_workers > 1:
            ArkSaveLogger.api_log(f"Parsing {len(dino_objects_to_parse)} dinos with {max_workers} workers...")
            save = self.save
            _worker_initialized = threading.local()
            error_count = [0]

            def parse_single_dino(item):
                if not getattr(_worker_initialized, 'done', False):
                    mark_as_worker_thread()
                    _worker_initialized.done = True
                key, obj, is_tamed, is_baby = item
                try:
                    return (key, DinoApi._create_dino(obj.uuid, save, is_tamed, is_baby, bypass_inventory,
                                                      selected_property_names))
                except Exception as e:
                    error_count[0] += 1
                    if error_count[0] <= 3:
                        ArkSaveLogger.error_log(f"Parallel dino parse error #{error_count[0]}: {type(e).__name__}: {e}")
                    return (key, None)

            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                results = list(executor.map(parse_single_dino, dino_objects_to_parse))

            for key, dino in results:
                if dino is not None:
                    dinos[key] = dino
                    if selected_property_names is None:  # one read in part would pass for a whole one later
                        self.parsed_dinos[dino.uuid] = dino
        else:
            for key, obj, is_tamed, is_baby in dino_objects_to_parse:
                try:
                    dino = DinoApi._create_dino(obj.uuid, self.save, is_tamed, is_baby, bypass_inventory,
                                                selected_property_names)
                    dinos[key] = dino
                    if selected_property_names is None:  # one read in part would pass for a whole one later
                        self.parsed_dinos[dino.uuid] = dino
                except Exception as e:
                    if ArkSaveLogger._allow_invalid_objects:
                        ArkSaveLogger.error_log(f"Failed to parse dino {obj.uuid}: {e}")
                    else:
                        raise e

    def _parse_cryopods_batch(self, cryopod_objects_to_parse: List[Tuple[UUID, ArkGameObject]], dinos: Dict[UUID, Dino], include_babies: bool, max_workers: int):
        if _PARALLEL_ENABLED and max_workers > 1:
            ArkSaveLogger.api_log(f"Parsing {len(cryopod_objects_to_parse)} cryopods with {max_workers} workers...")
            save = self.save
            _worker_initialized = threading.local()

            def parse_single_cryopod(item):
                if not getattr(_worker_initialized, 'done', False):
                    mark_as_worker_thread()
                    _worker_initialized.done = True
                key, obj = item
                try:
                    return (key, Cryopod(obj.uuid, save=save), None)
                except Exception as e:
                    if "Unsupported embedded data version" in str(e):
                        return (key, None, "unsupported_version")
                    return (key, None, str(e))

            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                cryo_results = list(executor.map(parse_single_cryopod, cryopod_objects_to_parse))

            for key, cryopod, error in cryo_results:
                if cryopod is not None:
                    self._collect_parsed_cryopod(cryopod, key, dinos, include_babies)
                elif error == "unsupported_version":
                    ArkSaveLogger.warning_log(f"Skipping cryopod due to unsupported embedded data version (pre Unreal 5.5)")
                elif error is not None:
                    ArkSaveLogger.error_log(f"Error parsing cryopod: {error}")
                    if not ArkSaveLogger._allow_invalid_objects:
                        raise RuntimeError(f"Cryopod parse error: {error}")
        else:
            for key, obj in cryopod_objects_to_parse:
                try:
                    cryopod = Cryopod(obj.uuid, save=self.save)
                    self._collect_parsed_cryopod(cryopod, key, dinos, include_babies)
                except Exception as e:
                    if "Unsupported embedded data version" in str(e):
                        ArkSaveLogger.warning_log(f"Skipping cryopod {obj.uuid} due to unsupported embedded data version (pre Unreal 5.5)")
                        continue
                    ArkSaveLogger.error_log(f"Error parsing cryopod {obj.uuid}: {e}")
                    if not ArkSaveLogger._allow_invalid_objects:
                        raise e

    def get_at_location(self, map: ArkMap, coords: MapCoords, radius: float = 0.3, tamed: bool = True, untamed: bool = True) -> Dict[UUID, Dino]:
        dinos = self.get_all()

        filtered_dinos = {}

        for key, dino in dinos.items():
            if isinstance(dino, TamedDino) and dino.cryopod is not None:
                continue

            if dino.location is not None and dino.location.is_at_map_coordinate(map, coords, tolerance=radius):
                if (tamed and isinstance(dino, TamedDino)) or (untamed and not isinstance(dino, TamedDino)):
                    filtered_dinos[key] = dino

        return filtered_dinos
    
    def get_all_wild(self) -> Dict[UUID, Dino]:
        return self.get_all(include_cryos=False, include_tamed=False)

    def get_all_wild_tamables(self, config: GameObjectReaderConfiguration = None) -> Dict[UUID, Dino]:
        dinos = self.get_all(config=config, include_cryos=False, include_tamed=False, include_wild=True)
        return {key: dino for key, dino in dinos.items() if dino.get_short_name() + "_C" not in Dinos.non_tameable.all_bps}

    def get_all_tamed(self, include_cryopodded=True, only_cryopodded=False) -> Dict[UUID, TamedDino]:
        config = self._get_tamed_reader_config(
            include_cryopodded=include_cryopodded,
            only_cryopodded=only_cryopodded,
        )
        dinos = self.get_all(
            config=config,
            include_cryos=include_cryopodded,
            include_wild=False,
            include_tamed=True,
            include_babies=True,
            only_cryopodded=only_cryopodded,
        )

        if only_cryopodded:
            tamed = {key: dino for key, dino in dinos.items() if isinstance(dino, TamedDino) and dino.cryopod is not None}
        else:
            tamed = {key: dino for key, dino in dinos.items() if isinstance(dino, TamedDino)}

        if include_cryopodded:
            return tamed
        else:
            return {key: dino for key, dino in tamed.items() if dino.cryopod is None}

    def get_all_babies(self, include_tamed: bool = True, include_cryopodded: bool = True, include_wild: bool = False) -> Dict[UUID, TamedBaby]:
        dinos = self.get_all(include_cryos=include_cryopodded, include_wild=include_wild, include_tamed=include_tamed)

        babies = {key: dino for key, dino in dinos.items() if isinstance(dino, Baby)}

        return babies
    
    def get_save_time_utc(self, dinos: Optional[Dict[UUID, Dino]] = None) -> Optional[float]:
        """About the moment of the save in real time (UTC, seconds since 1970), None if it can't be told.

        A save only has game time, but each cryopod notes both clocks when a dino goes in. The one
        that knows the latest gives the answer. It is too early by however long the server was off since then.
        `dinos`: those of this save, with the ones in cryopods, for who has read them already.
        """
        if dinos is not None:
            offsets = [dino.cryopod.utc_offset for dino in dinos.values() if isinstance(dino, TamedDino) and dino.cryopod is not None]
        else:
            if self._cryopod_offsets is None:                   # only their clocks: reading the dinos too takes several times as long
                config = DinoApi._cryopod_reader_config()
                config.selected_property_names = ["CustomItemDatas"]
                self._cryopod_offsets = [Cryopod.utc_offset_of(Cryopod.dino_data_of(obj)) for obj in self.save.get_game_objects(config).values()]
            offsets = self._cryopod_offsets
        known = [offset for offset in offsets if offset is not None]
        return self.save.save_context.game_time + max(known) if known else None

    def get_json_of(self, dino: Dino) -> dict:
        """The JSON of one dino, with `CanMate` and `MatingReadyIn` as `get_all_able_to_mate` and the export count them.

        Its own `to_json_obj` only knows the clocks of its own cryopod, so there the wait can be too long. It is never
        too short: the clocks of the others are looked up (once) only for a dino that still seems to be waiting.
        """
        if isinstance(dino, TamedDino):
            return dino.to_json_obj(self.get_save_time_utc() if dino.is_cryopodded and dino.mating_ready_in() else None)
        return dino.to_json_obj()

    def get_all_able_to_mate(self, include_cryopodded: bool = True) -> Dict[UUID, TamedDino]:
        """The tames nothing in the save keeps from mating, at the moment of the save (see `TamedDino.can_mate`)."""
        tamed = self.get_all_tamed(include_cryopodded=include_cryopodded)
        utc_now = self.get_save_time_utc(tamed) if include_cryopodded else None
        return {key: dino for key, dino in tamed.items() if dino.can_mate(utc_now)}

    def get_all_pregnant(self) -> Dict[UUID, TamedDino]:
        """The tames that are pregnant; `TamedDino.pregnancy` tells with what."""
        return {key: dino for key, dino in self.get_all_tamed(include_cryopodded=False).items() if dino.is_pregnant}

    def get_all_wanting_cuddle(self) -> Dict[UUID, TamedBaby]:
        """The tamed babies that were waiting for a cuddle at the moment of the save."""
        tamed = self.get_all_tamed(include_cryopodded=False)
        return {key: dino for key, dino in tamed.items() if isinstance(dino, TamedBaby) and dino.wants_cuddle}

    def get_all_in_cryopod(self) -> Dict[UUID, TamedDino]:
        tamed = self.get_all_tamed(include_cryopodded=True, only_cryopodded=True)
        cryod = {key: dino for key, dino in tamed.items() if dino.cryopod is not None}

        return cryod

    def get_all_by_class(self, class_names: List[str], include_cryopodded: bool = True) -> Dict[UUID, Dino]:
        config = GameObjectReaderConfiguration(
            blueprint_name_filter=lambda name: name is not None and ((name in class_names) or (include_cryopodded and DinoApi.is_cryopod_bp(name)))
        )

        dinos = self.get_all(config, include_cryos=include_cryopodded)
        class_dinos = {k: v for k, v in dinos.items() if v.object.blueprint in class_names}

        return class_dinos
    
    def get_all_wild_by_class(self, class_name: List[str]) -> Dict[UUID, Dino]:
        dinos = self.get_all_by_class(class_name, include_cryopodded=False)
        wild_dinos = {k: v for k, v in dinos.items() if not isinstance(v, TamedDino)}

        return wild_dinos

    def get_all_tamed_by_class(self, class_name: List[str], include_cryopodded: bool = True) -> Dict[UUID, TamedDino]:
        dinos = self.get_all_by_class(class_name, include_cryopodded=include_cryopodded)
        tamed_dinos = {k: v for k, v in dinos.items() if isinstance(v, TamedDino)}

        return tamed_dinos
    
    def get_owned_by_tribe(self, tribe_id: int, include_cryopodded: bool = True) -> Dict[UUID, TamedDino]:
        dinos = self.get_all_tamed(include_cryopodded=include_cryopodded)
        tribe_dinos = {k: v for k, v in dinos.items() if v.owning_team == tribe_id}

        return tribe_dinos
    
    def get_all_of_at_least_level(self, level: int) -> Dict[UUID, Dino]:
        dinos = self.get_all()
        level_dinos = {k: v for k, v in dinos.items() if v.stats.current_level >= level}

        return level_dinos
    
    def get_all_wild_of_at_least_level(self, level: int) -> Dict[UUID, Dino]:
        dinos = self.get_all_of_at_least_level(level)
        wild_dinos = {k: v for k, v in dinos.items() if not isinstance(v, TamedDino)}

        return wild_dinos
    
    def get_all_tamed_of_at_least_level(self, level: int) -> Dict[UUID, TamedDino]:
        dinos = self.get_all_of_at_least_level(level)
        tamed_dinos = {k: v for k, v in dinos.items() if isinstance(v, TamedDino)}

        return tamed_dinos
    
    def get_all_with_stat_of_at_least(self, value: int, stat: List[ArkStat] = None) -> Dict[UUID, Dino]:
        dinos = self.get_all()
        filtered_dinos = {}
        
        for key, dino in dinos.items():
            stats_above = dino.stats.get_of_at_least(value)
            if len(stats_above) and (stat is None or any(s in stats_above for s in stat)):
                filtered_dinos[key] = dinos[key]

        return filtered_dinos

    def get_saddles_from_cryopods(self) -> Dict[UUID, InventoryItem]:
        saddles: Dict[UUID, InventoryItem] = {}
        self.get_all_in_cryopod()
        # At this point all cryopods should be in self.parsed_cryopods
        if self.parsed_cryopods is not None:
            for cryopod in self.parsed_cryopods.values():
                if cryopod is not None and cryopod.saddle is not None and cryopod.saddle.uuid is not None:
                    saddles[cryopod.saddle.uuid] = cryopod.saddle
        return saddles

    def get_all_filtered(self, level_lower_bound: int = None, level_upper_bound: int = None, 
                         class_names: List[str] = None, 
                         traits: List[ArkDinoTrait] = None,
                         tamed: bool = None, 
                         include_cryopodded: bool = True, only_cryopodded: bool = False, 
                         stat_minimum: int = None, stats: List[ArkStat] = None) -> Dict[UUID, Dino]:
        dinos = None

        if class_names is not None:
            config = GameObjectReaderConfiguration(
                blueprint_name_filter=lambda name: name is not None and name in class_names
            )
            ArkSaveLogger.api_log(f"Getting all dinos with specified class names")
            dinos = self.get_all(config)

            # get cryopodded dinos
            if include_cryopodded:
                ArkSaveLogger.api_log(f"Also getting cryopodded dinos with specified class names")
                cryopod_dinos = self.get_all_in_cryopod()
                for key, dino in cryopod_dinos.items():
                    if dino.object.blueprint in class_names:
                        dinos[key] = dino
        else:
            ArkSaveLogger.api_log("No class names provided, getting all dinos.")
            dinos = self.get_all()

        filtered_dinos = dinos

        ArkSaveLogger.api_log(f"Filtering {len(filtered_dinos)} dinos with the following criteria:")
        if level_lower_bound is not None:
            filtered_dinos = {k: v for k, v in filtered_dinos.items() if v.stats.current_level >= level_lower_bound}
            ArkSaveLogger.api_log(f"LowerLvBound - Filtered to {len(filtered_dinos)} dinos")
        
        if level_upper_bound is not None:
            filtered_dinos = {k: v for k, v in filtered_dinos.items() if v.stats.current_level <= level_upper_bound}
            ArkSaveLogger.api_log(f"UpperLvBound - Filtered to {len(filtered_dinos)} dinos")

        if class_names is not None:
            filtered_dinos = {k: v for k, v in filtered_dinos.items() if v.object.blueprint in class_names}
            ArkSaveLogger.api_log(f"Class - Filtered to {len(filtered_dinos)} dinos")

        if traits is not None:
            filtered_dinos = {k: v for k, v in filtered_dinos.items() if any(t.trait in traits for t in v.gene_traits)}
            ArkSaveLogger.api_log(f"Traits - Filtered to {len(filtered_dinos)} dinos")

        if tamed is not None:
            if tamed:
                filtered_dinos = {k: v for k, v in filtered_dinos.items() if isinstance(v, TamedDino)}
                ArkSaveLogger.api_log(f"Tamed - Filtered to {len(filtered_dinos)} dinos")
            else:
                filtered_dinos = {k: v for k, v in filtered_dinos.items() if not isinstance(v, TamedDino)}
                ArkSaveLogger.api_log(f"Untamed - Filtered to {len(filtered_dinos)} dinos")

        if not include_cryopodded:
            filtered_dinos = {k: v for k, v in filtered_dinos.items() if not(isinstance(v, TamedDino) and v.cryopod is not None)}
            ArkSaveLogger.api_log(f"IncludeCryopodded - Filtered to {len(filtered_dinos)} dinos")

        if only_cryopodded:
            filtered_dinos = {k: v for k, v in filtered_dinos.items() if isinstance(v, TamedDino) and v.cryopod is not None}
            ArkSaveLogger.api_log(f"OnlyCryopodded - Filtered to {len(filtered_dinos)} dinos")

        if stat_minimum is not None:
            new_filtered_dinos = {}
            for key, dino in filtered_dinos.items():
                stats_above = dino.stats.get_of_at_least(stat_minimum, mutated=True)
                if len(stats_above) and (stats is None or any(s in stats_above for s in stats)):
                    new_filtered_dinos[key] = dinos[key]
            filtered_dinos = new_filtered_dinos
            ArkSaveLogger.api_log(f"StatMin - Filtered to {len(filtered_dinos)} dinos")

        return filtered_dinos
    
    def count_by_level(self, List: Dict[UUID, Dino]) -> Dict[int, int]:
        levels = {}

        for key, dino in List.items():
            level = dino.stats.current_level
            if level in levels:
                levels[level] += 1
            else:
                levels[level] = 1

        return levels
    
    def count_by_class(self, List: Dict[UUID, Dino]) -> Dict[str, int]:
        classes = {}

        for key, dino in List.items():
            short_name = dino.get_short_name()
            if short_name in classes:
                classes[short_name] += 1
            else:
                classes[short_name] = 1

        return classes
    
    def count_by_tamed(self, List: Dict[UUID, Dino]) -> Dict[bool, int]:
        tamed = {}

        for key, dino in List.items():
            is_tamed = isinstance(dino, TamedDino)
            if is_tamed in tamed:
                tamed[is_tamed] += 1
            else:
                tamed[is_tamed] = 1

        return tamed
    
    def count_by_cryopodded(self, List: Dict[UUID, Dino]) -> Dict[str, int]:
        cryopodded = {
            "all": 0,
        }

        for key, dino in List.items():
            is_cryopodded = isinstance(dino, TamedDino) and dino.cryopod is not None
            if is_cryopodded:
                short_name = dino.get_short_name()
                cryopodded["all"] += 1
                if short_name in cryopodded:
                    cryopodded[short_name] += 1
                else:
                    cryopodded[short_name] = 1

        return cryopodded
    
    def modify_dinos(self, dinos: Dict[UUID, TamedDino], new_owner: DinoOwner = None):
        for key, dino in dinos.items():
            if new_owner is not None:
                dino.owner.replace_with(new_owner, dino.binary)
                dino.update_binary()

    def tame(self, dino: Dino, owner: DinoOwner, name: Optional[str] = None,
             server_name: Optional[str] = None) -> TamedDino:
        """Make a wild dino a tame of `owner`; see `Dino.tame`. Get the owner of a
        tribe with `PlayerApi.get_as_owner(PlayerApi.OwnerType.DINO, tribe_id=...)`."""
        tamed = dino.tame(owner, name=name, server_name=server_name)
        self.parsed_dinos[tamed.uuid] = tamed
        if self.all_objects is not None and tamed.uuid in self.all_objects:
            self.all_objects[tamed.uuid] = tamed.object
        return tamed

    def generate_dino(self, blueprint: str, location: ActorTransform, level: Optional[int] = None,
                      owner: Optional[DinoOwner] = None, name: Optional[str] = None, **options) -> Dino | TamedDino:
        """Create an adult dino of `blueprint` at `location`: wild, or tamed by
        `owner` and named `name`. See `DinoFactory.generate` for the `options`
        (stat points, gender, colors, ...)."""
        dino = DinoFactory.generate(self.save, blueprint, location, level=level, owner=owner, name=name, **options)
        self.parsed_dinos[dino.uuid] = dino
        if self.all_objects is not None:
            self.all_objects[dino.uuid] = dino.object
            self.all_objects[dino.stats.uuid] = dino.stats.object
        return dino

    def create_heatmap(self, map: ArkMap, resolution: int = 100, dinos: Dict[UUID, TamedDino] = None, classes: List[str] = None, owner: DinoOwner = None, only_tamed: bool = False):
        import math
        import numpy as np

        tamed = None if not only_tamed else True
        if dinos is None:
            dinos = self.get_all_filtered(class_names=classes, tamed=tamed, include_cryopodded=False)

        heatmap = [[0 for _ in range(resolution)] for _ in range(resolution)]
        # print(f"Found {len(dinos)} dinos")

        for key, dino in dinos.items():
            if dino.location is None:
                continue

            coords: MapCoords = dino.location.as_map_coords(map)

            y = math.floor(coords.long * resolution / 100)
            x = math.floor(coords.lat * resolution / 100)

            if x < 0 or x >= resolution or y < 0 or y >= resolution:
                continue

            heatmap[x][y] += 1

        return np.array(heatmap)
    
    
    def get_best_dino_for_stat(self, classes: List[str] = None, stat: ArkStat = None, only_tamed: bool = False, only_untamed: bool = False, base_stat: bool = False, mutated_stat=False, level_upper_bound=None) -> (Dino, int, ArkStat):
        if only_tamed and only_untamed:
            raise ValueError("Cannot specify both only_tamed and only_untamed")
        
        if mutated_stat and base_stat:
            raise ValueError("Cannot specify both base_stat and base_mutated_stat")
        
        if classes is not None or level_upper_bound is not None:
            dinos = self.get_all_filtered(class_names=classes, include_cryopodded=True, level_upper_bound=level_upper_bound)
        else:
            dinos = self.get_all()

        # print(f"Found {len(dinos)} dinos")

        best_dino = None
        best_value = None
        best_stat = None
        s = stat

        for key, dino in dinos.items():
            if only_tamed and not isinstance(dino, TamedDino):
                continue
            if only_untamed and isinstance(dino, TamedDino):
                continue

            if stat is not None:
                value = dino.stats.get(stat, base_stat, mutated_stat)
            else:
                s, value = dino.stats.get_highest_stat(base_stat, mutated_stat)

            if best_value is None or value > best_value:
                best_value = value
                best_dino = dinos[key]
                best_stat = s

        return best_dino, best_value, best_stat
    
        
    def get_container_of_inventory(self, inv_uuid: UUID, include_cryopodded: bool = True, tamed_dinos: dict[UUID, TamedDino] = None) -> TamedDino:
        if tamed_dinos is None:
            tamed_dinos = self.get_all_tamed(include_cryopodded=include_cryopodded)
        for _, obj in tamed_dinos.items():
            if not isinstance(obj, TamedDino):
                continue
            obj: TamedDino = obj
            if obj.inv_uuid == inv_uuid:
                return obj

        return None
    
    def __get_all_files_from_dir_recursive(self, dir_path: Path) -> list[ImportFile]:
        out = []
        base_file = None
        for root, _, files in os.walk(dir_path):
            for file in files:
                file_path = Path(root) / Path(file)
                if file_path.name.endswith(".bin") or file_path.name.startswith("loc_"):
                    out.append(ImportFile(str(file_path)))
        return out
    
    def get_by_id(self, dino_id: DinoId, tamed: bool = True) -> Optional[Dino]:
        for dino in self.get_all(include_wild=(not tamed)).values():
            if dino.id_ == dino_id:
                return dino
        return None

    def get_tamed_by_dino_id(self, tamed: Optional[Dict[UUID, TamedDino]] = None) -> Dict[DinoId, TamedDino]:
        """Tamed dinos (cryopodded included) keyed by their DinoId.

        Use this instead of repeated get_by_id calls: each of those scans every
        dino object in the save, this scans them once. ``tamed`` reuses an
        earlier get_all_tamed(include_cryopodded=True) result.
        """
        if tamed is None:
            tamed = self.get_all_tamed(include_cryopodded=True)
        by_id: Dict[DinoId, TamedDino] = {}
        for dino in tamed.values():
            by_id.setdefault(dino.id_, dino)
        return by_id
    
    def get_childless_tamed_dinos(self, tamed: Optional[Dict[UUID, TamedDino]] = None) -> Dict[UUID, TamedDino]:
        if tamed is None:
            tamed = self.get_all_tamed(include_cryopodded=True)
        childless = {}

        all_ancestors = set()
        for key, dino in tamed.items():
            if isinstance(dino, TamedBaby):
                continue

            ancestors: List[DinoId] = dino.ancestor_ids
            for anc in ancestors:
                all_ancestors.add(anc)

        for key, dino in tamed.items():
            if dino.id_ not in all_ancestors:
                childless[key] = dino

        return childless
    
    def get_all_pedigrees(self, player_api = None, min_generations: int = 2) -> List[Pedigree]:
        tamed = self.get_all_tamed(include_cryopodded=True)
        childless = self.get_childless_tamed_dinos(tamed)
        index = PedigreeIndex(self.get_tamed_by_dino_id(tamed))

        pedigrees: List[Pedigree] = []

        for key, dino in childless.items():
            if dino.generation >= min_generations:
                ancestor_ids = dino.ancestor_ids
                short_name = dino.get_short_name()
                existing_ped = None
                for ped in pedigrees:
                    if (not ancestor_ids.isdisjoint(ped.dino_id_map) or (dino.id_ in ped.dino_id_map)) and short_name == ped.dino_type:
                        existing_ped = ped
                        # print(f"Found overlapping pedigree for {dino}, skipping creation of new pedigree")
                        break
                
                if existing_ped is None:
                    ped = Pedigree(dino, self, player_api, index)
                    pedigrees.append(ped)
                    ArkSaveLogger.api_log(f"Created new pedigree, current count: {len(pedigrees)}")
                elif not dino.id_ in existing_ped.dino_id_map:
                    existing_ped.add_new_dino(dino)

        ArkSaveLogger.api_log(f"Total pedigrees found: {len(pedigrees)}")
        return pedigrees

    def import_dino(self, path: Path, location: ActorTransform = None) -> Dino | TamedDino:
        uuid_translation_map = {}

        def replace_uuids(uuid_map: Dict[UUID, UUID], bytes_: bytes):
            for uuid in uuid_map:
                new_bytes = uuid_map[uuid].bytes            
                old_bytes = uuid.bytes
                bytes_ = bytes_.replace(old_bytes, new_bytes)
                # print(f"Replacing {uuid} with {uuid_map[uuid]}")
            return bytes_

        actor_transforms: Dict[UUID, ActorTransform] = {}
        files: List[ImportFile] = self.__get_all_files_from_dir_recursive(path)

        # assign new uuids to all
        for file in files:
            uuid_translation_map[file.uuid] = uuid4()

        # Assign new uuids to all actor transforms and add them to the database
        new_actor_transforms: bytes = bytes()
        for file in files:
            if file.type == "loc":
                new_uuid: UUID = uuid_translation_map[file.uuid]
                actor_transforms[new_uuid] = ActorTransform(from_json=Path(file.path))
                new_actor_transforms += new_uuid.bytes + actor_transforms[new_uuid].to_bytes()
                ArkSaveLogger.api_log(f"Added actor transform {new_uuid} to DB")
        self.save.add_actor_transforms(new_actor_transforms)
        # Update actor transforms in save context
        self.save.read_actor_locations()

        # get all inventory items and add them to DB
        for file in files:
            if file.type == "itm":
                new_uuid = uuid_translation_map[file.uuid]
                parser = file.parser_for(self.save)
                parser.byte_buffer = replace_uuids(uuid_translation_map, parser.byte_buffer)
                self.save.add_obj_to_db(new_uuid, parser.byte_buffer)
                item = InventoryItem(uuid=new_uuid, save=self.save)
                item.reidentify(new_uuid)
                ArkSaveLogger.api_log(f"Added inventory item {item.uuid} to DB")

        # Get inventory and add to DB
        inventory = None
        for file in files:
            if file.type == "inv":
                new_uuid = uuid_translation_map[file.uuid]
                parser = file.parser_for(self.save)
                parser.byte_buffer = replace_uuids(uuid_translation_map, parser.byte_buffer)
                self.save.add_obj_to_db(new_uuid, parser.byte_buffer)
                inventory = Inventory(uuid=new_uuid, save=self.save)
                inventory.reidentify(new_uuid)
                ArkSaveLogger.api_log(f"Added inventory {inventory.uuid} to DB")

        # Get status and add to DB
        for file in files:
            if file.type == "status":
                new_uuid = uuid_translation_map[file.uuid]
                parser = file.parser_for(self.save)
                parser.byte_buffer = replace_uuids(uuid_translation_map, parser.byte_buffer)
                self.save.add_obj_to_db(new_uuid, parser.byte_buffer)
                stats = DinoStats(uuid=new_uuid, save=self.save)
                stats.reidentify(new_uuid)
                ArkSaveLogger.api_log(f"Added dino stats {stats.uuid} to DB")

        # Get AI controller and add to DB
        for file in files:
            if file.type == "ai":
                new_uuid = uuid_translation_map[file.uuid]
                parser = file.parser_for(self.save)
                parser.byte_buffer = replace_uuids(uuid_translation_map, parser.byte_buffer)
                self.save.add_obj_to_db(new_uuid, parser.byte_buffer)
                ai_controller = DinoAiController(uuid=new_uuid, save=self.save)
                ai_controller.reidentify(new_uuid)
                ArkSaveLogger.api_log(f"Added AI controller {ai_controller.uuid} to DB")

        # Get dino and add to DB
        for file in files:
            if file.type == "obj":
                new_uuid = uuid_translation_map[file.uuid]
                parser = file.parser_for(self.save)
                parser.byte_buffer = replace_uuids(uuid_translation_map, parser.byte_buffer)
                self.save.add_obj_to_db(new_uuid, parser.byte_buffer)
                dino = Dino(uuid=new_uuid, save=self.save)
                dino.reidentify(new_uuid)
                ArkSaveLogger.api_log(f"Added dino {dino.uuid} to DB")

                if location is not None:
                    dino.set_location(location)

                ArkSaveLogger.api_log(f"Replacing name \"{dino.stats.object.names[1]}\" with \"{dino.object.names[0]}\"")
                dino.stats.replace_name_at_index_with(1, dino.object.names[0])
                dino.stats.update_binary()
                
                if inventory is not None:
                    ArkSaveLogger.api_log(f"Replacing inventory name \"{inventory.object.names[1]}\" with \"{dino.object.names[0]}\"")
                    inventory.replace_name_at_index_with(1, dino.object.names[0])
                    inventory.update_binary()
                    dino: TamedDino = TamedDino(uuid=new_uuid, save=self.save)
                    return dino

                return dino

        raise ValueError("No dino object found in the provided files. Please ensure the directory contains valid dino files.")

    def cryopod_dino(self, dino: TamedDino, inventory: Inventory = None, remove_from_world: bool = True,
                     discard_inventory: bool = False) -> Cryopod:
        """Put a dino from the world into a new cryopod, optionally straight into
        `inventory`; see `Cryopod.from_dino`."""
        cryopod = Cryopod.from_dino(dino, inventory, remove_from_world=remove_from_world,
                                    discard_inventory=discard_inventory)
        if remove_from_world:
            self.parsed_dinos.pop(dino.uuid, None)
        self._collect_parsed_cryopod(cryopod, cryopod.uuid, {}, include_babies=True)
        return cryopod

    def export_as_cryopod(self, dino: TamedDino, path: Path, discard_inventory: bool = False):
        """Store `dino` as a cryopod in `path`, to be read back with `import_cryopod`.

        A dino already in a cryopod is exported with it; a dino in the world is
        packed into a cryopod for the export and stays in the world. Its inventory
        can't come along, so a dino carrying items is refused unless
        `discard_inventory` is set.
        """
        if dino.cryopod is not None:
            dino.cryopod.store_binary(path)
            return
        cryopod = Cryopod.from_dino(dino, remove_from_world=False, discard_inventory=discard_inventory)
        try:
            cryopod.store_binary(path)
        finally:
            self.save.remove_obj_from_db(cryopod.uuid)

    def import_cryopod(self, path: Path, inventory: Inventory = None, new_dino_id: bool = True) -> Cryopod:
        """Import a cryopod stored with `export_as_cryopod` (or `Cryopod.store_binary`).

        `path` is the exported .bin file or a directory holding exactly one. The
        cryopod gets a new UUID and item id, and -- like a dino brought in with
        `import_dino`, unless `new_dino_id` is False -- its dino a new identity
        (`Cryopod.reidentify_dino`), so importing it twice doesn't give two dinos
        one. With `inventory` it is placed in it.
        """
        path = Path(path)
        files = [ImportFile(str(path))] if path.is_file() else \
            [f for f in self.__get_all_files_from_dir_recursive(path) if f.type == "cryo"]
        if len(files) != 1:
            raise ValueError(f"Expected one exported cryopod in {path}, found {len(files)}")
        file = files[0]

        new_uuid = uuid4()
        parser = file.parser_for(self.save)
        parser.byte_buffer = parser.byte_buffer.replace(file.uuid.bytes, new_uuid.bytes)
        self.save.add_obj_to_db(new_uuid, parser.byte_buffer)
        try:
            InventoryItem(new_uuid, self.save).reidentify(new_uuid)
            cryopod = Cryopod(new_uuid, self.save)
            if new_dino_id:
                cryopod.reidentify_dino()
        except Exception:
            self.save.remove_obj_from_db(new_uuid)
            raise

        if inventory is not None:
            inventory.add_item(new_uuid)
            cryopod = Cryopod(new_uuid, self.save)
        self._collect_parsed_cryopod(cryopod, cryopod.uuid, {}, include_babies=True)
        return cryopod

    def import_dino_as_cryopod(self, path: Path, inventory: Inventory = None, discard_inventory: bool = False) -> Cryopod:
        """Import a dino exported from the world (`TamedDino.store_binary`) directly
        into a new cryopod, optionally placed in `inventory`.

        A cryopod can't hold the dino's inventory, so an export that includes items
        is refused unless `discard_inventory` is set.
        """
        if not discard_inventory and any(f.type == "itm" for f in self.__get_all_files_from_dir_recursive(path)):
            raise ValueError(f"The dino exported in {path} carries items, which a cryopod cannot hold; "
                             "pass discard_inventory=True to import it without them")
        dino = self.import_dino(path)
        if not isinstance(dino, TamedDino):
            dino = TamedDino(dino.uuid, save=self.save)
        return self.cryopod_dino(dino, inventory, remove_from_world=True, discard_inventory=True)

    def release_from_cryopod(self, cryopod: Cryopod, location: ActorTransform, discard_saddle: bool = False) -> TamedDino:
        """Take the dino out of `cryopod` into the world at `location`; the cryopod
        is deleted. See `Cryopod.release_dino`."""
        dino = cryopod.release_dino(location, discard_saddle=discard_saddle)
        self.parsed_cryopods.pop(cryopod.uuid, None)
        if cryopod.dino is not None:
            self.parsed_dinos.pop(cryopod.dino.uuid, None)
        self.parsed_dinos[dino.uuid] = dino
        return dino

    def import_cryopod_to_world(self, path: Path, location: ActorTransform, new_dino_id: bool = True,
                                discard_saddle: bool = False) -> TamedDino:
        """Import a cryopod export (see `import_cryopod`) and release its dino into
        the world at `location`, leaving no cryopod behind."""
        cryopod = self.import_cryopod(path, new_dino_id=new_dino_id)
        try:
            return self.release_from_cryopod(cryopod, location, discard_saddle=discard_saddle)
        except Exception:
            if self.save.is_in_db(cryopod.uuid):
                self.save.remove_obj_from_db(cryopod.uuid)
            self.parsed_cryopods.pop(cryopod.uuid, None)
            raise
