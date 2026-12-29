"""How request lines reach the mod and how its output comes back.

The design leaves the channels to the DevKit spike (see the design doc), so both
ends are settings:

- command: ``script`` (``ScriptCommand``), ``game`` (``GameCommand``) or ``chat``;
- replies: ``direct`` (the RCON response itself), ``log`` (``GetGameLog``) or ``chat`` (``GetChat``).
"""
from __future__ import annotations

from typing import List, Optional, Protocol

from .wire import tag_of

COMMANDS = {"script": "ScriptCommand", "game": "GameCommand"}


class Transport(Protocol):
    def send(self, line: str) -> Optional[str]:
        """Send one request line (without the console command); return the direct
        response text, if the channel gives one."""

    def read(self) -> List[str]:
        """New output lines since the last call."""


class RconTransport:
    """Over RCON with arkparse's `RconApi` (or anything with ``send_cmd(str) -> str``)."""

    def __init__(self, rcon, command: str = "script", replies: str = "log", chat_prefix: str = "",
                 chat_lines: bool = False):
        if command not in COMMANDS and command != "chat":
            raise ValueError(f"command is one of {sorted(COMMANDS) + ['chat']}")
        if replies not in ("direct", "log", "chat"):
            raise ValueError("replies is one of direct, log, chat")
        self.rcon = rcon
        self.command = command
        self.replies = replies
        self.chat_prefix = chat_prefix
        self.chat_lines = chat_lines      # also hand out player chat as "[CHAT] <sender>: <text>" (ArkparseShop /shop)
        self._pending: List[str] = []

    def send(self, line: str) -> Optional[str]:
        if self.command == "chat":
            response = self.rcon.send_cmd(f"ServerChat {self.chat_prefix}{line}")
        else:
            response = self.rcon.send_cmd(f"{COMMANDS[self.command]} {line}")
        if response and self.replies == "direct":
            self._pending.extend(response.splitlines())
        return response

    def waiting(self) -> bool:
        """Lines are here already, fetched by another reader of the same `RconApi`: `read` gives them without a wait."""
        handle = getattr(self, "_handle", None)
        return bool(self._pending) or handle is not None and hasattr(self.rcon, "has_new_entries") and self.rcon.has_new_entries(handle)

    def read(self) -> List[str]:
        out, self._pending = self._pending, []
        if self.replies == "log" and hasattr(self.rcon, "subscribe"):
            # RconApi keeps the game log and hands each subscriber its new entries; calling
            # GetGameLog directly would take the lines away from every other reader (arkmgr).
            if getattr(self, "_handle", None) is None:
                self._handle = self.rcon.subscribe()
            for e in self.rcon.get_new_entries(self._handle):
                who = getattr(e, "message_prefix", "")                  # GameLogEntry cuts the sender off a chat or server message
                if not who:
                    if tag_of(e.message):                               # what follows a sender is never the mod's
                        out.append(f"{e.time} {e.message}")
                elif self.chat_lines and getattr(e, "type", None) == 2:  # GameLogEntry.EntryType.PLAYER
                    out.append(f"{e.time} [CHAT] {who}: {e.message}")
            return out
        elif self.replies in ("log", "chat"):
            text = self.rcon.send_cmd("GetGameLog" if self.replies == "log" else "GetChat")
            for line in (text or "").splitlines():
                out.append(line.removeprefix("SERVER: ") if self.replies == "chat" else line)   # the mod speaks as the server there
        return [line for line in out if tag_of(line)]                 # bridge and shop
