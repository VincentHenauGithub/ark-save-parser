"""Packing a world dino into the data a cryopod carries.

A cryopod keeps its dino as a small archive in the first byte array of its
CustomItemData: the dino and its status component, each with its own header,
property block and a name table local to the archive (see
`EmbeddedCryopodData.__unembed__` for the reading side). The property blocks are
laid out like the ones in the save, so a world dino is packed by copying its
properties and re-pointing every name at the local table. What differs:

* references to other objects: the dino points at its status component by
  index in the archive instead of by UUID, and nothing else can be referred to;
* the properties the game leaves out of a cryopod (`DINO_PROPERTIES_LEFT_OUT`);
* the mating timer, which a cryopod keeps in UTC (`UTC_TIMERS`).

Next to the archive the CustomItemData carries what the cryopod's tooltip shows
(`build_cryopod_data`). All of this mirrors what is found in cryopods the game
wrote; whether the game accepts the result has to be confirmed in game.
"""
import struct
import time
import random
from contextlib import contextmanager
from dataclasses import fields, is_dataclass
from typing import Dict, Iterator, List, Optional, TYPE_CHECKING
from uuid import UUID

from arkparse.logging import ArkSaveLogger
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.parsing import ArkBinaryParser
from arkparse.parsing._property_writer import PropertyWriter
from arkparse.parsing.ark_property import ArkProperty
from arkparse.parsing.struct.ark_custom_item_data import ArkByteArray, ArkCustomItemData
from arkparse.parsing.struct.ark_key_value_pair import ArkKeyValuePair
from arkparse.parsing.struct.object_reference import ObjectReference

if TYPE_CHECKING:
    from arkparse import AsaSave
    from arkparse.object_model.dinos.tamed_dino import TamedDino

# FileVersionUE4 / FileVersionUE5 heading every embedded archive (saves 14 to 16).
ARCHIVE_VERSION = (522, 1013)
LOCAL_NAME_FLAG = 0x10000000

# Properties world dinos carry that the game does not write into a cryopod: none
# of ~3000 cryopodded dinos in the test saves has any of them, while (apart from
# the transient states at the end) each is on dozens to all of the world dinos.
# They are references to other actors, the dino's base and stasis bookkeeping,
# timers restarted on release, pregnancy and the mating/wandering toggles.
DINO_PROPERTIES_LEFT_OUT = frozenset({
    "Instigator", "Owner", "MyInventoryComponent", "MyAIData", "MyDockingBay",
    "SaddleStructures", "LadderStructures",
    "SavedBaseWorldLocation", "CharacterSavedDynamicBaseRelativeRotation",
    "bHadStaticBase", "bHadStaticMapActorBase", "bSavedWhenStasised",
    "LastEnterStasisTime", "LastInAllyRangeSerialized", "OriginalCreationTime",
    "LastTimeUpdatedCharacterStatusComponent", "LastUpdatedBabyAgeAtTime",
    "LastUpdatedGestationAtTime", "LastUpdatedMatingAtTime", "LastEggSpawnChanceTime",
    "LastTameConsumedFoodTime", "TamingLastFoodConsumptionTime", "TamedAtTime",
    "SavedLastValidTameVersion", "OriginalNPCVolumeName", "TamerString",
    "BabyCuddleFood", "BabyCuddleType", "BabyNextCuddleTime", "BabyCuddleWalkStartingLocation",
    "BabyGestationProgress", "GestationEggColorSetIndices", "GestationEggNumberOfLevelUpPointsApplied",
    "GestationEggNumberOfMutationsApplied", "GestationEggRandomMutationsFemale",
    "GestationEggRandomMutationsMale", "GestationEggTamedIneffectivenessModifier",
    "GestationGenderOverride", "NextBabyDinoAncestors", "NextBabyDinoAncestorsMale",
    "bEnableTamedMating", "bEnableTamedWandering", "bIgnoreAllWhistles",
    "bBabyInitiallyUnclaimed", "bCheatForceTameRide", "FollowStoppingDistance", "CollectionSetting",
    # Transient states that make no sense for a dino coming out of a cryopod.
    "bIsFlying", "bIsLatched", "LatchingDirection", "LatchingSurfaceNormal", "TargetLatchingLoc",
    "DockingBayLocation",
})
STATUS_PROPERTIES_LEFT_OUT = frozenset({
    "MaxTamingEffectivenessBaseLevelMultiplier", "StatusValueModifiers",
})
# Timers a cryopod keeps in UTC rather than game time (every cryopodded dino has
# them in UTC, every world dino in game time); all other timers stay as they are.
UTC_TIMERS = ("NextAllowedMatingTime",)

