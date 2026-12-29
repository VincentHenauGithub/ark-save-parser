"""A lossless ini document for ARK's Game.ini and GameUserSettings.ini.

ARK (Unreal) ini files are simple, but several of their habits break ordinary ini readers:

- The same key can repeat in one section (``ConfigOverrideItemMaxQuantity=...`` once per item).
- Keys can carry an index (``PerLevelStatsMultiplier_Player[7]=...``).
- Section and key names match without regard to case; the server itself rewrites ``False`` as ``false``.
- Mod sections and client sections must survive untouched.

:class:`IniDocument` keeps every line as it was read (text, line ending, BOM, missing final newline), so a
document that was not edited renders byte for byte as the input. Edits only touch the lines they change:
``set`` rewrites one line in place, a new key goes after the last key of its section, a new section goes
at the end.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Iterator, List, Optional, Tuple

BOM = "﻿"
_INDEX = re.compile(r"^(?P<base>[^\[\]]+)\[(?P<index>\d+)\]$")


def split_index(key: str) -> Tuple[str, Optional[int]]:
    """``PerLevelStatsMultiplier_Player[7]`` -> ``("PerLevelStatsMultiplier_Player", 7)``; no index -> ``None``."""
    m = _INDEX.match(key.strip())
    if not m:
        return key.strip(), None
    return m.group("base"), int(m.group("index"))


def _same(a: Optional[str], b: Optional[str]) -> bool:
    if a is None or b is None:
        return a is b
    return a.strip().lower() == b.strip().lower()


@dataclass
class Line:
    """One physical line. ``kind`` is ``section``, ``key``, ``comment``, ``blank`` or ``other``."""

    text: str          # without the line ending
    eol: str = "\n"    # "\r\n", "\n", "\r" or "" (last line without a newline)
    kind: str = "other"
    name: str = ""     # section name or key, as written
    value: str = ""    # raw value of a key line (everything after the first '=')

    @classmethod
    def parse(cls, text: str, eol: str) -> "Line":
        s = text.strip()
        if not s:
            return cls(text, eol, "blank")
        if s[0] in ";#":
            return cls(text, eol, "comment")
        if s.startswith("[") and s.endswith("]") and "=" not in s:
            return cls(text, eol, "section", s[1:-1].strip())
        if "=" in text:
            key, value = text.split("=", 1)
            if key.strip():
                return cls(text, eol, "key", key.strip(), value)
        return cls(text, eol, "other")

    @property
    def key(self) -> str:
        return self.name


@dataclass
class Section:
    """A view on one section of a document: ``name`` is ``None`` for lines before the first header."""

    doc: "IniDocument"
    name: Optional[str]
    start: int  # index of the header line, or 0 for the preamble
    end: int    # index after the section's last line

    def lines(self) -> List[Line]:
        return self.doc.lines[self.start:self.end]

    def items(self) -> List[Tuple[str, str]]:
        return [(ln.name, ln.value) for ln in self.lines() if ln.kind == "key"]

    def keys(self) -> List[str]:
        return [ln.name for ln in self.lines() if ln.kind == "key"]


class IniDocument:
    """Lines of an ini file, with section-aware, case-insensitive get/set that preserves everything else."""

    def __init__(self, lines: Optional[List[Line]] = None, bom: bool = False, newline: str = "\n"):
        self.lines: List[Line] = lines or []
        self.bom = bom
        self.newline = newline  # used for lines this document adds

    # ------------------------------------------------------------------ read / write
    @classmethod
    def parse(cls, data) -> "IniDocument":
        """Read text or bytes (UTF-8, with or without BOM; UTF-16 with BOM also works)."""
        if isinstance(data, (bytes, bytearray)):
            raw = bytes(data)
            if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
                text = raw.decode("utf-16")
                doc = cls._from_text(text)
                doc._utf16 = True
                return doc
            text = raw.decode("utf-8")
        else:
            text = data
        return cls._from_text(text)

    @classmethod
    def _from_text(cls, text: str) -> "IniDocument":
        bom = text.startswith(BOM)
        if bom:
            text = text[1:]
        lines: List[Line] = []
        for m in re.finditer(r"([^\r\n]*)(\r\n|\n|\r|$)", text):
            body, eol = m.group(1), m.group(2)
            if not body and not eol:
                break
            lines.append(Line.parse(body, eol))
        crlf = sum(1 for ln in lines if ln.eol == "\r\n")
        lf = sum(1 for ln in lines if ln.eol == "\n")
        return cls(lines, bom, "\r\n" if crlf > lf else "\n")

    @classmethod
    def read(cls, path) -> "IniDocument":
        with open(path, "rb") as f:
            return cls.parse(f.read())

    def to_text(self) -> str:
        return (BOM if self.bom else "") + "".join(ln.text + ln.eol for ln in self.lines)

    def to_bytes(self) -> bytes:
        text = self.to_text()
        if getattr(self, "_utf16", False):
            return text.encode("utf-16")
        return text.encode("utf-8")

    def write(self, path) -> None:
        with open(path, "wb") as f:
            f.write(self.to_bytes())

    def copy(self) -> "IniDocument":
        doc = IniDocument([Line(ln.text, ln.eol, ln.kind, ln.name, ln.value) for ln in self.lines],
                          self.bom, self.newline)
        if getattr(self, "_utf16", False):
            doc._utf16 = True
        return doc

    def __str__(self) -> str:
        return self.to_text()

    # ------------------------------------------------------------------ sections
    def sections(self) -> List[Section]:
        out: List[Section] = []
        cur_name: Optional[str] = None
        cur_start = 0
        for i, ln in enumerate(self.lines):
            if ln.kind == "section":
                if i > 0 or cur_name is not None:
                    out.append(Section(self, cur_name, cur_start, i))
                cur_name, cur_start = ln.name, i
        if self.lines or cur_name is not None:
            out.append(Section(self, cur_name, cur_start, len(self.lines)))
        # drop an empty preamble
        return [s for s in out if s.name is not None or any(ln.kind != "blank" for ln in s.lines())]

    def section_names(self) -> List[str]:
        """Section names in order, each once (case-insensitive)."""
        out, seen = [], set()
        for s in self.sections():
            if s.name is not None and s.name.lower() not in seen:
                seen.add(s.name.lower())
                out.append(s.name)
        return out

    def section(self, name: Optional[str]) -> Optional[Section]:
        """The first section with this name (case-insensitive); ``None`` names the preamble."""
        for s in self.sections():
            if _same(s.name, name):
                return s
        return None

    def has_section(self, name: str) -> bool:
        return self.section(name) is not None

    def add_section(self, name: str) -> Section:
        found = self.section(name)
        if found:
            return found
        nl = self.newline
        if self.lines:
            last = self.lines[-1]
            if not last.eol:
                last.eol = nl
            if last.kind != "blank":
                self.lines.append(Line("", nl, "blank"))
        self.lines.append(Line(f"[{name}]", nl, "section", name))
        return self.section(name)

    def remove_section(self, name: str) -> bool:
        s = self.section(name)
        if not s:
            return False
        end = s.end
        del self.lines[s.start:end]
        # collapse the blank line the section left behind
        i = s.start
        if 0 < i <= len(self.lines) and self.lines[i - 1].kind == "blank" and (
                i == len(self.lines) or self.lines[i].kind == "blank"):
            del self.lines[i - 1]
        return True

    def section_text(self, name: Optional[str]) -> str:
        """The raw text of a section, header included."""
        s = self.section(name)
        return "".join(ln.text + ln.eol for ln in s.lines()) if s else ""

    def replace_section_text(self, name: str, text: str) -> None:
        """Replace a whole section (header included) with raw text, or append it when missing."""
        new = IniDocument.parse(text).lines
        s = self.section(name)
        if s:
            if new and not new[-1].eol:
                new[-1].eol = self.newline
            self.lines[s.start:s.end] = new
        else:
            if self.lines and not self.lines[-1].eol:
                self.lines[-1].eol = self.newline
            if self.lines and self.lines[-1].kind != "blank":
                self.lines.append(Line("", self.newline, "blank"))
            self.lines.extend(new)

    # ------------------------------------------------------------------ keys
    def sections_named(self, name: Optional[str]) -> List[Section]:
        """Every section with this name: Unreal merges repeated headers into one section."""
        return [s for s in self.sections() if _same(s.name, name)]

    def _key_lines(self, section: Optional[str], key: str) -> List[int]:
        return [i for s in self.sections_named(section) for i in range(s.start, s.end)
                if self.lines[i].kind == "key" and _same(self.lines[i].name, key)]

    def get(self, section: Optional[str], key: str, default: Optional[str] = None) -> Optional[str]:
        """The value of the key's first line, without surrounding whitespace."""
        idx = self._key_lines(section, key)
        return self.lines[idx[0]].value.strip() if idx else default

    def get_all(self, section: Optional[str], key: str) -> List[str]:
        return [self.lines[i].value.strip() for i in self._key_lines(section, key)]

    def has(self, section: Optional[str], key: str) -> bool:
        return bool(self._key_lines(section, key))

    def items(self, section: Optional[str]) -> List[Tuple[str, str]]:
        return [(k, v.strip()) for s in self.sections_named(section) for k, v in s.items()]

    def iter_keys(self) -> Iterator[Tuple[Optional[str], str, str]]:
        """Every key line as ``(section, key, value)``."""
        for s in self.sections():
            for k, v in s.items():
                yield s.name, k, v.strip()

    def _set_line(self, i: int, value: str) -> None:
        ln = self.lines[i]
        if ln.value.strip() == str(value) and ln.value == ln.value.strip():
            return
        self.lines[i] = Line(f"{ln.name}={value}", ln.eol, "key", ln.name, str(value))

    def _insert_at(self, section: str) -> int:
        """Where a new key goes: after the section's last non-blank line."""
        found = self.sections_named(section)
        s = found[0] if found else self.add_section(section)
        i = s.end
        while i > s.start + 1 and self.lines[i - 1].kind == "blank":
            i -= 1
        if i > 0 and not self.lines[i - 1].eol:
            self.lines[i - 1].eol = self.newline
        return i

    def set(self, section: str, key: str, value) -> None:
        """Set a single-valued key: rewrite its first line (extra repeats are removed) or add it."""
        value = _fmt(value)
        idx = self._key_lines(section, key)
        if idx:
            self._set_line(idx[0], value)
            for i in reversed(idx[1:]):
                del self.lines[i]
            return
        i = self._insert_at(section)
        self.lines.insert(i, Line(f"{key}={value}", self.newline, "key", key, value))

    def add(self, section: str, key: str, value) -> None:
        """Add one more line for a repeated key, after the key's last line (or the section's end)."""
        value = _fmt(value)
        idx = self._key_lines(section, key)
        i = idx[-1] + 1 if idx else self._insert_at(section)
        name = self.lines[idx[0]].name if idx else key
        self.lines.insert(i, Line(f"{name}={value}", self.newline, "key", name, value))

    def set_all(self, section: str, key: str, values: Iterable) -> None:
        """Make a repeated key hold exactly ``values``: lines are rewritten in place, extras removed or added."""
        values = [_fmt(v) for v in values]
        idx = self._key_lines(section, key)
        for i, v in zip(idx, values):
            self._set_line(i, v)
        if len(idx) > len(values):
            for i in reversed(idx[len(values):]):
                del self.lines[i]
        elif len(values) > len(idx):
            for v in values[len(idx):]:
                self.add(section, key, v)

    def remove(self, section: Optional[str], key: str) -> int:
        """Remove every line of a key; returns how many were removed."""
        idx = self._key_lines(section, key)
        for i in reversed(idx):
            del self.lines[i]
        return len(idx)


