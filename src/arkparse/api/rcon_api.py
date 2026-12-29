from pathlib import Path
import json
from typing import List, Dict
from datetime import datetime
from arkparse.api.rcon_client import ArkRconClient
from arkparse.logging import ArkSaveLogger
import re
import threading
import time
import uuid

class PlayerDataFiles:
    players_files_path = None

    @staticmethod
    def set_files(players_files_path: Path):
        PlayerDataFiles.players_files_path = players_files_path

class ActivePlayer:
    def __init__(self, string : str):
        split_str = string.split(",")[0].split(".") + [string.split(",")[1]]
        split_str = [x.strip() for x in split_str]
        self.name = split_str[1]
        self.ue_5_id = split_str[2]
        self.real_life_name = ""

        self.id_to_name = {}
        if PlayerDataFiles.players_files_path is not None:
            with open(PlayerDataFiles.players_files_path, 'r') as f:
                id_to_name = json.load(f)
                if self.ue_5_id in id_to_name:
                    self.real_life_name = "" if self.ue_5_id not in id_to_name else "" if "real_name" \
                        not in id_to_name[self.ue_5_id] else id_to_name[self.ue_5_id]["real_name"]

        players_files_path = PlayerDataFiles.players_files_path
        self.players_files_path = players_files_path
        self.playtime = 0 if not self.players_files_path else self.load_playtime()
        
    def __str__(self):
        return f"{self.name} ({self.real_life_name if self.real_life_name != '' else self.ue_5_id})"
    
    def __eq__(self, other: "ActivePlayer"):
        return self.ue_5_id == other.ue_5_id
    
    def get_name(self):
        return self.real_life_name if self.real_life_name != '' else (self.name + "(steam name)")
    
    def load_playtime(self):
        """Load playtime for the player from the playtime file."""
        try:
            with open(self.players_files_path, 'r') as f:
                playtime_data = json.load(f)

                if self.ue_5_id not in playtime_data:
                    return 0
                
                return playtime_data[self.ue_5_id]["playtime"]
        except FileNotFoundError:
            return 0

    def save_playtime(self):
        """Save the player's playtime to the playtime file."""
        try:
            with open(self.players_files_path, 'r') as f:
                player_data = json.load(f)
        except FileNotFoundError:
            player_data = {}

        player_data[self.ue_5_id]["playtime"] = self.playtime
        with open(self.players_files_path, 'w') as f:
            json.dump(player_data, f, indent=4)

    def update_playtime(self, add: int):
        """Update the playtime based on the current session."""
        self.playtime += add
        self.save_playtime()

class GameLogEntry:
    time: datetime
    message_prefix: str
    message: str

    class EntryType:
        CHAT = 0
        GAME = 1
        PLAYER = 2

    def get_player_chat_name(self):
        steam_name = self.message_prefix.split(" ")[0]
        if PlayerDataFiles.players_files_path is not None:
            with open(PlayerDataFiles.players_files_path, 'r') as f:
                players = json.load(f)
                for id in players.keys():
                    p = players[id]
                    if p["steam_name"] == steam_name:
                        if "real_name" in p:
                            return p["real_name"]
        return steam_name
    
    def get_player_ue5_id(self):
        steam_name = self.message_prefix.split(" ")[0]
        if PlayerDataFiles.players_files_path is not None:
            with open(PlayerDataFiles.players_files_path, 'r') as f:
                players = json.load(f)
                for id in players.keys():
                    p = players[id]
                    if p["steam_name"] == steam_name:
                        return id
        return None
    
    def __get_type(self, message: str) -> EntryType:       
        if message.startswith("SERVER:"):
            return self.EntryType.GAME
        
        match = re.match(r"(\d+)\s\(([^)]+)\):", message)
        if match:
            return self.EntryType.PLAYER

        return self.EntryType.CHAT

    def __init__(self, time: str, message: str):
        self.time = datetime.strptime(time, "%Y.%m.%d_%H.%M.%S")
        self.type = self.__get_type(message)
        
        if self.type == self.EntryType.PLAYER or self.type == self.EntryType.GAME:
            self.message_prefix = message.split(":")[0]
            self.message = ':'.join(message.split(":")[1:]).strip()
        else:
            self.message = message
            self.message_prefix = ""

    def __str__(self) -> str:
        return f"{self.__type_str__()}{self.time}: {self.message}"

    def __type_str__(self) -> str:
        if self.type == self.EntryType.PLAYER:
            return ("[" + self.get_player_chat_name() + "]")
        return "[CHAT]" if self.type == self.EntryType.CHAT else "[GAME]"

    def is_newer_than(self, other: "GameLogEntry"):
        return self.time > other.time
    