# The package each map's PersistentLevel lives in, as cryopods record it. Only
# informational to the game (cryopods move between maps), so unknown maps get a
# path of the usual shape.
MAP_PACKAGES = {
    "TheIsland_WP": "/Game/Maps/TheIslandSubMaps/TheIsland_WP",
    "ScorchedEarth_WP": "/Game/Maps/ScorchedEarth/ScorchedEarth_WP",
    "Aberration_WP": "/Game/Maps/Aberration/Aberration_WP",
    "Extinction_WP": "/Game/Maps/Extinction/Extinction_WP",
    "Genesis_WP": "/Game/Maps/Genesis/Genesis_WP",
    "LostColony_WP": "/Game/Maps/LostColony/LostColony_WP",
    "TheCenter_WP": "/Game/Mods/TheCenter/TheCenter_WP",
    "Ragnarok_WP": "/Game/Mods/Ragnarok/Ragnarok_WP",
    "Valguero_WP": "/Game/Mods/Valguero/Valguero_WP",
    "Astraeos_WP": "/Game/Mods/Astraeos/Astraeos_WP",
    "DeimosMap_WP": "/DeimosMap/DeimosMap_WP",
}


def map_package(map_name: str) -> str:
    return MAP_PACKAGES.get(map_name, f"/Game/Maps/{map_name.removesuffix('_WP')}/{map_name}")


@contextmanager
def recorded_name_positions(parser: ArkBinaryParser) -> Iterator[List[int]]:
    """Collect the position of every name `parser` reads (peeks excluded).

    Every name in a property block goes through `read_name`, so this finds them
    exactly -- unlike scanning the bytes for known name ids, which can also match
    inside raw data such as a cryopod's compressed dino.
    """
    positions: List[int] = []
    original = parser.read_name

    def read_name(default=None, is_peek=False):
        if not is_peek:
            positions.append(parser.position)
        return original(default=default, is_peek=is_peek)

    parser.read_name = read_name
    try:
        yield positions
    finally:
        del parser.read_name


def parse_with_name_positions(binary: bytes, uuid: UUID, blueprint: str, save_context) -> tuple[ArkGameObject, List[int]]:
    parser = ArkBinaryParser(bytes(binary), save_context)
    with recorded_name_positions(parser) as positions:
        obj = ArkGameObject(uuid=uuid, blueprint=blueprint, binary_reader=parser)
    return obj, positions


def save_name_writer(save: "AsaSave") -> PropertyWriter:
    """A writer whose names are ids in `save`'s name table, adding any it lacks."""
    ids = {name: name_id for name_id, name in save.save_context.names.items()}

    def encode(name: str) -> int:
        if name not in ids:
            save.add_name_to_name_table(name)
            ids[name] = save.save_context.get_name_id(name)
        return ids[name]

    return PropertyWriter(encode)


def replace_custom_item_data(binary: bytearray, prop: ArkProperty, element: bytes) -> bytearray:
    """Swap the single element of a CustomItemDatas array (`prop`, read from
    `binary`) for `element`, keeping the array's header."""
    start, old = prop.name_position, binary[prop.name_position:prop.name_position + len(prop.bytes)]
    # Header: name, ArrayProperty, StructProperty, CustomItemData and /Script/ShooterGame
    # with their child counts (56 bytes), then size, flags and element count.
    if len(prop.value) != 1 or int.from_bytes(old[61:65], "little") != 1:
        raise ValueError("Expected a CustomItemDatas array with a single element")
    new = old[:56] + struct.pack("<I", 4 + len(element)) + old[60:65] + element
    binary[start:start + len(old)] = new
    return binary


def _contains_reference(value) -> bool:
    if isinstance(value, ObjectReference):
        return True
    if isinstance(value, ArkProperty):
        return _contains_reference(value.value)
    if isinstance(value, (list, tuple)):
        return any(_contains_reference(v) for v in value)
    if isinstance(value, dict):
        return any(_contains_reference(k) or _contains_reference(v) for k, v in value.items())
    if is_dataclass(value) and not isinstance(value, type):
        return any(_contains_reference(getattr(value, f.name, None)) for f in fields(value))
    return False


class _LocalNames:
    """The name table of one embedded archive."""

    def __init__(self):
        self.names: List[str] = []
        self._ids: Dict[str, int] = {}

    def id_of(self, name: str) -> int:
        if name not in self._ids:
            self._ids[name] = LOCAL_NAME_FLAG | len(self.names)
            self.names.append(name)
        return self._ids[name]

    def to_bytes(self) -> bytes:
        return struct.pack("<I", len(self.names)) + b"".join(PropertyWriter.string(n) for n in self.names)


