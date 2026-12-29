"""Server configuration: Game.ini and GameUserSettings.ini.

- :mod:`.ini`: lossless ini documents (sections, repeated and indexed keys, byte-exact round trip).
- :mod:`.ue_struct`: Unreal struct text, ``(Key=Value,...)``, used by structured ini values.
- :mod:`.catalog`: every known key with type, default, group and description (``assets/config/keys.json``).
- :mod:`.server_config`: both files of a server read through the catalog (typed get/set, diff, validate).
- :mod:`.sources`: read and write the two files (local folder, FTP, memory).
- :mod:`.loot`: crate loot tables (``ConfigOverrideSupplyCrateItems``).
"""
from .ini import IniDocument, KeyChange, diff, split_index
from .sources import (ENGINE_INI, FILES, GAME_INI, GAME_SECTION, GUS_INI, SERVER_SECTION, ConfigFiles, FtpSource,
                      LocalFolderSource, MemorySource, read_config, write_config)
from .catalog import Catalog, KeyInfo, default_catalog
from .server_config import ServerConfig
from .ue_struct import Atom, Quoted, Struct, Tuple_, class_name, parse_struct, write_struct

__all__ = [
    "IniDocument", "KeyChange", "diff", "split_index",
    "ENGINE_INI", "FILES", "GAME_INI", "GUS_INI", "GAME_SECTION", "SERVER_SECTION", "ConfigFiles", "FtpSource",
    "LocalFolderSource", "MemorySource", "read_config", "write_config",
    "Catalog", "KeyInfo", "default_catalog", "ServerConfig",
    "Atom", "Quoted", "Struct", "Tuple_", "class_name", "parse_struct", "write_struct",
]
