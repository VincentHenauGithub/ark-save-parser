"""Crate loot: the ``ConfigOverrideSupplyCrateItems`` model, the vanilla repository and tools around it.

- :mod:`.model`: :class:`CrateLoot` -> :class:`ItemSet` -> :class:`ItemEntry`, parse and write ini lines.
- :mod:`.repository`: every crate and loot inventory of the game, extracted from the DevKit (``assets/loot``).
- :mod:`.tools`: operations (scale quality, add/remove items, append mode, ...), the simulator and the validator.
"""
from .model import CRATE_DEFAULTS, ENTRY_DEFAULTS, INI_KEY, SET_DEFAULTS, CrateLoot, ItemEntry, ItemSet, parse_game_ini, parse_override
from .repository import LootSource, Repository, default_repository
from .tools import simulate, validate

__all__ = ["CRATE_DEFAULTS", "ENTRY_DEFAULTS", "INI_KEY", "SET_DEFAULTS", "CrateLoot", "ItemEntry", "ItemSet",
           "parse_game_ini", "parse_override", "LootSource", "Repository", "default_repository", "simulate", "validate"]
