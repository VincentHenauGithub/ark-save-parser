"""Unreal ``ImportText`` struct syntax, as used by structured ini values.

Examples of what it reads::

    (ItemClassString="PrimalItemConsumable_Honey_C",Quantity=(MaxItemQuantity=50,bIgnoreMultiplier=true))
    (EngramClassName="EngramEntry_Campfire_C",LevelToAutoUnlock=0)
    (ItemEntries=,SetName="Empty")                                  # empty value (DevKit export)
    Items=(BlueprintGeneratedClass'/Game/.../PrimalItem_X.PrimalItem_X_C')   # class reference
    NSLOCTEXT("ns","key","Text")                                      # call-like atoms are kept as raw text

Values become:

- :class:`Struct` for ``(Key=Value,...)`` (an ordered dict),
- :class:`Tuple_` for ``(Value,Value,...)`` (a list),
- :class:`Quoted` for ``"text"``,
- :class:`Atom` for bare words, numbers and class paths (a ``str`` that remembers its spelling; use
  :func:`to_number` / :func:`to_bool`),
- ``None`` for an empty value (``Key=,``).

With ``typed=True`` (the default) bare atoms that look like numbers or booleans are converted to ``int``,
``float`` and ``bool``. :func:`write_struct` writes the canonical form: no spaces, booleans as ``True`` /
``False``, floats without trailing zeros.
"""
from __future__ import annotations

from typing import Any, Optional


class Struct(dict):
    """``(Key=Value,...)``: an ordered mapping. Lookups with :meth:`find` ignore case."""

    def find(self, key: str, default=None):
        for k, v in self.items():
            if k.lower() == key.lower():
                return v
        return default

    def key_of(self, key: str) -> Optional[str]:
        for k in self:
            if k.lower() == key.lower():
                return k
        return None


class Tuple_(list):
    """``(Value,Value,...)``: values without keys."""


class Quoted(str):
    """A string written in double quotes."""


class Atom(str):
    """A bare word as written: a number, a boolean, ``None``, an enum value or a class path."""


class StructSyntaxError(ValueError):
    pass


def to_number(v, default=None):
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, (int, float)):
        return v
    if v is None:
        return default
    s = str(v).strip()
    try:
        return int(s)
    except ValueError:
        pass
    try:
        return float(s)
    except ValueError:
        return default


def to_bool(v, default=False):
    if isinstance(v, bool):
        return v
    if v is None:
        return default
    if isinstance(v, (int, float)):
        return v != 0
    s = str(v).strip().lower()
    if s in ("true", "1", "yes"):
        return True
    if s in ("false", "0", "no", ""):
        return False
    return default


def _typed_atom(s: str):
    low = s.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    try:
        return int(s)
    except ValueError:
        pass
    try:
        f = float(s)
        if low in ("nan", "inf", "-inf", "infinity", "-infinity"):
            return Atom(s)
        return f
    except ValueError:
        return Atom(s)


