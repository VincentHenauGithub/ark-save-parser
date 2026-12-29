"""What role a structure class plays in a base, told from its blueprint name."""
from __future__ import annotations

from enum import Enum


class Category(str, Enum):
    FOUNDATION = "foundation"
    PILLAR = "pillar"
    WALL = "wall"
    CEILING = "ceiling"
    ROOF = "roof"
    STAIRS = "stairs"  # ramps, staircases, ladders
    DOOR = "door"
    TURRET = "turret"
    GENERATOR = "generator"
    STORAGE = "storage"
    DEFENCE = "defence"
    DECOR = "decor"
    OTHER = "other"


def class_name(blueprint: str) -> str:
    """'/Game/.../Wall_Metal.Wall_Metal_C' -> 'Wall_Metal_C'."""
    return blueprint.rsplit(".", 1)[-1].rsplit("/", 1)[-1]


# First match wins, so the more specific patterns come first.
_RULES = (
    ("Turret", Category.TURRET),
    ("TekShield", Category.DEFENCE),  # the Tek forcefield, a StorageBox_ by class
    ("Generator", Category.GENERATOR),
    ("StorageBox", Category.STORAGE),
    ("Vault", Category.STORAGE),
    ("DeathItemCache", Category.STORAGE),
    ("SpikeWall", Category.DEFENCE),
    ("Spike", Category.DEFENCE),
    ("ForceField", Category.DEFENCE),
    ("Sign", Category.DECOR),
    ("Lamp", Category.DECOR),
    ("Light", Category.DECOR),
    ("Torch", Category.DECOR),
    ("Trophy", Category.DECOR),
    ("Flag", Category.DECOR),
    ("Railing", Category.DECOR),
    ("Doorframe", Category.WALL),
    ("Doorway", Category.CEILING),
    ("GateFrame", Category.WALL),
    ("Gateway", Category.WALL),
    ("Door", Category.DOOR),
    ("Gate", Category.DOOR),
    ("Hatchframe", Category.CEILING),
    ("Trapdoor", Category.DOOR),
    ("Ramp", Category.STAIRS),
    ("Stair", Category.STAIRS),
    ("Ladder", Category.STAIRS),
    ("Foundation", Category.FOUNDATION),
    ("Floor", Category.FOUNDATION),  # in ARK, "Floor_<tier>" is the square foundation
    ("Pillar", Category.PILLAR),
    ("Beam", Category.PILLAR),
    ("Wall", Category.WALL),
    ("Ceiling", Category.CEILING),
    ("Roof", Category.ROOF),
)


def category_of(blueprint: str) -> Category:
    name = class_name(blueprint)
    for pattern, category in _RULES:
        if pattern.lower() in name.lower():
            return category
    return Category.OTHER


def is_flat_pillar(blueprint: str) -> bool:
    """Flat pillars lie horizontally along a cell edge, like a beam, instead of standing up."""
    return "Pillar_Flat" in class_name(blueprint)
