"""Where a server's Game.ini, GameUserSettings.ini and Engine.ini come from and go to.

A source reads and writes whole files as bytes. :func:`read_config` turns them into a :class:`ConfigFiles`
(one :class:`~arkparse.config.ini.IniDocument` per file plus when each was last changed), :func:`write_config` writes
documents back. Sources:

- :class:`LocalFolderSource`: a folder holding the files (a local server, a snapshot, a draft).
- :class:`FtpSource`: the server over FTP, through :class:`arkparse.ftp.ArkFtpClient`.
- :class:`MemorySource`: files held in memory, for tests and the workbench's fake server.

The workbench adds a source for Nitrado's file API on top of the same small interface.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, Optional, Protocol, Tuple

from .ini import IniDocument

GAME_INI = "Game.ini"
GUS_INI = "GameUserSettings.ini"
ENGINE_INI = "Engine.ini"
FILES = (GAME_INI, GUS_INI, ENGINE_INI)  # Engine.ini is often missing: it then reads as an empty document

GAME_SECTION = "/script/shootergame.shootergamemode"
SERVER_SECTION = "ServerSettings"


class ConfigSource(Protocol):
    name: str

    def read_file(self, file_name: str) -> Tuple[bytes, Optional[datetime]]:
        """The file's bytes and its last change (UTC), or ``FileNotFoundError``."""

    def write_file(self, file_name: str, data: bytes) -> None:
        """Replace the whole file."""


@dataclass
class ConfigFiles:
    game: IniDocument
    gus: IniDocument
    modified: Dict[str, Optional[datetime]] = field(default_factory=dict)
    raw: Dict[str, bytes] = field(default_factory=dict)  # the bytes as read, to detect later changes
    source: str = ""
    engine: Optional[IniDocument] = None

    def __post_init__(self):
        if self.engine is None:
            self.engine = IniDocument.parse(b"")
        self.raw.setdefault(ENGINE_INI, b"")

    def doc(self, file_name: str) -> IniDocument:
        n = _norm(file_name)
        if n == _norm(GAME_INI):
            return self.game
        if n == _norm(GUS_INI):
            return self.gus
        if n == _norm(ENGINE_INI):
            return self.engine
        raise KeyError(f"not a server config file: {file_name}")

    def docs(self) -> Dict[str, IniDocument]:
        return {GAME_INI: self.game, GUS_INI: self.gus, ENGINE_INI: self.engine}

    def changed_files(self) -> Dict[str, bytes]:
        """Files whose current text differs from what was read."""
        out = {}
        for name, doc in self.docs().items():
            data = doc.to_bytes()
            if data != self.raw.get(name):
                out[name] = data
        return out

    def copy(self) -> "ConfigFiles":
        return ConfigFiles(self.game.copy(), self.gus.copy(), dict(self.modified), dict(self.raw), self.source,
                           self.engine.copy())


def _norm(name: str) -> str:
    return name.lower().rsplit("/", 1)[-1].rsplit("\\", 1)[-1]


def read_config(source: ConfigSource, missing_ok: bool = True) -> ConfigFiles:
    """Read the config files from ``source``. A missing file becomes an empty document when ``missing_ok``."""
    docs, modified, raw = {}, {}, {}
    for name in FILES:
        try:
            data, when = source.read_file(name)
        except FileNotFoundError:
            if not missing_ok:
                raise
            data, when = b"", None
        raw[name] = data
        modified[name] = when
        docs[name] = IniDocument.parse(data)
    return ConfigFiles(docs[GAME_INI], docs[GUS_INI], modified, raw, getattr(source, "name", ""), docs[ENGINE_INI])


def write_config(source: ConfigSource, files: ConfigFiles, only: Optional[Iterable[str]] = None) -> Dict[str, int]:
    """Write documents to ``source``: by default only the files whose text changed. Returns bytes written per file."""
    wanted = {_norm(n) for n in only} if only is not None else None
    out = {}
    changed = files.changed_files() if wanted is None else {n: d.to_bytes() for n, d in files.docs().items()}
    for name, data in changed.items():
        if wanted is not None and _norm(name) not in wanted:
            continue
        source.write_file(name, data)
        out[name] = len(data)
    return out


class LocalFolderSource:
    """A folder with the config files (``.../Saved/Config/WindowsServer`` or a snapshot)."""

    def __init__(self, folder, name: Optional[str] = None):
        self.folder = Path(folder)
        self.name = name or f"folder:{self.folder}"

    def path(self, file_name: str) -> Path:
        return self.folder / file_name

    def read_file(self, file_name: str):
        p = self.path(file_name)
        if not p.exists():
            raise FileNotFoundError(str(p))
        when = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc)
        return p.read_bytes(), when

    def write_file(self, file_name: str, data: bytes) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        p = self.path(file_name)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, p)


class FtpSource:
    """The server's config folder over FTP. ``client`` is a connected :class:`arkparse.ftp.ArkFtpClient`."""

    def __init__(self, client, name: str = "ftp"):
        self.client = client
        self.name = name

    def read_file(self, file_name: str):
        import ftplib
        try:
            return self.client.read_ini(file_name)
        except ftplib.error_perm as e:
            if str(e).startswith("550"):
                raise FileNotFoundError(file_name) from e
            raise

    def write_file(self, file_name: str, data: bytes) -> None:
        self.client.write_ini(file_name, data)


class MemorySource:
    """Files in a dict; records every write in ``writes`` (used by tests and the fake server)."""

    def __init__(self, files: Optional[Dict[str, bytes]] = None, name: str = "memory"):
        self.files: Dict[str, bytes] = dict(files or {})
        self.modified: Dict[str, datetime] = {}
        self.writes: list = []
        self.name = name

    def read_file(self, file_name: str):
        if file_name not in self.files:
            raise FileNotFoundError(file_name)
        return self.files[file_name], self.modified.get(file_name)

    def write_file(self, file_name: str, data: bytes) -> None:
        self.files[file_name] = bytes(data)
        self.modified[file_name] = datetime.now(timezone.utc)
        self.writes.append((file_name, len(data)))