class _ObjectBlock:
    def __init__(self, header_uuid: UUID, blueprint: str, names: List[str], transform: Optional[bytes], properties: bytes):
        self.header_uuid = header_uuid
        self.blueprint = blueprint
        self.names = names
        self.transform = transform
        self.properties = properties

    def header(self, properties_offset: int) -> bytes:
        out = self.header_uuid.bytes + PropertyWriter.string(self.blueprint) + struct.pack("<I", 0)
        out += struct.pack("<I", len(self.names)) + b"".join(PropertyWriter.string(n) for n in self.names)
        out += struct.pack("<iHH", 0, 0, 0)
        if self.transform is not None:
            out += struct.pack("<I", 1) + self.transform
        else:
            out += struct.pack("<I", 0)
        return out + struct.pack("<II", properties_offset, 0)


def _reencode_properties(obj: ArkGameObject, binary: bytes, name_positions: List[int], save_context,
                         local: _LocalNames, left_out: frozenset, reference_indices: Dict[str, int],
                         utc_offset: Optional[float] = None) -> bytes:
    """`obj`'s property block, its names re-pointed at `local`, and with the
    `UTC_TIMERS` moved from game time to UTC by adding `utc_offset`."""

    def reencode_names(start: int, chunk: bytearray):
        for position in name_positions:
            if start <= position < start + len(chunk) - 3:
                name_id = int.from_bytes(chunk[position - start:position - start + 4], "little")
                name = save_context.get_name(name_id)
                if name is None:
                    raise ValueError(f"Name id {name_id:#x} at {position} of {obj.uuid} is not in the save's name table")
                chunk[position - start:position - start + 4] = local.id_of(name).to_bytes(4, "little")

    out = bytearray(b"\x00")
    end = obj.properties[0].name_position if obj.properties else None
    for prop in obj.properties:
        start = prop.name_position
        end = start + len(prop.bytes)
        if prop.name in left_out:
            continue
        chunk = bytearray(binary[start:end])

        if prop.type == "Object":
            ref: ObjectReference = prop.value
            index = reference_indices.get(str(ref.value)) if ref.type == ObjectReference.TYPE_UUID else None
            if index is None:
                ArkSaveLogger.warning_log(f"Leaving {prop.name} out of the cryopod: it refers to {ref.value}, outside the cryopod")
                continue
            header = chunk[:prop.value_position - start]
            # Size of the value sits right after the (single-name) type.
            header[20:24] = (8).to_bytes(4, "little")
            chunk = header + struct.pack("<ii", 0, index)
        elif _contains_reference(prop.value):
            ArkSaveLogger.warning_log(f"Leaving {prop.name} out of the cryopod: it holds references to other objects")
            continue
        elif utc_offset is not None and prop.name in UTC_TIMERS and prop.type == "Double":
            chunk[-8:] = struct.pack("<d", prop.value + utc_offset)

        reencode_names(start, chunk)
        out += chunk

    if utc_offset is not None:
        # The game writes these even at their default (0, so the offset itself).
        writer = PropertyWriter(local.id_of)
        present = {prop.name for prop in obj.properties}
        for name in UTC_TIMERS:
            if name not in present:
                out += writer.property(name, ("DoubleProperty",), struct.pack("<d", utc_offset))

    # What follows the properties is a None, then [1][the object's own UUID][flag].
    out += struct.pack("<II", local.id_of("None"), 0) + binary[end + 8:]
    return bytes(out)


def build_embedded_dino(dino: "TamedDino", utc_offset: float) -> bytes:
    """The deflated archive a cryopod holding `dino` carries (byte array 0).

    `utc_offset` is UTC minus game time at the moment of cryoing.
    """
    save = dino.save
    context = save.save_context
    status = dino.stats

    dino_binary = save.get_parser_for_game_object(dino.object.uuid).byte_buffer
    status_binary = save.get_parser_for_game_object(status.object.uuid).byte_buffer
    dino_obj, dino_names = parse_with_name_positions(dino_binary, dino.object.uuid, dino.object.blueprint, context)
    status_obj, status_names = parse_with_name_positions(status_binary, status.object.uuid, status.object.blueprint, context)

    local = _LocalNames()
    references = {str(dino.object.uuid): 0, str(status.object.uuid): 1}
    dino_props = _reencode_properties(dino_obj, dino_binary, dino_names, context, local,
                                      DINO_PROPERTIES_LEFT_OUT, references, utc_offset)
    status_props = _reencode_properties(status_obj, status_binary, status_names, context, local,
                                        STATUS_PROPERTIES_LEFT_OUT, references)

    outer = ["PersistentLevel", context.map_name, map_package(context.map_name)]
    location = save.get_actor_transform(dino.object.uuid)
    transform = struct.pack("<6f", location.x, location.y, location.z, location.pitch, location.yaw, location.roll) \
        if location is not None else bytes(24)

    # Both headers carry the dino's UUID; each object's own UUID follows its properties.
    blocks = [
        _ObjectBlock(dino.object.uuid, dino.object.blueprint, [dino_obj.names[0], *outer], transform, dino_props),
        _ObjectBlock(dino.object.uuid, status.object.blueprint, [status_obj.names[0], dino_obj.names[0], *outer], None, status_props),
    ]

    head = struct.pack("<III", *ARCHIVE_VERSION, len(blocks))
    headers_size = sum(len(b.header(0)) for b in blocks)
    offset = len(head) + headers_size
    offsets = []
    for block in blocks:
        offsets.append(offset)
        offset += len(block.properties)

    data = head + b"".join(b.header(o) for b, o in zip(blocks, offsets)) + b"".join(b.properties for b in blocks)
    names_offset = len(data)
    return ArkBinaryParser.to_deflated_data(data + local.to_bytes(), names_offset)


