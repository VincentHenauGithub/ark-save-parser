"""Generating dinos into a save from their blueprint class.

A dino in the world is two save objects: the dino itself and its status
component (levels and current stat values). A wild dino has nothing else -- no
AI controller or inventory is saved for it -- and a tamed one gets those from
the game, the way a dino released from a cryopod does.

Unlike items, a dino is not stamped from a binary template: its few properties
are written directly, in the order and encoding the game uses for wild dinos.
What can't be derived from the blueprint is the status component, whose class
and object name are particular to each species (`DinoSpecies`); those, the team
wild dinos of the species are in and the taming affinity they require are
looked up in a table taken from real saves (`assets/dino_species.json`, written
by `wip/templates/extract_dino_species.py`).
"""
import json
import random
import struct
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files
from typing import Dict, List, Mapping, Optional, Sequence, Tuple, TYPE_CHECKING
from uuid import UUID, uuid4

from arkparse.enums import ArkStat
from arkparse.parsing._property_writer import PropertyWriter
from arkparse.parsing.struct.actor_transform import ActorTransform

from .dino import Dino
from .dino_id import DinoId

if TYPE_CHECKING:
    from arkparse import AsaSave
    from arkparse.object_model.misc.dino_owner import DinoOwner
    from .tamed_dino import TamedDino

# The stats the game spreads a wild dino's levels over (no wild dino in the
# test saves has points in any other).
WILD_LEVELED_STATS = (ArkStat.HEALTH, ArkStat.STAMINA, ArkStat.OXYGEN, ArkStat.FOOD,
                      ArkStat.WEIGHT, ArkStat.MELEE_DAMAGE)
# Stats a generated dino starts full on. Their maximum depends on the species'
# base stats, which arkparse doesn't have, so a value far above any maximum is
# written and the game caps it (as `DinoStats.heal` does).
FULL_STATS = (ArkStat.HEALTH, ArkStat.STAMINA, ArkStat.OXYGEN, ArkStat.FOOD)
FULL_VALUE = 1e21
MAX_POINTS_PER_STAT = 255

_NAME_HAS_INDEX = 0x01
_BOOL_TRUE = 0x10
_STRUCT_FLAGS = 0x08


@dataclass(frozen=True)
class DinoSpecies:
    """What generating a dino of a species needs beyond its blueprint."""
    status_component: str
    status_component_name: str
    wild_team: Optional[int] = None
    # (base, per level): the affinity a wild dino of level L needs to be tamed
    # is base + per_level * (L - 1).
    tame_affinity: Optional[Tuple[float, float]] = None
    # The class of the inventory a tame of it has; None: not known (or none, like a raft).
    inventory: Optional[str] = None

    @staticmethod
    def of(dino: Dino) -> "DinoSpecies":
        """The species of an existing dino, for species the table doesn't know."""
        if dino.stats is None or dino.stats.object is None:
            raise ValueError(f"{dino} has no status component")
        status = dino.stats.object
        wild_team = None if dino.object.has_property("TamingTeamID") \
            else dino.object.get_property_value("TargetingTeam")
        inventory = getattr(dino, "inv_uuid", None)         # a cryopod keeps the reference, not the inventory
        known = inventory is not None and dino.save is not None and dino.save.is_in_db(inventory)
        return DinoSpecies(status.blueprint, status.names[0], wild_team,
                           inventory=dino.save.get_class_of_uuid(inventory) if known else None)

    def required_tame_affinity(self, level: int) -> Optional[float]:
        if self.tame_affinity is None:
            return None
        base, per_level = self.tame_affinity
        return base + per_level * (level - 1)


@lru_cache(maxsize=1)
def _species_table() -> Dict[str, DinoSpecies]:
    table = json.loads((files("arkparse.assets") / "dino_species.json").read_text())
    return {blueprint: DinoSpecies(entry["status_component"], entry["status_component_name"],
                                   entry.get("wild_team"),
                                   tuple(entry["tame_affinity"]) if "tame_affinity" in entry else None,
                                   entry.get("inventory"))
            for blueprint, entry in table.items()}