class _Parser:
    def __init__(self, text: str, typed: bool):
        self.t = text
        self.i = 0
        self.typed = typed

    def err(self, msg):
        near = self.t[max(0, self.i - 20):self.i + 30]
        raise StructSyntaxError(f"{msg} at {self.i} near {near!r}")

    def ws(self):
        while self.i < len(self.t) and self.t[self.i] in " \t\r\n":
            self.i += 1

    def peek(self) -> str:
        self.ws()
        return self.t[self.i] if self.i < len(self.t) else ""

    def value(self):
        c = self.peek()
        if c == "(":
            return self.group()
        if c == '"':
            return self.quoted()
        if c in (",", ")", ""):
            return None  # empty value
        return self.atom()

    def quoted(self) -> Quoted:
        assert self.t[self.i] == '"'
        self.i += 1
        out = []
        while self.i < len(self.t):
            c = self.t[self.i]
            if c == "\\" and self.i + 1 < len(self.t):
                out.append(self.t[self.i:self.i + 2])
                self.i += 2
                continue
            if c == '"':
                self.i += 1
                return Quoted("".join(out))
            out.append(c)
            self.i += 1
        self.err("unterminated string")

    def atom(self):
        start = self.i
        depth = 0
        while self.i < len(self.t):
            c = self.t[self.i]
            if c == "'":  # Class'/Path.Path_C' or Class'"/Path"'
                end = self.t.find("'", self.i + 1)
                if end < 0:
                    self.err("unterminated class path")
                self.i = end + 1
                continue
            if c == '"' and depth:
                end = self.t.find('"', self.i + 1)
                self.i = (end if end >= 0 else len(self.t) - 1) + 1
                continue
            if c == "(":
                if self.i == start:
                    break
                depth += 1  # NSLOCTEXT(...) and other call-like atoms
            elif c == ")":
                if depth == 0:
                    break
                depth -= 1
            elif c in ",=" and depth == 0:
                break
            self.i += 1
        raw = self.t[start:self.i].strip()
        if not raw:
            self.err("expected a value")
        return _typed_atom(raw) if self.typed and "(" not in raw and "'" not in raw else Atom(raw)

    def _key_ahead(self) -> bool:
        """Is the next item ``Key=``? (a key is a bare word, possibly with an index, followed by '=')."""
        j = self.i
        while j < len(self.t) and self.t[j] in " \t\r\n":
            j += 1
        k = j
        while k < len(self.t) and (self.t[k].isalnum() or self.t[k] in "_[]."):
            k += 1
        if k == j:
            return False
        while k < len(self.t) and self.t[k] in " \t":
            k += 1
        return k < len(self.t) and self.t[k] == "="

    def group(self):
        assert self.t[self.i] == "("
        self.i += 1
        if self.peek() == ")":
            self.i += 1
            return Tuple_()
        keyed = self._key_ahead()
        out = Struct() if keyed else Tuple_()
        while True:
            if keyed:
                if not self._key_ahead():
                    self.err("expected Key=")
                self.ws()
                start = self.i
                while self.t[self.i] != "=":
                    self.i += 1
                key = self.t[start:self.i].strip()
                self.i += 1
                out[key] = self.value()
            else:
                out.append(self.value())
            c = self.peek()
            if c == ")":
                self.i += 1
                return out
            if c != ",":
                self.err("expected , or )")
            self.i += 1
            if self.peek() == ")":  # trailing comma
                self.i += 1
                return out


def parse_struct(text: str, typed: bool = True) -> Any:
    """Parse one value in ``ImportText`` syntax (usually a ``(...)`` struct)."""
    p = _Parser(text, typed)
    v = p.value()
    if p.peek() != "":
        p.err("trailing text after the value")
    return v


def fmt_number(x) -> str:
    if isinstance(x, bool):
        return "True" if x else "False"
    if isinstance(x, int):
        return str(x)
    if float(x).is_integer():
        return str(int(x)) if abs(x) < 1e15 else f"{x:.1f}"
    s = repr(float(x))
    if "e" in s or "E" in s:
        s = f"{x:.12f}".rstrip("0").rstrip(".")
    return s if s not in ("", "-0") else "0"


def write_struct(v) -> str:
    """The canonical text of a value: no spaces, ``True``/``False``, shortest float spelling."""
    if v is None:
        return ""
    if isinstance(v, Struct) or (isinstance(v, dict) and not isinstance(v, Tuple_)):
        return "(" + ",".join(f"{k}={write_struct(x)}" for k, x in v.items()) + ")"
    if isinstance(v, (Tuple_, list, tuple)):
        return "(" + ",".join(write_struct(x) for x in v) + ")"
    if isinstance(v, Quoted):
        return '"' + v + '"'
    if isinstance(v, (bool, int, float)):
        return fmt_number(v)
    return str(v)


def class_name(ref) -> str:
    """The class name in any spelling of a class reference.

    ``BlueprintGeneratedClass'/Game/X/PrimalItem_Y.PrimalItem_Y_C'``, ``"/Game/X/PrimalItem_Y.PrimalItem_Y_C"``,
    ``PrimalItem_Y_C`` and ``PrimalItem_Y`` all give ``PrimalItem_Y_C``. ``None`` and ``"None"`` give ``""``.
    """
    if ref is None:
        return ""
    s = str(ref).strip()
    if s in ("", "None"):
        return ""
    if "'" in s:
        s = s.split("'", 1)[1].rsplit("'", 1)[0]
    s = s.strip().strip('"')
    s = s.rsplit(".", 1)[-1].rsplit("/", 1)[-1]
    return s if s.endswith("_C") else s + "_C"


def class_path(ref) -> str:
    """The asset path inside a class reference (``/Game/.../X.X_C``), or ``""`` when it has none."""
    if ref is None:
        return ""
    s = str(ref).strip()
    if "'" in s:
        s = s.split("'", 1)[1].rsplit("'", 1)[0]
    s = s.strip().strip('"')
    return s if s.startswith("/") else ""