class RconApi:

    def __init__(self, host: str, port: int, password: str):
        self.host = host
        self.port = port
        self.password = password

        self.game_log: List[GameLogEntry] = []
        self.last_game_log_entry = None

        # Dictionary to track last seen index for each user
        self.subscribers: Dict[str, int] = {}
        self.lock = threading.Lock()  # To handle concurrent access
        self.last_error = None
        self._state_lock = threading.Lock()

    @staticmethod
    def from_config(config: Path) -> "RconApi":
        with open(config, 'r') as config_file:
            config = json.load(config_file)
        return RconApi(config["host"], config["port"], config["password"])

    # How many log lines to keep in memory; None: all of them, for `export_log`. A program that runs for days sets a
    # limit: the oldest lines go, also those a subscriber that stopped reading hasn't had.
    KEEP_LOG = None

    # Offline handling: after OFFLINE_AFTER failures in a row the server counts as offline.
    # Commands then fail at once (returning None, without a network call or a log line)
    # until the next retry, which backs off from RETRY_MIN to RETRY_MAX seconds. One line
    # is logged when the server goes offline and one when it answers again.
    OFFLINE_AFTER = 2
    RETRY_MIN = 5.0
    RETRY_MAX = 60.0

    _state_lock: threading.Lock = None  # set per instance on first use
    _failures: int = 0
    _offline_since: float = None
    _next_try: float = 0.0
    _retry: float = RETRY_MIN

    def _breaker(self) -> threading.Lock:
        if self._state_lock is None:
            self._state_lock = threading.Lock()
        return self._state_lock

    @property
    def online(self) -> bool:
        """False while the server counts as offline (see OFFLINE_AFTER)."""
        return self._offline_since is None

    @property
    def offline_since(self):
        """Epoch time the server went offline, or None while it is online."""
        return self._offline_since

    def retry_due(self) -> bool:
        """True when a command would really be sent (online, or the next retry is due)."""
        return self._offline_since is None or time.time() >= self._next_try

    def probe(self) -> bool:
        """Try the server now (ignoring the backoff) and report whether it answered."""
        with self._breaker():
            self._next_try = 0.0
        return self.send_cmd("listplayers") is not None

    def send_cmd(self, cmd: str):
        if not self.retry_due():
            return None
        try:
            with ArkRconClient(self.host, self.port, passwd=self.password, timeout=2) as rcon:
                response = rcon.run(cmd)
        except Exception as e:
            self._on_failure(cmd, e)
            return None
        self._on_success()
        return response

    def _on_failure(self, cmd: str, error: Exception) -> None:
        now = time.time()
        self.last_error = f"RCON command failed: {cmd} with error: {error}"
        with self._breaker():
            self._failures += 1
            if self._offline_since is not None:
                self._retry = min(self._retry * 2, self.RETRY_MAX)
                self._next_try = now + self._retry
                return
            if self._failures < self.OFFLINE_AFTER:
                ArkSaveLogger.error_log(self.last_error)
                return
            self._offline_since = now
            self._retry = self.RETRY_MIN
            self._next_try = now + self._retry
        ArkSaveLogger.error_log(
            f"RCON at {self.host}:{self.port} is not answering ({error}); treating the server as offline. "
            f"Retrying every {self.RETRY_MIN:.0f}-{self.RETRY_MAX:.0f} s without further messages.")

    def _on_success(self) -> None:
        with self._breaker():
            was_offline = self._offline_since
            self._failures = 0
            self._offline_since = None
            self._retry = self.RETRY_MIN
            self._next_try = 0.0
        if was_offline is not None:
            ArkSaveLogger.info_log(
                f"RCON at {self.host}:{self.port} answers again after {time.time() - was_offline:.0f} s offline.")

    def send_message(self, message: str):
        return self.send_cmd(f"serverchat [BOT] {message}")


    def get_active_players(self, p = False):
        players = []
        response = self.send_cmd("listplayers")
        if response is None:
            return []
        
        for l in response.split("\n"):
            if l.strip() != "":
                if not "No Players Connected" in l:
                    if p:
                        print(l)
                    players.append(ActivePlayer(l))

        return players 
    
    def get_error(self):
        return self.last_error
    
    def __update_game_log(self):
        response = self.send_cmd("getgamelog")
        if response is None:
            return
        if "Server received, But no response!!" in response:
            return
        entries = response.split("\n")
        entries = [e for e in entries if e.strip() != ""]
        # for e in entries:
        #     print(f"Processing log entry: {e}")
        new_entries = []
        for e in entries:
            stamp, _, message = e.partition(" ")
            try:
                new_entries.append(GameLogEntry(time=stamp.strip(':'), message=message))
            except ValueError:                     # no timestamp: the message before it had a line break in it
                if new_entries:
                    new_entries[-1].message += "\n" + e
        self.game_log.extend(new_entries)
        self.last_game_log_entry = new_entries[-1] if len(new_entries) else None
        self.__trim_game_log(len(new_entries))
        return new_entries

    def __trim_game_log(self, new: int) -> None:
        """Back to KEEP_LOG lines once there are a quarter more; the `new` ones just fetched always stay."""
        if self.KEEP_LOG is None or len(self.game_log) <= self.KEEP_LOG * 1.25:
            return
        cut = len(self.game_log) - max(self.KEEP_LOG, new)
        if cut > 0:
            del self.game_log[:cut]
            self.subscribers = {handle: max(0, seen - cut) for handle, seen in self.subscribers.items()}
    
    def subscribe(self):
        """Subscribe a user to the game log."""
        with self.lock:
            handle = str(uuid.uuid4())
            self.subscribers[handle] = len(self.game_log)
            return handle

    def unsubscribe(self, handle: str):
        """Unsubscribe a user from the game log."""
        with self.lock:
            if handle in self.subscribers:
                del self.subscribers[handle]

    def get_new_entries(self, handle: str) -> List[GameLogEntry]:
        """Retrieve new game log entries for a specific user."""
        with self.lock:
            if handle not in self.subscribers:
                raise ValueError(f"Handle '{handle}' is not valid.")

            # Ensure the latest game log is updated
            self.__update_game_log()

            last_seen = self.subscribers[handle]
            new_entries = self.game_log[last_seen:]

            # Update the last seen index for the user
            self.subscribers[handle] = len(self.game_log)

        return new_entries
    
    def has_new_entries(self, handle: str) -> bool:
        """True when lines another subscriber fetched wait for this one. Asks the server nothing."""
        with self.lock:
            return self.subscribers.get(handle, 0) < len(self.game_log)

    def import_log(self, path: Path):
        with self.lock:
            try:
                with open(path, 'r') as f:
                    for line_number, line in enumerate(f, start=1):
                        line = line.strip()
                        if not line:
                            continue
                        if ":" not in line:
                            ArkSaveLogger.warning_log(f"Malformed line {line_number}: '{line}'")
                            continue
                        time_str, message = line.split(":", 1)
                        time_str = time_str.strip()
                        message = message.strip()
                        try:
                            time = datetime.strptime(time_str, "%H:%M:%S")
                        except ValueError:
                            raise ValueError(f"Invalid time format on line {line_number}: '{time_str}'")
                        entry = GameLogEntry(time=time, message=message)
                        self.game_log.append(entry)
                # Sort the game_log chronologically after import
                self.game_log.sort(key=lambda entry: entry.time)
                # Update the last_game_log_entry
                if self.game_log:
                    self.last_game_log_entry = self.game_log[-1]
            except FileNotFoundError:
                ArkSaveLogger.warning_log(f"Log file '{path}' not found.")
                raise FileNotFoundError(f"Log file '{path}' not found.")
            except Exception as e:
                ArkSaveLogger.error_log(f"An error occurred while importing the log: {e}")
                raise ValueError(f"An error occurred while importing the log: {e}")
    
    def export_log(self, path: Path):
        with open(path, 'w') as f:
            for entry in self.game_log:
                f.write(str(entry) + "\n")