def species_of(blueprint: str) -> Optional[DinoSpecies]:
    """The species data known for `blueprint`, or None."""
    return _species_table().get(blueprint)


def known_blueprints() -> List[str]:
    """Every dino blueprint `generate` knows the species of."""
    return sorted(_species_table())


def wild_stat_points(level: int, rng: Optional[random.Random] = None) -> Dict[ArkStat, int]:
    """Spread the level-ups of a wild dino of `level` over `WILD_LEVELED_STATS` at random."""
    if level < 1:
        raise ValueError(f"A dino's level is at least 1, not {level}")
    if level - 1 > MAX_POINTS_PER_STAT * len(WILD_LEVELED_STATS):
        raise ValueError(f"Level {level} is more than the wild stats can hold")
    rng = rng or random
    points = dict.fromkeys(WILD_LEVELED_STATS, 0)
    for _ in range(level - 1):
        stat = rng.choice([s for s in WILD_LEVELED_STATS if points[s] < MAX_POINTS_PER_STAT])
        points[stat] += 1
    return points


def _property(writer: PropertyWriter, name: str, type_chain: Tuple[str, ...], payload: bytes,
              index: int = 0, flags: int = 0) -> bytes:
    """A property; one at a non-zero array index carries that index after its flags."""
    if not index:
        return writer.property(name, type_chain, payload, flags)
    return writer.name(name) + writer.type_chain(*type_chain) \
        + struct.pack("<IBi", len(payload), flags | _NAME_HAS_INDEX, index) + payload


def _reference(uuid: UUID) -> bytes:
    from arkparse.parsing.struct.object_reference import ObjectReference
    return struct.pack("<h", ObjectReference.TYPE_UUID) + uuid.bytes


def _closing(writer: PropertyWriter, own_uuid: UUID, flag: int) -> bytes:
    # After the properties: None, then [1][the object's own UUID][flag].
    return writer.none() + struct.pack("<I", 1) + own_uuid.bytes + struct.pack("<I", flag)


