import ftplib
import logging
from datetime import datetime
from zoneinfo import ZoneInfo
from io import BytesIO
from pathlib import Path
import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from arkparse.saves.asa_save import AsaSave

from arkparse.enums import ArkMap
from arkparse.logging import ArkSaveLogger
from arkparse.utils.tm_files import CONFIG_FILE_DIR

SAVE_FILES_LOCATION = ["arksa", "ShooterGame", "Saved", "SavedArks"]
INI_FOLDER_LOCATION = ["arksa", "ShooterGame", "Saved", "Config", "WindowsServer"]
LOG_FOLDER_LOCATION = ["arksa", "ShooterGame", "Saved", "Logs"]
SERVER_LOG_FILE = "ShooterGame.log"

SAVE_FOLDER_EXTENSION = "_WP"
SAVE_FILE_EXTENSION = ".ark"

PROFILE_FILE_EXTENSION = ".arkprofile"
TRIBE_FILE_EXTENSION = ".arktribe"

LOCAL_TIMEZONE = datetime.now().astimezone().tzinfo
UTC_TZ = ZoneInfo("UTC")

def _parse_mdtm_to_utc(mdtm_response: str) -> datetime | None:
    if not mdtm_response:
        return None
    s = mdtm_response.strip()
    if s.startswith("213"):
        s = s[3:].lstrip()
    try:
        naive = datetime.strptime(s, "%Y%m%d%H%M%S")
    except ValueError:
        logging.error(f"Error parsing MDTM '{mdtm_response}'")
        return None
    # MDTM is defined as UTC; attach UTC tzinfo
    return naive.replace(tzinfo=UTC_TZ)


def _to_utc_for_compare(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=LOCAL_TIMEZONE).astimezone(UTC_TZ)
    return dt.astimezone(UTC_TZ)

class ArkFile:
    path: str
    name: str
    last_modified: datetime
    size: int | None

    def __init__(self, name, path, last_modified, size=None): 
        """
        Initialize ArkFile with name, path, and last_modified time.
        The last_modified time is expected to be in the format returned by FTP MDTM command.
        """
        self.last_modified = _parse_mdtm_to_utc(last_modified)
        self.name = name
        self.path = path
        self.size = size                # in bytes, where it was asked for

    def __str__(self):
        if self.last_modified is None:
            lm = "unknown"
        else:
            lm = self.last_modified.astimezone(LOCAL_TIMEZONE).strftime("%Y-%m-%d %H:%M:%S %Z")
        return f"Name: {self.name}, Path: {self.path}, Last Modified: {lm}"

    def is_newer_than(self, other: "ArkFile"):
        if self.last_modified and other.last_modified:
            return self.last_modified > other.last_modified
        return False  # Handle cases where last_modified might be None


class _FtpArkMap:
    ISLAND = {"folder": "TheIsland"}
    ABERRATION = {"folder": "Aberration"}
    RAGNAROK = {"folder": "Ragnarok"}
    LOST_COLONY = {"folder": "LostColony"}

class INI:
        ENGINE= "Engine.ini"
        GAME_USER_SETTINGS= "GameUserSettings.ini"
        GAME= "Game.ini"

class IniNotWhole(Exception):
    """A config file on the server is clearly cut off, and there is no good copy to go on from. Nothing was changed."""


class IniShrunk(Exception):
    """A config file on the server is less than half of what it was at our last change. That may be meant, so it is no proof of a
    broken upload. Nothing was changed; ``ArkFtpClient.accept_ini_size`` takes the new size for normal."""

    def __init__(self, file_name: str, size: int, was: int):
        super().__init__(f"{file_name} on the server is much shorter than it was: {size} bytes, before {was}")
        self.size = size


