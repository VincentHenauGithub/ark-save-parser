"""A small base for typed ini struct values.

A model declares its fields as ``Field(ini_name, kind, default, aliases)``. ``parse`` reads the struct text
(case-insensitive, aliases accepted), ``to_ini`` writes the canonical text, and unknown keys survive in
``extra``. ``kind`` is one of ``str`` (quoted), ``name`` (bare word), ``class`` (class string, quoted),
``float``, ``int``, ``bool``, ``classes`` (list of class strings), ``floats``, ``struct`` (kept as parsed)
or a nested model class (``list`` of it when ``many=True``).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar, Dict, List, Optional, Tuple, Type

from ..ue_struct import (Atom, Quoted, Struct, StructSyntaxError, Tuple_, class_name, parse_struct, to_bool,
                         to_number, write_struct)


@dataclass(frozen=True)
class Field:
    ini: str
    kind: Any = "str"
    default: Any = None
    aliases: Tuple[str, ...] = ()
    many: bool = False
    always: bool = True   # written even when equal to the default


class StructModel:
    FIELDS: ClassVar[Dict[str, Field]] = {}
    KEYS: ClassVar[Tuple[str, ...]] = ()   # ini keys this model reads

    def __init__(self, **kw):
        self.extra: Dict[str, Any] = kw.pop("extra", None) or {}
        for attr, f in self.FIELDS.items():
            v = kw.pop(attr, _MISSING)
            if v is _MISSING:
                v = [] if f.many or f.kind in ("classes", "floats") else f.default
            setattr(self, attr, _coerce(f, v))
        if kw:
            raise TypeError(f"{type(self).__name__}: unknown fields {sorted(kw)}")

    # ---- struct <-> model
    @classmethod
    def from_struct(cls, s: dict):
        d = Struct(s)
        kw = {}
        for attr, f in cls.FIELDS.items():
            for name in (f.ini,) + f.aliases:
                k = d.key_of(name)
                if k is not None:
                    kw[attr] = _read(f, d.pop(k))
                    break
        kw["extra"] = dict(d)
        return cls(**kw)

    def to_struct(self) -> Struct:
        s = Struct()
        for attr, f in self.FIELDS.items():
            v = getattr(self, attr)
            if not f.always and v == (f.default if not (f.many or f.kind in ("classes", "floats")) else []):
                continue
            if v is None:
                continue
            s[f.ini] = _write(f, v)
        s.update(self.extra)
        return s

    @classmethod
    def parse(cls, text: str):
        """Read the value part of an ini line (``(...)``), or the whole ``Key=(...)`` line."""
        text = text.strip()
        if not text.startswith("(") and "=" in text:
            text = text.split("=", 1)[1]
        v = parse_struct(text)
        if not isinstance(v, dict):
            raise StructSyntaxError(f"{cls.__name__}: expected a (Key=Value,...) struct")
        return cls.from_struct(v)

    def to_ini(self) -> str:
        return write_struct(self.to_struct())

    def line(self, key: Optional[str] = None) -> str:
        return f"{key or self.KEYS[0]}={self.to_ini()}"

    # ---- JSON for the UI
    def to_dict(self) -> dict:
        out = {}
        for attr, f in self.FIELDS.items():
            v = getattr(self, attr)
            if isinstance(f.kind, type) and issubclass(f.kind, StructModel):
                v = [x.to_dict() for x in v] if f.many else (v.to_dict() if v is not None else None)
            elif isinstance(v, (list, tuple)):
                v = [str(x) if isinstance(x, str) else x for x in v]
            elif isinstance(v, str):
                v = str(v)
            elif isinstance(v, dict):
                v = write_struct(v)
            out[attr] = v
        out["extra"] = {k: write_struct(v) for k, v in self.extra.items()}
        return out

    @classmethod
    def from_dict(cls, d: dict):
        kw = {}
        for attr, f in cls.FIELDS.items():
            if attr not in d:
                continue
            v = d[attr]
            if isinstance(f.kind, type) and issubclass(f.kind, StructModel):
                v = [f.kind.from_dict(x) for x in v] if f.many else (f.kind.from_dict(v) if v else None)
            elif f.kind == "struct" and isinstance(v, str):
                v = parse_struct(v) if v else None
            kw[attr] = v
        kw["extra"] = {k: (parse_struct(v) if v else None) for k, v in (d.get("extra") or {}).items()}
        return cls(**kw)

    def __eq__(self, other):
        return type(self) is type(other) and self.to_ini() == other.to_ini()

    def __repr__(self):
        return f"{type(self).__name__}({self.to_ini()})"

    def validate(self) -> List[str]:
        return []


_MISSING = object()


def _coerce(f: Field, v):
    if v is None:
        return None
    k = f.kind
    if isinstance(k, type) and issubclass(k, StructModel):
        if f.many:
            return [x if isinstance(x, k) else k.from_dict(x) for x in v]
        return v if isinstance(v, k) else k.from_dict(v)
    if k == "float":
        return float(v)
    if k == "int":
        return int(float(v))
    if k == "bool":
        return to_bool(v)
    if k == "class":
        return class_name(v)
    if k == "classes":
        return [class_name(x) for x in v if class_name(x)]
    if k == "floats":
        return [float(x) for x in v]
    if k in ("str", "name"):
        return str(v)
    return v


def _read(f: Field, v):
    k = f.kind
    if isinstance(k, type) and issubclass(k, StructModel):
        if f.many:
            return [k.from_struct(x) for x in _as_list(v) if isinstance(x, dict)]
        return k.from_struct(v) if isinstance(v, dict) else None
    if k in ("float", "int"):
        n = to_number(v, None)
        return f.default if n is None else n
    if k == "bool":
        return to_bool(v, f.default or False)
    if k in ("classes", "floats"):
        return _as_list(v)
    if v is None:
        return f.default
    return v


def _write(f: Field, v):
    k = f.kind
    if isinstance(k, type) and issubclass(k, StructModel):
        return Tuple_(x.to_struct() for x in v) if f.many else v.to_struct()
    if k == "str":
        return Quoted(v)
    if k == "class":
        return Quoted(v)
    if k == "name":
        return Atom(v)
    if k == "classes":
        return Tuple_(Quoted(x) for x in v)
    if k == "floats":
        return Tuple_(float(x) for x in v)
    if k == "float":
        return float(v)
    if k == "int":
        return int(v)
    if k == "bool":
        return bool(v)
    return v


def _as_list(v) -> list:
    if v is None:
        return []
    return list(v) if isinstance(v, (list, tuple)) else [v]


REGISTRY: Dict[str, Type[StructModel]] = {}


def register(cls):
    REGISTRY[cls.__name__] = cls
    return cls
