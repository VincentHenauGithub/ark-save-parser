"""Which class a structure of a save is read as."""
from functools import lru_cache
from typing import Type

from arkparse.object_model.ark_game_object import ArkGameObject

from .crop_plot import CropPlot
from .generator import Generator
from .named import Bed, BedWithInventory, DeathBag, Sign, SignWithInventory
from .structure import Structure
from .structure_with_inventory import StructureWithInventory
from .turret import Turret, TurretWithInventory

# (kind, parts of a class name, properties that only this kind has). The properties find
# the structures of mods, the names those that are at all their defaults.
_KINDS = (
    ("turret", ("turret", "teslacoil"), ("NumBullets", "AISetting", "RangeSetting")),
    ("generator", ("generator",), ()),
    ("crop plot", ("cropplot",), ("PlantedCrop", "CropPhaseFertilizerCache")),
    ("death bag", ("deathitemcache",), ("DeathCacheCharacterID",)),
    ("other", ("teleporter", "watchtower"), ()),     # have a BedID too, but are no beds
    ("bed", (), ("BedID",)),
    ("sign", ("sign_",), ("SignText",)),
)
_KIND_OF_PROPERTY = {name: kind for kind, _, properties in _KINDS for name in properties}
_CLASSES = {    # without and with an inventory
    None: (Structure, StructureWithInventory),
    "turret": (Turret, TurretWithInventory),
    "generator": (Structure, Generator),
    "crop plot": (Structure, CropPlot),
    "death bag": (Structure, DeathBag),
    "other": (Structure, StructureWithInventory),
    "bed": (Bed, BedWithInventory),
    "sign": (Sign, SignWithInventory),
}


@lru_cache(maxsize=None)
def _kind_by_name(blueprint: str):
    name = blueprint.rsplit(".", 1)[-1].lower()
    return next((kind for kind, parts, _ in _KINDS if any(part in name for part in parts)), None)


def _kind(obj: ArkGameObject):
    return _kind_by_name(obj.blueprint) or _KIND_OF_PROPERTY.get(obj.first_property_of(_KIND_OF_PROPERTY))


def structure_class(obj: ArkGameObject) -> Type[Structure]:
    """The class for a structure object: Turret and the like, or plain Structure."""
    return _CLASSES[_kind(obj)][obj.get_property_value("MyInventoryComponent") is not None]
