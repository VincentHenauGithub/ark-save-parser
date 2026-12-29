"""The config files of one server (Game.ini, GameUserSettings.ini, Engine.ini), read through the catalog.

>>> cfg = ServerConfig(read_config(LocalFolderSource(folder)))
>>> cfg.get("XPMultiplier")            # typed, from whichever file the catalog says
>>> cfg.set("TamingSpeedMultiplier", 5)
>>> cfg.diff(other)                    # key-level changes per file
>>> cfg.validate()                     # values that do not parse for their type
>>> cfg.beacon()                       # Beacon's stamp: managed keys, last deploy
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from .catalog import ENGINE_INI, GAME_INI, GUS_INI, Catalog, Classified, KeyInfo, default_catalog
from .ini import IniDocument, KeyChange, diff as ini_diff
from .sources import FILES, ConfigFiles
from .ue_struct import StructSyntaxError, parse_struct

BEACON_SECTION = "Beacon"
WORKBENCH_SECTION = "ArkparseWorkbench"


@dataclass
class FileChange(KeyChange):
    file: str = ""

    def to_dict(self) -> dict:
        d = super().to_dict()
        d["file"] = self.file
        return d


@dataclass
class BeaconStamp:
    present: bool
    managed: Dict[str, set] = field(default_factory=dict)   # section (lower) -> key names (lower)
    raw: Dict[str, List[str]] = field(default_factory=dict)  # every key of the [Beacon] sections

    def manages(self, section: Optional[str], key: str) -> bool:
        return key.lower() in self.managed.get((section or "").lower(), set())

    def to_dict(self) -> dict:
        return {"present": self.present, "managed": {s: sorted(k) for s, k in self.managed.items()},
                "raw": self.raw}


class ServerConfig:
    def __init__(self, files: ConfigFiles, catalog: Optional[Catalog] = None):
        self.files = files
        self.catalog = catalog or default_catalog()

    @property
    def game(self) -> IniDocument:
        return self.files.game

    @property
    def gus(self) -> IniDocument:
        return self.files.gus

    @property
    def engine(self) -> IniDocument:
        return self.files.engine

    def doc(self, file: str) -> IniDocument:
        return self.files.doc(file)

    # ------------------------------------------------------------------ lookup
    def info(self, key: str, file: Optional[str] = None, section: Optional[str] = None) -> KeyInfo:
        """The catalog entry for a key name. Ambiguous names prefer the entry the files actually use."""
        found = [k for k in self.catalog.find(key) if k.file != "CommandLine"
                 and (file is None or k.file.lower() == file.lower())
                 and (section is None or k.section.lower() == section.lower())]
        if not found:
            raise KeyError(f"{key} is not in the catalog; use raw()/set_raw() with file and section")
        if len(found) > 1:
            used = [k for k in found if self.doc(k.file).has(k.section, key)]
            if used:
                return used[0]
        return found[0]

    def raw(self, file: str, section: str, key: str) -> Optional[str]:
        return self.doc(file).get(section, key)

    def set_raw(self, file: str, section: str, key: str, value: str) -> None:
        self.doc(file).set(section, key, value)

    def get(self, key: str, default: Any = None, file: Optional[str] = None) -> Any:
        """Typed value of a single key (``default`` when absent). Repeated keys: use :meth:`get_all`."""
        info = self.info(key, file)
        text = self.doc(info.file).get(info.section, key)
        if text is None:
            return default
        return info.parse(text)

    def get_all(self, key: str, file: Optional[str] = None) -> List[Any]:
        info = self.info(key, file)
        return [info.parse(t) for t in self.doc(info.file).get_all(info.section, key)]

    def set(self, key: str, value: Any, file: Optional[str] = None) -> None:
        info = self.info(key, file)
        text = info.format(value)
        problem = info.check(text)
        if problem:
            raise ValueError(f"{key}: {problem}")
        self.doc(info.file).set(info.section, key, text)

    def set_all(self, key: str, values: List[Any], file: Optional[str] = None) -> None:
        info = self.info(key, file)
        self.doc(info.file).set_all(info.section, key, [info.format(v) for v in values])

    def remove(self, key: str, file: Optional[str] = None) -> int:
        info = self.info(key, file)
        return self.doc(info.file).remove(info.section, key)

    def get_indexed(self, key: str) -> Dict[int, float]:
        """``PerLevelStatsMultiplier_Player[i]`` lines as ``{i: value}``."""
        info = self.info(key)
        out = {}
        for k, v in self.doc(info.file).items(info.section):
            base, idx = _split(k)
            if base.lower() == key.lower() and idx is not None and v != "":
                out[idx] = float(v)
        return out

    def set_indexed(self, key: str, index: int, value: Optional[float]) -> None:
        info = self.info(key)
        name = f"{key}[{index}]"
        if value is None:
            self.doc(info.file).remove(info.section, name)
        else:
            self.doc(info.file).set(info.section, name, info.format(value))

    # ------------------------------------------------------------------ whole-file views
    def classify(self) -> List[Classified]:
        return [c for name in FILES for c in self.catalog.classify(name, self.doc(name))]

    def validate(self) -> List[dict]:
        """Problems: values that do not parse for their type, lines with surrounding spaces in structs, ..."""
        out = []
        for c in self.classify():
            if c.problem:
                out.append({"file": c.file, "section": c.section, "key": c.key, "problem": c.problem})
            elif c.kind == "unknown" and c.value.startswith("("):
                try:
                    parse_struct(c.value)
                except (ValueError, StructSyntaxError) as e:
                    out.append({"file": c.file, "section": c.section, "key": c.key, "problem": str(e)})
        return out

    def diff(self, other: "ServerConfig", ignore_case_of_values: bool = True,
             ignore_sections: Tuple[str, ...] = (WORKBENCH_SECTION,)) -> List[FileChange]:
        """Changes from ``other`` (e.g. the live files) to this config, per file. The workbench's own stamp
        section is left out by default: every deploy rewrites it."""
        skip = {s.lower() for s in ignore_sections}
        out = []
        for name in FILES:
            for c in ini_diff(other.doc(name), self.doc(name), ignore_case_of_values):
                if (c.section or "").lower() in skip:
                    continue
                out.append(FileChange(c.section, c.key, c.old, c.new, file=name))
        return out

    def render(self) -> Dict[str, bytes]:
        return {name: self.doc(name).to_bytes() for name in FILES}

    def copy(self) -> "ServerConfig":
        return ServerConfig(self.files.copy(), self.catalog)

    # ------------------------------------------------------------------ other writers
    def beacon(self) -> BeaconStamp:
        managed: Dict[str, set] = {}
        raw: Dict[str, List[str]] = {}
        present = False
        for name in FILES:
            doc = self.doc(name)
            if not doc.has_section(BEACON_SECTION):
                continue
            present = True
            for k, v in doc.items(BEACON_SECTION):
                raw.setdefault(f"{name}:{k}", []).append(v)
                if k.lower() != "managedkeys":
                    continue
                try:
                    s = parse_struct(v)
                except (ValueError, StructSyntaxError):
                    continue
                if not isinstance(s, dict):
                    continue
                section = str(s.find("Section", "") if hasattr(s, "find") else s.get("Section", ""))
                keys = s.find("Keys") if hasattr(s, "find") else s.get("Keys")
                if isinstance(keys, str):  # Beacon writes Keys="A,B,C"
                    keys = [k for k in keys.split(",") if k.strip()]
                if isinstance(keys, (list, tuple)):
                    managed.setdefault(section.lower(), set()).update(str(k).strip().lower() for k in keys)
        return BeaconStamp(present, managed, raw)

    def strip_beacon(self) -> bool:
        """Remove the ``[Beacon]`` sections (the workbench takes over the files, decision D1)."""
        removed = [self.doc(name).remove_section(BEACON_SECTION) for name in FILES]
        return any(removed)

    def stamp(self, when: datetime, deploy_id: str) -> None:
        """Mark the files as written by the workbench (a section of its own; the server ignores it).

        Only Game.ini and GameUserSettings.ini carry the stamp, so a deploy never creates an Engine.ini."""
        for doc in (self.game, self.gus):
            doc.set(WORKBENCH_SECTION, "LastDeploy", when.strftime("%Y-%m-%dT%H:%M:%SZ"))
            doc.set(WORKBENCH_SECTION, "DeployId", deploy_id)

    def workbench_stamp(self) -> Dict[str, Optional[str]]:
        return {"last_deploy": self.game.get(WORKBENCH_SECTION, "LastDeploy"),
                "deploy_id": self.game.get(WORKBENCH_SECTION, "DeployId")}


def _split(key: str) -> Tuple[str, Optional[int]]:
    from .ini import split_index
    return split_index(key)