def build_wild_dino(save: "AsaSave", blueprint: str, species: DinoSpecies, dino_uuid: UUID,
                    status_uuid: UUID, location: ActorTransform, stat_points: Mapping[ArkStat, int],
                    is_female: bool, colors: Sequence[int], dino_id: DinoId,
                    tamed_points: Optional[Mapping[ArkStat, int]] = None) -> Tuple[bytes, bytes]:
    """The save objects of a wild adult dino: (dino binary, status component binary).

    The dino carries what the game writes on every wild dino, minus the
    bookkeeping of the spawn zone and herd it would have been spawned by;
    its status component the level-ups and full current stats (`FULL_STATS`).
    """
    from arkparse.object_model.cryopods.embedded_writer import (
        WORLD_DINO_FLAGS, WORLD_STATUS_FLAGS, _world_header, save_name_writer, world_actor_name)

    context = save.save_context
    names = save_name_writer(save)
    game_time = context.game_time
    level = 1 + sum(stat_points.values())

    def double(name: str, value: float) -> bytes:
        return _property(names, name, ("DoubleProperty",), struct.pack("<d", value))

    def boolean(name: str) -> bytes:
        return _property(names, name, ("BoolProperty",), b"", flags=_BOOL_TRUE)

    def integer(name: str, value: int) -> bytes:
        return _property(names, name, ("IntProperty",), struct.pack("<i", value))

    dino = double("LastTameConsumedFoodTime", game_time) + double("LastEggSpawnChanceTime", game_time)
    affinity = species.required_tame_affinity(level)
    if affinity is not None:
        dino += _property(names, "RequiredTameAffinity", ("FloatProperty",), struct.pack("<f", affinity))
    dino += _property(names, "DinoID1", ("UInt32Property",), struct.pack("<I", dino_id.id1))
    dino += _property(names, "DinoID2", ("UInt32Property",), struct.pack("<I", dino_id.id2))
    # The game leaves out zeros, the default, for indexed values.
    dino += b"".join(_property(names, "ColorSetIndices", ("ByteProperty",), bytes([color]), index=region)
                     for region, color in enumerate(colors) if color)
    if is_female:
        dino += boolean("bIsFemale")
    dino += boolean("bServerInitializedDino")
    dino += _property(names, "SavedBaseWorldLocation", ("StructProperty", "Vector", "/Script/CoreUObject"),
                      struct.pack("<3d", location.x, location.y, location.z), flags=_STRUCT_FLAGS)
    dino += _property(names, "MyCharacterStatusComponent", ("ObjectProperty",), _reference(status_uuid))
    dino += double("LastTimeUpdatedCharacterStatusComponent", game_time) + double("OriginalCreationTime", game_time)
    if species.wild_team is not None:
        dino += integer("TargetingTeam", species.wild_team)

    status = b"".join(_property(names, "NumberOfLevelUpPointsApplied", ("ByteProperty",), bytes([points]),
                                index=stat.value)
                      for stat, points in sorted(stat_points.items(), key=lambda s: s[0].value) if points)
    tamed_points = {stat: points for stat, points in (tamed_points or {}).items() if points}
    status += b"".join(_property(names, "NumberOfLevelUpPointsAppliedTamed", ("ByteProperty",), bytes([points]),
                                index=stat.value)
                      for stat, points in sorted(tamed_points.items(), key=lambda s: s[0].value))
    status += boolean("bServerFirstInitialized") + integer("BaseCharacterLevel", level)
    if tamed_points:
        status += _property(names, "ExtraCharacterLevel", ("UInt16Property",),
                            struct.pack("<H", sum(tamed_points.values())))
    status += b"".join(_property(names, "CurrentStatusValues", ("FloatProperty",), struct.pack("<f", FULL_VALUE),
                                 index=stat.value) for stat in FULL_STATS)

    actor_name = world_actor_name(blueprint)
    dino_binary = _world_header(blueprint, [actor_name], WORLD_DINO_FLAGS, names, context) \
        + dino + _closing(names, dino_uuid, 1)
    status_binary = _world_header(species.status_component, [species.status_component_name, actor_name],
                                  WORLD_STATUS_FLAGS, names, context) + status + _closing(names, status_uuid, 0)
    return dino_binary, status_binary


def add_inventory(dino: "TamedDino", class_: Optional[str] = None) -> UUID:
    """Write an empty inventory for a tamed dino without one; its uuid. See `TamedDino.create_inventory`."""
    from arkparse.object_model.cryopods.embedded_writer import (
        WORLD_STATUS_FLAGS, _world_header, save_name_writer, world_actor_name)

    if class_ is None:
        species = species_of(dino.object.blueprint)
        class_ = species.inventory if species is not None else None
    if class_ is None:
        raise ValueError(f"The inventory class of {dino.object.blueprint} is not known")
    save, uuid = dino.save, uuid4()
    names = save_name_writer(save)
    save.add_obj_to_db(uuid, _world_header(class_, [world_actor_name(class_), dino.object.names[0]],
                                           WORLD_STATUS_FLAGS, names, save.save_context)
                       + _property(names, "bInitializedMe", ("BoolProperty",), b"", flags=_BOOL_TRUE)
                       + _property(names, "LastInventoryRefreshTime", ("DoubleProperty",),
                                   struct.pack("<d", save.save_context.game_time))
                       + _closing(names, uuid, 0))
    dino.set_properties(MyInventoryComponent=("ObjectProperty", _reference(uuid)))
    return uuid