class ArkFtpClient:
    #: A folder for the good text of a config file while it is replaced (it holds passwords: keep it out of git). Everybody who
    #: writes the same server's files gives the same folder: then whoever comes next, also another process, sees that a file
    #: was cut off halfway and puts it right.
    keep_ini_in: Path | None = None
    _touched: bool | None = None        # did the last write_ini get as far as the file itself? None: not known

    _LAST_FTP_CONFIG_PATH = CONFIG_FILE_DIR / "last_ftp_config.json"
    _LAST_MAP_PATH = CONFIG_FILE_DIR / "last_map.txt"
    
    def __init__(self, host = None, port = None, user = None, password = None):
        self._configured_map = None
        if host is None or port is None or user is None or password is None:
            config, configured_map = self.load_configuration()
            if config is None or map is None:
                raise ValueError("FTP configuration not provided and no previous configuration found. Please provide host, port, user, and password or ensure the last configuration is saved. You can set the configuration using the set_configuration() method.")
            host = config['host']
            port = config['port']
            user = config['user']
            password = config['password']
            self._configured_map = configured_map
            
        self.host = host
        self.port = port
        self.user = user
        self.password = password
        self.ftp = ftplib.FTP()
        self.connected = False
        self.ftp.connect(host, port, timeout=10)
        self.ftp.login(user, password)
        self.connected = True
        self.map = None
        if self._configured_map is not None:
            self.set_map(self._configured_map)

    @staticmethod
    def set_configuration(host, port, user, password, map: ArkMap):
        config = {
            "host": host,
            "port": port,
            "user": user,
            "password": password
        }
        with open(ArkFtpClient._LAST_FTP_CONFIG_PATH, 'w') as config_file:
            json.dump(config, config_file)
        with open(ArkFtpClient._LAST_MAP_PATH, 'w') as map_file:
            map_file.write(str(map.value))

    @staticmethod
    def load_configuration():
        if not ArkFtpClient._LAST_FTP_CONFIG_PATH.exists() or not ArkFtpClient._LAST_MAP_PATH.exists():
            return None, None
        
        with open(ArkFtpClient._LAST_FTP_CONFIG_PATH, 'r') as config_file:
            config = json.load(config_file)
        
        with open(ArkFtpClient._LAST_MAP_PATH, 'r') as map_file:
            map_value = map_file.read().strip()
            map = ArkMap(int(map_value))

        return config, map

    @staticmethod
    def from_config(config, map: ArkMap=None):
        with open(config, 'r') as config_file:
            config = json.load(config_file)

        print(f"Logging in with {config['user']}:{config['password']} on {config['host']}:{config['port']}")

        ftp_client = ArkFtpClient(config['host'], config['port'], config['user'], config['password'])
        
        if map is not None:
            ftp_client.set_map(map)

        return ftp_client

    def download_file(self, remote_file, local_file):
        with open(local_file, 'wb') as f:
            self.ftp.retrbinary('RETR ' + remote_file, f.write)

    def upload_file(self, local_file, remote_file):
        with open(local_file, 'rb') as f:
            self.ftp.storbinary('STOR ' + remote_file, f)

    def get_file_contents(self, remote_file) -> bytes:
        contents = bytearray()
        self.ftp.retrbinary('RETR ' + remote_file, contents.extend)
        return bytes(contents)
    
    def write_file_contents(self, remote_file, contents: bytes):
        with BytesIO(contents) as f:
            self.ftp.storbinary('STOR ' + remote_file, f)
    
    def connect(self):
        if not self.connected:
            self.ftp.connect(self.host, self.port)
            self.ftp.login(self.user, self.password)
            self.connected = True

    def __del__(self):
        self.close()

    def close(self):
        if self.connected:
            self.connected = False
            try:
                self.ftp.quit()
            except (OSError, EOFError, ftplib.Error):     # the connection is gone already: nothing left to say goodbye to
                self.ftp.close()

    def set_map(self, map: ArkMap):
        if not isinstance(map, ArkMap):
            raise ValueError(f"Map {map} is not an ArkMap")
        # The save folder on the server is <file name>_WP, as in a local install.
        self.map = {"folder": map.to_file_name()}

    def _check_map(self, map: dict):
        if map is None and self.map is None:
            raise ValueError("Map is not set. Please set the map using set_map() method.")
        elif map is None:
            return self.map
        else:
            self.set_map(map)
            return self.map

    def __nav_to_save_files(self, map: dict):
        self.ftp.cwd("/")

        for location in SAVE_FILES_LOCATION:
            self.ftp.cwd(location)

        self.ftp.cwd(map["folder"] + SAVE_FOLDER_EXTENSION) 

    def read_server_log(self, tail_bytes: int = 256 * 1024):
        """The end of the server's current ShooterGame.log: ``(text, modified_utc or None)``."""
        self.ftp.cwd("/")
        for location in LOG_FOLDER_LOCATION:
            self.ftp.cwd(location)
        self.ftp.voidcmd("TYPE I")  # SIZE needs binary mode
        size = self.ftp.size(SERVER_LOG_FILE) or 0
        offset = max(0, size - tail_bytes)
        data = bytearray()
        self.ftp.retrbinary("RETR " + SERVER_LOG_FILE, data.extend, rest=offset or None)
        try:
            modified = _parse_mdtm_to_utc(self.ftp.sendcmd("MDTM " + SERVER_LOG_FILE))
        except ftplib.error_perm:
            modified = None
        text = data.decode("utf-8", errors="replace")
        if offset:
            text = text.split("\n", 1)[-1]  # drop the partial first line
        return text, modified

    def __nav_to_ini_files(self):
        self.ftp.cwd("/")

        for location in INI_FOLDER_LOCATION:
            self.ftp.cwd(location)

    def read_ini(self, file_name: str):
        """One config file from the server's WindowsServer folder: ``(bytes, modified_utc or None)``."""
        self.__nav_to_ini_files()
        data = self.get_file_contents(file_name)
        try:
            modified = _parse_mdtm_to_utc(self.ftp.sendcmd("MDTM " + file_name))
        except ftplib.error_perm:
            modified = None
        return data, modified

    def ini_times(self, file_names) -> dict:
        """When each config file last changed, ``{name: utc datetime, or None when it is not there}``. Downloads nothing."""
        self.__nav_to_ini_files()
        times = {}
        for name in file_names:
            try:
                times[name] = _parse_mdtm_to_utc(self.ftp.sendcmd("MDTM " + name))
            except ftplib.error_perm:
                times[name] = None
        return times

    def write_ini(self, file_name: str, contents: bytes):
        """Replace one config file in the server's WindowsServer folder (the server reads it at its next start).

        The new text goes up beside the file, is read back, and then takes its name, so a line that breaks leaves the old
        file. A host that refuses that gets it written in place; then a broken line can leave half a file. With
        ``keep_ini_in`` the good text is kept on this PC from just before the file is touched until it was read back.
        Raises when the file isn't as it was sent.
        """
        self._touched = False
        self.__nav_to_ini_files()
        note = self._note_for(file_name, contents) if self.keep_ini_in else None
        aside = file_name + ".new"
        try:
            self.write_file_contents(aside, contents)
            if self.get_file_contents(aside) != contents:
                raise OSError(f"{aside} did not arrive whole")
            self._touch(file_name, note)            # a host may drop the old name before it gives the new one
            self.ftp.rename(aside, file_name)
        except ftplib.error_perm as e:
            if str(e)[:3] not in ("500", "501", "502", "503", "504", "550", "553"):    # not "you may not": no room, for one
                raise
            try:
                self.ftp.delete(aside)
            except ftplib.error_perm:
                pass
            self._touch(file_name, note)
            self.write_file_contents(file_name, contents)
        there = self.get_file_contents(file_name)
        if there != contents:
            if note and there == note[0]:           # the host said "done" and did nothing: the good text is still there, whole
                self._forget_ini(file_name)
            raise OSError(f"{file_name} is not as it was sent")
        self._forget_ini(file_name)
        self._note_size(file_name, len(contents))

    # -- a file that was cut off while it was written ----------------
    PARTS = (".before", ".sent", ".cut")

    def _kept(self, file_name: str) -> list:
        return [self.keep_ini_in / (file_name + part) for part in self.PARTS] if self.keep_ini_in else []

    def _kept_texts(self, file_name: str):
        """``[before, sent, cut]``: the good text, what was on its way, and what was already known to be only a piece."""
        kept = self._kept(file_name)
        if not kept or not all(p.exists() for p in kept[:2]):
            return None
        return [p.read_bytes() if p.exists() else None for p in kept]

    @staticmethod
    def _is_cut(kept, data: bytes) -> bool:
        before, sent, cut = kept
        return data not in (before, sent) and (data == cut or sent.startswith(data))

    def _there(self, file_name: str):
        """The file's text, or None when there is no such file."""
        try:
            return self.read_ini(file_name)[0]
        except ftplib.error_perm as e:
            if str(e)[:3] != "550":
                raise
            return None

    def _note_for(self, file_name: str, contents: bytes) -> list:
        data, kept = self._there(file_name) or b"", self._kept_texts(file_name)
        if kept and self._is_cut(kept, data):
            return [kept[0], contents, data]
        return [data, contents, None] if self._readable(file_name, data) else [contents, contents, data]

    def _touch(self, file_name: str, note):
        self._touched = True
        if note:
            self._keep_ini(file_name, *note)

    def _keep_ini(self, file_name: str, before: bytes, sent: bytes, cut: bytes | None = None):
        paths = self._kept(file_name)
        paths[0].parent.mkdir(parents=True, exist_ok=True)
        for path, data in reversed(list(zip(paths, (before, sent, cut)))):      # the piece first: a stop in between still knows it
            if data is None:
                path.unlink(missing_ok=True)
                continue
            part = path.with_name(path.name + ".part")
            try:
                part.write_bytes(data)
                part.replace(path)
            except OSError:                         # no room: the file isn't touched then
                part.unlink(missing_ok=True)
                if not self.ini_in_doubt(file_name):
                    self._forget_ini(file_name)
                raise

    def _forget_ini(self, file_name: str):
        for path in self._kept(file_name):
            path.unlink(missing_ok=True)

    def ini_in_doubt(self, file_name: str) -> bool:
        """Was this file being written when it broke off, and not looked at since? (Asks nothing of the server.)"""
        kept = self._kept(file_name)[:2]            # one of the two alone: it stopped while noting, before the file was touched
        return bool(kept) and all(path.exists() for path in kept)

    @staticmethod
    def _readable(file_name: str, data: bytes) -> bool:
        from arkparse.config.ini import IniDocument
        if not data.strip():
            return False
        return file_name != INI.GAME_USER_SETTINGS or any(
            (name or "").strip().lower() == "serversettings" for name in IniDocument.parse(data).section_names())

    def _good_ini(self, file_name: str):
        """``(text to go on from, is the server's file cut off)``. A cut-off file is never taken for the real one."""
        data, kept = self._there(file_name), self._kept_texts(file_name)
        if kept and self._is_cut(kept, data or b""):
            return kept[0], True
        size = self._ini_sizes().get(file_name, 0)
        if data is None or not self._readable(file_name, data):
            raise IniNotWhole(f"{file_name} on the server " + ("is gone" if data is None else f"looks cut off: {len(data)} bytes")
                              + (f", it was {size}" if size else ""))
        self._forget_ini(file_name)         # whole: ours arrived, or somebody wrote another one since. No doubt is left
        if len(data) < size / 2:
            raise IniShrunk(file_name, len(data), size)
        return data, False

    def _ini_sizes(self) -> dict:
        try:
            return json.loads((self.keep_ini_in / "sizes.json").read_text(encoding="utf-8")) if self.keep_ini_in else {}
        except (OSError, ValueError):
            return {}

    def accept_ini_size(self, file_name: str, size: int):
        """The size this file has now is what it should be from here on."""
        self._note_size(file_name, size)

    def _note_size(self, file_name: str, size: int):
        if not self.keep_ini_in or self._ini_sizes().get(file_name) == size:
            return
        try:
            self.keep_ini_in.mkdir(parents=True, exist_ok=True)
            part = self.keep_ini_in / "sizes.json.part"
            part.write_text(json.dumps({**self._ini_sizes(), file_name: size}), encoding="utf-8")
            part.replace(self.keep_ini_in / "sizes.json")
        except OSError as e:                # only a help for the next time: the file on the server is right
            logging.warning(f"The size of {file_name} could not be noted: {e}")

    def mend_ini(self, file_name: str) -> bool:
        """Put the old text back when the file was cut off halfway through our own change. Returns whether it was."""
        if not self.ini_in_doubt(file_name):
            return False
        good, cut = self._good_ini(file_name)
        if cut:
            self.write_ini(file_name, good)
        self._forget_ini(file_name)
        return cut

    def list_ftp_files_recursive(self, indent: int = 0):
        try:
            # Retrieve directory listing using LIST
            items = []
            self.ftp.retrlines('LIST', items.append)

            for item in items:
                # Parsing the LIST response
                parts = item.split(maxsplit=8)
                if len(parts) < 9:
                    logging.warning(f"Unrecognized LIST format: {item}")
                    continue  # Not a standard LIST format

                name = parts[8]

                # Determine if it's a directory based on the first character
                if item.startswith('d'):
                    print('    ' * indent + f"[DIR]  {name}/")

                    try:
                        # Attempt to change into the directory
                        self.ftp.cwd(name)
                        
                        # Recursively list the contents of the directory
                        self.list_ftp_files_recursive(indent + 1)
                        
                        # Change back to the parent directory after traversal
                        self.ftp.cwd('..')
                    except ftplib.error_perm as e:
                        error_message = f"Error accessing {name}: {e}"
                        print('    ' * indent + f"    {error_message}")
                else:
                    print('    ' * indent + f"       {name}")

        except ftplib.error_perm as e:
            error_message = f"Permission error: {e}"
            ArkSaveLogger.warning_log(f"Permission error: {e}")
        except Exception as e:
            error_message = f"Unexpected error: {e}"
            ArkSaveLogger.error_log(f"Unexpected error: {e}")

    def list_all_profile_files(self, map: ArkMap = None):
        map: dict = self._check_map(map)
        self.__nav_to_save_files(map)
        files = self.ftp.nlst()
        profile_files = [file for file in files if file.endswith(PROFILE_FILE_EXTENSION)]
        profile_files = [ArkFile(file, self.ftp.pwd(), self.ftp.sendcmd(f"MDTM {file}")) for file in profile_files]
        # print(f"Profile files for {map['folder']}: {profile_files}")

        return profile_files
    
    def list_all_tribe_files(self, map: ArkMap = None):
        map: dict = self._check_map(map)
        self.__nav_to_save_files(map)
        files = self.ftp.nlst()
        tribe_files = [file for file in files if file.endswith(TRIBE_FILE_EXTENSION)]
        tribe_files = [ArkFile(file, self.ftp.pwd(), self.ftp.sendcmd(f"MDTM {file}")) for file in tribe_files]
        # print(f"Tribe files for {map['folder']}: {tribe_files}")

        return tribe_files
    
    def check_save_file(self, map: ArkMap = None):
        map: dict = self._check_map(map)
        self.__nav_to_save_files(map)
        files = self.ftp.nlst()
        save_files = [file for file in files if file.endswith(SAVE_FILE_EXTENSION)]
        save_files = [ArkFile(file, self.ftp.pwd(), self.ftp.sendcmd(f"MDTM {file}")) for file in save_files]
        # print(f"Save files for {map['folder']}: {save_files}")
        return save_files
    
    def download_tribe_file(self, file_name, output_directory=None, map: ArkMap = None) -> Path:
        self.__nav_to_save_files(self._check_map(map))
        
        if output_directory is None:
            return self.get_file_contents(file_name)
        else:
            local_file = output_directory / file_name
            self.download_file(file_name, local_file)
            return local_file
    
    def download_profile_file(self, file_name, output_directory=None, map: ArkMap = None) -> Path:
        self.__nav_to_save_files(self._check_map(map))

        if output_directory is None:
            return self.get_file_contents(file_name)
        else:
            local_file = output_directory / file_name
            self.download_file(file_name, local_file)
            return local_file

    def download_save_file(self, output_directory: Path = None, map: ArkMap = None):
        map: dict = self._check_map(map)
        self.__nav_to_save_files(map)
        file_name = map["folder"] + SAVE_FOLDER_EXTENSION + SAVE_FILE_EXTENSION

        if output_directory is None:
            return self.get_file_contents(file_name)
        else:
            local_file = output_directory / file_name
            self.download_file(file_name, local_file)
            return local_file
        
    def get_current_save(self, map: ArkMap = None) -> "AsaSave":
        from arkparse import AsaSave
        map = map if map is not None else self._configured_map
        save_contents = self.download_save_file(output_directory=None, map=map)
        save = AsaSave(contents=save_contents, map=map)
        return save
        
    def remove_save_file(self, map: ArkMap = None):
        map: dict = self._check_map(map)
        self.__nav_to_save_files(map)
        file_name = map["folder"] + SAVE_FOLDER_EXTENSION + SAVE_FILE_EXTENSION
        try:
            self.ftp.delete(file_name)
        except ftplib.error_perm as e:
            raise RuntimeError(f"Failed to remove save file {file_name}: {e}")
        
    def upload_save_file(self, path: Path = None, file_contents: bytes = None, map: ArkMap = None):
        if path is not None:
            file_contents = path.read_bytes()

        map: dict = self._check_map(map)
        file_name = map["folder"] + SAVE_FOLDER_EXTENSION + SAVE_FILE_EXTENSION

        self.__nav_to_save_files(map)
        self.write_file_contents(file_name, file_contents)
    
    # -- replacing the save in steps ---------------------------------------
    # Files beside the server's save, named after it. None of their names end in ".ark", so neither the game nor
    # check_save_file() takes one for a save.
    NEW = ".new"            # a save on its way up
    BEFORE = ".before"      # the save it takes the place of
    CURRENT = ""            # the save itself

    def _beside_save(self, kind: str, map: ArkMap = None) -> str:
        """Go to the save folder; the name of the save (``CURRENT``) or of the file beside it."""
        if kind not in (self.CURRENT, self.NEW, self.BEFORE):
            raise ValueError(f"Not a file beside the save: {kind!r}")
        map: dict = self._check_map(map)
        self.__nav_to_save_files(map)
        return map["folder"] + SAVE_FOLDER_EXTENSION + SAVE_FILE_EXTENSION + kind

    def save_files(self, map: ArkMap = None) -> dict:
        """Which of the save, ``NEW`` and ``BEFORE`` are on the server: ``{kind: ArkFile with its size}``."""
        name = self._beside_save(self.CURRENT, map)
        try:
            there = set(self.ftp.nlst())
        except ftplib.error_perm as e:
            if not str(e).startswith("550"):              # 550: some servers say so about an empty folder
                raise
            there = set()
        self.ftp.voidcmd("TYPE I")                        # SIZE needs binary mode
        return {kind: ArkFile(name + kind, self.ftp.pwd(), self.ftp.sendcmd(f"MDTM {name + kind}"), self.ftp.size(name + kind))
                for kind in (self.CURRENT, self.NEW, self.BEFORE) if name + kind in there}

    def upload_new_save(self, contents: bytes, map: ArkMap = None):
        """Put a save beside the server's own one, as ``NEW``. The server's save isn't touched."""
        self.write_file_contents(self._beside_save(self.NEW, map), contents)

    def download_beside_save(self, kind: str, map: ArkMap = None) -> bytes:
        return self.get_file_contents(self._beside_save(kind, map))

    def rename_beside_save(self, kind: str, to: str, map: ArkMap = None):
        """Give the save or a file beside it another of the three names. That name has to be free."""
        name = self._beside_save(kind, map)
        self.ftp.rename(name, self._beside_save(to, map))

    def remove_beside_save(self, kind: str, map: ArkMap = None):
        """Remove ``NEW`` or ``BEFORE``; the save itself has :meth:`remove_save_file`."""
        if kind == self.CURRENT:
            raise ValueError("Not for the save itself.")
        self.ftp.delete(self._beside_save(kind, map))

    def change_ini_setting(self, setting: str, value: str, file_name: INI, section: str = None) -> bool:
        """Set one key in a config file on the server, keeping every other byte of the file.

        The key is matched exactly (case-insensitive), in ``section`` or else in the section that already holds
        it (``ServerSettings`` / the game mode section when it is new). Returns whether the file changed; an
        unchanged file is not uploaded. A file that is cut off is never changed further: see ``keep_ini_in``, or
        ``IniNotWhole`` is raised (``IniShrunk`` when it is only much shorter than last time). For edits of more than one key use ``arkparse.config`` (read_config,
        ServerConfig, write_config).
        """
        from arkparse.config.ini import IniDocument
        from arkparse.config.sources import GAME_SECTION, SERVER_SECTION

        data, cut = self._good_ini(file_name)
        doc = IniDocument.parse(data)
        if section is None:
            section = next((name for name in doc.section_names() if doc.has(name, setting)), None)
        if section is None:
            section = GAME_SECTION if file_name == INI.GAME else SERVER_SECTION
        if doc.get(section, setting) != str(value):
            doc.set(section, setting, str(value))
        elif not cut:
            self._forget_ini(file_name)
            return False
        new = doc.to_bytes()
        self._touched = None
        try:
            self.write_ini(file_name, new)
        except Exception:
            if self._touched is not False and not self.keep_ini_in:     # nobody can put it right later: one try now, over a new line
                self.__put_ini_back(file_name, data, new)
            raise
        return True

    def __put_ini_back(self, file_name: str, before: bytes, sent: bytes):
        try:
            if self.connected:
                self.ftp.close()
                self.connected = False
                self.connect()
            now, _ = self.read_ini(file_name)
            if now != before and sent.startswith(now):
                self.write_ini(file_name, before)
        except Exception as e:  # noqa: BLE001 - what went wrong first is what the caller hears
            logging.error(f"{file_name} on the server may be cut off, and could not be put back: {type(e).__name__}")

    def list_backups(self):
        map = self._check_map(None)
        self.__nav_to_save_files(map)
        # list all backups (end on .ark.gz)
        files = self.ftp.nlst()
        backup_files = [file for file in files if file.endswith(SAVE_FILE_EXTENSION + ".gz")]
        backup_files = [ArkFile(file, self.ftp.pwd(), self.ftp.sendcmd(f"MDTM {file}")) for file in backup_files]
        backup_files.sort(
            key=lambda x: x.last_modified or datetime.min.replace(tzinfo=UTC_TZ),
            reverse=True
        )
        return backup_files
    
    def get_backup(self, since: datetime = None, before: datetime = None):
        backup_files = self.list_backups()
        since = _to_utc_for_compare(since)
        before = _to_utc_for_compare(before)

        for backup in backup_files:
            if (since is None or backup.last_modified > since) \
            and (before is None or backup.last_modified < before):
                return backup
        return None
    
    def download_backup(self, output_directory: Path, since: datetime = None, before: datetime = None):
        backup = self.get_backup(since, before)
        if backup is not None:
            return self.download_file(backup.name, output_directory / backup.name)
        return None
        
    