def _fmt(value) -> str:
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        s = repr(value)
        if "e" in s or "E" in s:
            s = f"{value:.12f}".rstrip("0").rstrip(".")
        return s
    return str(value)


# ---------------------------------------------------------------------- diff

@dataclass
class KeyChange:
    section: Optional[str]
    key: str
    old: List[str]
    new: List[str]

    @property
    def kind(self) -> str:
        if not self.old:
            return "added"
        if not self.new:
            return "removed"
        return "changed"

    def to_dict(self) -> dict:
        return {"section": self.section, "key": self.key, "kind": self.kind, "old": self.old, "new": self.new}


def diff(old: IniDocument, new: IniDocument, ignore_case_of_values: bool = False) -> List[KeyChange]:
    """Key-level differences between two documents, by section and key (case-insensitive), in ``new``'s order.

    Repeated keys compare as lists. ``ignore_case_of_values`` treats ``False`` and ``false`` as equal, which is
    how the server reads them.
    """
    def collect(doc: IniDocument):
        out = {}
        order = []
        for sec, key, value in doc.iter_keys():
            k = ((sec or "").lower(), key.lower())
            if k not in out:
                out[k] = (sec, key, [])
                order.append(k)
            out[k][2].append(value)
        return out, order

    a, a_order = collect(old)
    b, b_order = collect(new)

    def norm(vals):
        return [v.lower() for v in vals] if ignore_case_of_values else vals

    changes: List[KeyChange] = []
    for k in b_order:
        sec, key, vals = b[k]
        old_vals = a[k][2] if k in a else []
        if norm(old_vals) != norm(vals):
            changes.append(KeyChange(sec, key, old_vals, vals))
    for k in a_order:
        if k not in b:
            sec, key, vals = a[k]
            changes.append(KeyChange(sec, key, vals, []))
    return changes
