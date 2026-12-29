"""The catalog of server configuration keys (``assets/config/keys.json``).

One :class:`KeyInfo` per key: file, section, type, default, group, description, whether it repeats, which
typed model reads it, and the Nitrado panel path for keys Nitrado also writes itself ("deploy both").
Keys that are not in the catalog stay editable as raw text: :meth:`Catalog.classify` tells them apart.

Types: ``bool``, ``int``, ``float``, ``text``, ``struct`` (``(Key=Value,...)``) and ``indexed``
(``Key[i]=value`` with named indices, e.g. stat 7 = Weight).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .ini import IniDocument, split_index
from .ue_struct import StructSyntaxError, parse_struct

ASSET = Path(__file__).resolve().parent.parent / "assets" / "config" / "keys.json"

GAME_INI = "Game.ini"
GUS_INI = "GameUserSettings.ini"
ENGINE_INI = "Engine.ini"
COMMAND_LINE = "CommandLine"


@dataclass(frozen=True)
class KeyInfo:
    file: str
    section: str
    key: str
    type: str
    default: Optional[str] = None
    game: str = "both"
    repeat: bool = False
    group: str = "Server"
    description: str = ""
    example: Optional[str] = None       # what a value does ("2 = twice as fast") or a sample line
    model: Optional[str] = None
    indices: Optional[str] = None
    nitrado_path: Optional[str] = None
    nitrado_inverted: bool = False
    secret: bool = False
    deprecated: bool = False

    @property
    def deploy_both(self) -> bool:
        return self.nitrado_path is not None

    def parse(self, text: Optional[str]) -> Any:
        """The value of one line as Python: bool/int/float/str, a struct, or ``None`` for an empty value."""
        return parse_value(self.type, text)

    def format(self, value: Any) -> str:
        return format_value(self.type, value)

    def check(self, text: Optional[str]) -> Optional[str]:
        """``None`` when ``text`` is a valid value for this key, else what is wrong with it."""
        if text is None:
            return None
        try:
            v = self.parse(text)
        except (ValueError, StructSyntaxError) as e:
            return str(e)
        if self.type == "struct" and text.strip() and not isinstance(v, (dict, list)):
            return "expected a (Key=Value,...) struct"
        if self.type == "struct" and any(c in text for c in "\r\n"):
            return "a struct value must stay on one line"
        return None

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items()}


_TRUE = {"true", "1", "yes", "on"}
_FALSE = {"false", "0", "no", "off", ""}


def parse_value(type_: str, text: Optional[str]) -> Any:
    if text is None:
        return None
    s = text.strip()
    if type_ == "bool":
        low = s.lower()
        if low in _TRUE:
            return True
        if low in _FALSE:
            return False
        raise ValueError(f"not a boolean: {s!r}")
    if type_ == "int":
        if s == "":
            return None
        try:
            return int(s)
        except ValueError:
            f = float(s)  # the server accepts 5.0 for an int
            if not f.is_integer():
                raise ValueError(f"not a whole number: {s!r}")
            return int(f)
    if type_ in ("float", "indexed"):
        if s == "":
            return None
        return float(s)
    if type_ == "struct":
        return parse_struct(s) if s else None
    return text


def format_value(type_: str, value: Any) -> str:
    from .ini import _fmt
    from .ue_struct import write_struct
    if value is None:
        return ""
    if type_ == "bool":
        if isinstance(value, str):
            value = parse_value("bool", value)
        return "True" if value else "False"
    if type_ == "int":
        return str(int(value))
    if type_ in ("float", "indexed"):
        return _fmt(float(value))
    if type_ == "struct" and not isinstance(value, str):
        return write_struct(value)
    return str(value)


@dataclass
class Classified:
    file: str
    section: Optional[str]
    key: str
    value: str
    kind: str                     # known | unknown | client | tool | mod | engine
    info: Optional[KeyInfo] = None
    index: Optional[int] = None
    problem: Optional[str] = None

    def to_dict(self) -> dict:
        return {"file": self.file, "section": self.section, "key": self.key, "value": self.value, "kind": self.kind,
                "index": self.index, "problem": self.problem, "catalog": self.info.to_dict() if self.info else None}


class Catalog:
    def __init__(self, data: dict):
        self.data = data
        self.keys: List[KeyInfo] = [KeyInfo(**{k: v for k, v in e.items() if k in KeyInfo.__dataclass_fields__})
                                    for e in data["keys"]]
        self._by: Dict[Tuple[str, str, str], KeyInfo] = {}
        self._by_name: Dict[str, List[KeyInfo]] = {}
        for k in self.keys:
            self._by[(k.file.lower(), k.section.lower(), k.key.lower())] = k
            self._by_name.setdefault(k.key.lower(), []).append(k)
        self.indices: Dict[str, List[str]] = data.get("indices", {})
        self.groups: List[str] = data.get("groups", [])
        self.client_sections = {s.lower() for s in data.get("client_sections", [])}
        self.tool_sections = {s.lower() for s in data.get("tool_sections", [])}
        self.sections = {f: [s.lower() for s in secs] for f, secs in data.get("files", {}).items()}
        # files whose unlisted sections are plain settings rather than mods (Engine.ini: console variables etc.)
        self.passthrough: Dict[str, str] = {f.lower(): k for f, k in data.get("passthrough", {}).items()}

    @classmethod
    def load(cls, path: Optional[Path] = None) -> "Catalog":
        with open(path or ASSET, encoding="utf-8") as f:
            return cls(json.load(f))

    def __len__(self):
        return len(self.keys)

    def __iter__(self):
        return iter(self.keys)

    def get(self, file: str, section: Optional[str], key: str) -> Optional[KeyInfo]:
        base, _ = split_index(key)
        return self._by.get((file.lower(), (section or "").lower(), base.lower()))

    def find(self, key: str) -> List[KeyInfo]:
        """Every catalog entry with this key name, in any file or section."""
        return list(self._by_name.get(split_index(key)[0].lower(), []))

    def in_group(self, group: str) -> List[KeyInfo]:
        return [k for k in self.keys if k.group == group]

    def deploy_both(self) -> List[KeyInfo]:
        return [k for k in self.keys if k.deploy_both]

    def index_names(self, info: KeyInfo) -> List[str]:
        return self.indices.get(info.indices or "", [])

    def section_kind(self, file: str, section: Optional[str]) -> str:
        s = (section or "").lower()
        if s in self.tool_sections:
            return "tool"
        if s in self.client_sections:
            return "client"
        if s in self.sections.get(file, []):
            return "known"
        return self.passthrough.get(file.lower(), "mod")

    def classify(self, file: str, doc: IniDocument) -> List[Classified]:
        """Every key line of a document, tagged known / unknown / client / tool / mod, with value problems."""
        out = []
        for section, key, value in doc.iter_keys():
            kind = self.section_kind(file, section)
            base, idx = split_index(key)
            info = self.get(file, section, key) if kind == "known" else None
            problem = None
            if kind == "known" and info is None:
                kind = "unknown"
                elsewhere = [k for k in self.find(key) if k.file != COMMAND_LINE]
                if elsewhere:
                    problem = (f"the server reads this key from {elsewhere[0].file} [{elsewhere[0].section}], "
                               f"not from here")
            if info:
                problem = info.check(value)
            out.append(Classified(file, section, key, value, kind, info, idx, problem))
        return out


@lru_cache(maxsize=1)
def default_catalog() -> Catalog:
    return Catalog.load()