def generate(save: "AsaSave", blueprint: str, location: ActorTransform, level: Optional[int] = None,
             stat_points: Optional[Mapping[ArkStat, int]] = None, is_female: Optional[bool] = None,
             colors: Optional[Sequence[int]] = None, owner: Optional["DinoOwner"] = None,
             name: Optional[str] = None, server_name: Optional[str] = None,
             species: Optional[DinoSpecies] = None,
             tamed_points: Optional[Mapping[ArkStat, int]] = None) -> "Dino | TamedDino":
    """Create an adult dino of `blueprint` at `location` in `save` and return it.

    The dino is wild unless `owner` is given, in which case it is tamed by them
    straight away (see `Dino.tame`, which `name` and `server_name` go to).

    Its level is `level`, spread over the stats a wild dino levels at random,
    or exactly the level-ups in `stat_points` (level 1 plus their sum); pass
    one or the other. Without either it is level 1. `is_female` is random
    unless given; `colors` are up to six color ids, one per color region (0
    leaves a region at the species' default). The dino starts with full
    health, stamina, oxygen and food.

    `tamed_points` are level-ups spent after taming (a tamed dino only, so an
    `owner` is needed); they add to its level as the game's ExtraCharacterLevel.

    `species` is only needed for a blueprint `known_blueprints` doesn't list;
    `DinoSpecies.of` takes it from an existing dino of that species.
    """
    if save.save_context.uses_legacy_object_format():
        raise NotImplementedError(f"Generating dinos needs a save of version 14 or newer "
                                  f"(this save is version {save.save_context.save_version})")
    species = species or species_of(blueprint)
    if species is None:
        raise ValueError(f"The status component of {blueprint} is not known; pass "
                         f"species=DinoSpecies.of(dino) with an existing dino of that species")
    if name and owner is None:
        raise ValueError("Only a tamed dino can be named; pass an owner too")
    if colors is not None and (len(colors) > 6 or any(not 0 <= c <= 255 for c in colors)):
        raise ValueError(f"Expected up to six color ids from 0 to 255, got {list(colors)}")

    if stat_points is None:
        stat_points = wild_stat_points(1 if level is None else level)
    else:
        stat_points = {stat: points for stat, points in stat_points.items() if points}
        if any(not 0 <= p <= MAX_POINTS_PER_STAT for p in stat_points.values()):
            raise ValueError(f"Stat points go from 0 to {MAX_POINTS_PER_STAT}")
        if level is not None and level != 1 + sum(stat_points.values()):
            raise ValueError(f"Level {level} doesn't match the {sum(stat_points.values())} stat points given")

    if tamed_points:
        if owner is None:
            raise ValueError("Only a tamed dino has tamed points; pass an owner too")
        if any(not 0 <= p <= MAX_POINTS_PER_STAT for p in tamed_points.values()):
            raise ValueError(f"Stat points go from 0 to {MAX_POINTS_PER_STAT}")

    dino_uuid, status_uuid = uuid4(), uuid4()
    dino_binary, status_binary = build_wild_dino(
        save, blueprint, species, dino_uuid, status_uuid, location, stat_points,
        random.random() < 0.5 if is_female is None else is_female, colors or (), DinoId.generate(), tamed_points)

    # The transform goes in first: an object is read (and kept) as it is added.
    save.add_actor_transforms(dino_uuid.bytes + location.to_bytes())
    save.read_actor_locations()
    save.add_obj_to_db(status_uuid, status_binary)
    save.add_obj_to_db(dino_uuid, dino_binary)

    dino = Dino(dino_uuid, save=save)
    if owner is not None:
        return dino.tame(owner, name=name, server_name=server_name)
    return dino


class DinoFactory:
    """Generate dinos from their blueprint class, the way `ItemFactory` does items::

        rex = DinoFactory.generate(save, Classes.dinos.rex, location, level=150)
        tame = DinoFactory.generate(save, Classes.dinos.rex, location, level=150,
                                    owner=DinoOwner.from_profile(tribe, player), name="Rexy")
    """

    generate = staticmethod(generate)
    species_of = staticmethod(species_of)
    known_blueprints = staticmethod(known_blueprints)
    wild_stat_points = staticmethod(wild_stat_points)