def _sanitized_float(value: float) -> str:
    """A double the way the cryopod's strings spell it: six decimals, trailing zeros dropped."""
    text = f"{value:.6f}".rstrip("0")
    return text[:-1] if text.endswith(".") else text


def build_cryopod_data(dino: "TamedDino") -> ArkCustomItemData:
    """The CustomItemData of a cryopod holding `dino`.

    Besides the dino itself (byte array 0) it holds what the cryopod's tooltip
    shows, and what the game takes out of the dino to keep here instead (its
    baby cuddle food). Its layout follows the game's (8 doubles, 11 strings, 36
    floats, 6 colour names); the values come from the dino where it is known
    what they are, and are otherwise the most common value in real cryopods. The
    maximum stat values (floats 11-21) need the species' base stats, which
    arkparse doesn't have, so the current values are used for them.
    """
    obj = dino.object
    status = dino.stats.object
    context = dino.save.save_context
    now = time.time()
    utc_offset = now - context.game_time
    embedded = build_embedded_dino(dino, utc_offset)

    def value(o, name, default=None, position=None):
        for prop in o.properties:
            if prop.name == name and (position is None or prop.position == position):
                return prop.value
        return default

    species = dino.get_short_name()
    display_name = dino.tamed_name if dino.tamed_name not in (None, "NONE") else species
    mating_time = float(value(obj, "NextAllowedMatingTime", 0.0)) + utc_offset
    current = [float(value(status, "CurrentStatusValues", 0.0, i)) for i in range(11)]

    data = ArkCustomItemData.__new__(ArkCustomItemData)
    data.byte_arrays = [_byte_array(embedded)] + [_byte_array(b"") for _ in range(5)]
    data.nr_of_arrays = len(data.byte_arrays)
    data.doubles = [
        context.game_time, -context.game_time, mating_time,
        float(value(obj, "RandomMutationsMale", 0)), float(value(obj, "RandomMutationsFemale", 0)),
        float(value(status, "DinoImprintingQuality", 0.0)), now,
        float(value(obj, "BabyAge", 1.0)),
    ]
    data.strings = [
        obj.names[0],
        f"{display_name} - Lvl {dino.stats.current_level} ({species})",
        "".join(f"{value(obj, 'ColorSetIndices', 0, i)}," for i in range(6)),
        "NEUTERED" if value(obj, "bNeutered", False) else None,
        "FEMALE" if dino.is_female else "MALE",
        None,
        "0",
        _sanitized_float(mating_time),
        value(obj, "ImprinterName"),
        species,
        "000000",
    ]
    floats = current + current + [1.0] + [0.0] * 13
    data.floats = floats
    data.objects = []
    data.has_objects = True
    cuddle_food = value(obj, "BabyCuddleFood")
    data.classes = [_null_reference(), cuddle_food if cuddle_food is not None else _null_reference()]
    data.names = [value(obj, "ColorSetNames", "Unused", i) for i in range(6)]
    data.painting_id_map = [ArkKeyValuePair(key=0, value=random.randint(1, 2**31 - 1))]
    data.painting_revision_map = [ArkKeyValuePair(key=0, value=0)]
    data.has_painting_id_map = data.has_painting_revision_map = True
    data.custom_data_name = "Dino"
    data.custom_data_soft_classes = [obj.blueprint]
    data.has_soft_classes = True
    data.skins = []
    return data


def _byte_array(data: bytes) -> ArkByteArray:
    array = ArkByteArray.__new__(ArkByteArray)
    array.size = len(data)
    array.data = data
    return array


def _null_reference() -> ObjectReference:
    ref = ObjectReference()
    ref.type = ObjectReference.TYPE_UUID
    ref.value = "00000000-0000-0000-0000-000000000000"
    return ref
