from enum import Enum

class ArkMap(Enum):
    ABERRATION = 0
    CRYSTAL_ISLES = 1
    EXTINCTION = 2
    GENESIS = 3
    ISLAND = 4
    RAGNAROK = 5
    SCORCHED_EARTH = 6
    VALGUERO = 7
    THE_CENTER = 8
    THE_ISLAND = 9
    ASTRAEOS = 10
    SVARTALFHEIM = 11
    CLUB_ARK = 12
    LOST_COLONY = 13
    GENESIS1 = 14
    DEIMOS_MAP = 15
    DRAGONTOPIA = 16
    GENESIS2 = 17

    def to_file_name(self) -> str:
        """
        The map's name in ASA file and folder names (``<name>_WP/<name>_WP.ark``).
        :return: The file name of the map.
        """
        override = _FILE_NAMES.get(self.name)
        if override is not None:
            return override
        return self.name.replace('_', ' ').title().replace(' ', '')

    @property
    def is_genesis(self) -> bool:
        """GENESIS and GENESIS1 both name ASA's Genesis Part 1 (``Genesis_WP``)."""
        return self in (ArkMap.GENESIS, ArkMap.GENESIS1)


# Maps whose ASA folder is not their enum name in CamelCase.
_FILE_NAMES = {
    "GENESIS1": "Genesis",
    "ISLAND": "TheIsland",
    "CLUB_ARK": "BobsMissions",
    "GENESIS2": "Gen2",
}
    
class SubMap(Enum):
    pass

class GenesisSubMap(Enum):
    BIOMES = "OtherBiomes"
    OCEAN = "Ocean"