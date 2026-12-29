"""The names the game itself gives its dinos, which are often not what their class says: BogSpider is the
Bloodstalker, IceJumper the Managarmr.

``assets/dino_names.json`` holds per class the DescriptiveName of the game's files. Dinos of mods, and of maps
that weren't at hand, are not in it: `game_name` gives None for them, `dino_name` a name made from the class.
"""
import json
from functools import lru_cache
from importlib.resources import files
from typing import Dict, List, Optional

from arkparse.utils.class_names import short_class_name


@lru_cache(maxsize=1)
def _names() -> Dict[str, str]:
    return json.loads((files("arkparse.assets") / "dino_names.json").read_text(encoding="utf-8"))


def _key(dino: str) -> str:
    """Of a path the part before the dot, of a class alone the class without its _C: with or without them it is the same dino."""
    key = dino.strip().lower().split(".")[0]
    return key if "/" in key else key.removesuffix("_c")


@lru_cache(maxsize=1)
def _by_class() -> Dict[str, str]:
    found = {}
    for path, name in _names().items():
        found[_key(path)] = name
        found[_key(path.split(".")[-1])] = name
    return found


@lru_cache(maxsize=1)
def _by_name() -> Dict[str, List[str]]:
    found: Dict[str, List[str]] = {}
    for path, name in sorted(_names().items()):
        found.setdefault(name.lower(), []).append(path)
    return found


def game_name(dino: str) -> Optional[str]:
    """The game's own name of a dino, by its blueprint path or its class alone (`Rex_Character_BP_C`); None when it isn't known."""
    return _by_class().get(_key(dino))


def dino_name(dino: str) -> str:
    """The game's own name of a dino, or where that isn't known (`game_name` gives None) the short name of its class."""
    return game_name(dino) or short_class_name(dino)


def dinos_named(name: str) -> List[str]:
    """The blueprint paths of all dinos the game gives this name, in upper or lower case. Several can share one; [] when there are none."""
    return list(_by_name().get(" ".join(name.lower().split()), []))
