"""Edit whole properties of an object binary in the UE5.5 tagged layout (saves of version
14 and newer): find where a property starts and ends, remove it, or put a new one in.

A property is: its name, its type as a tree of names (each followed by how many inner
types it holds, written depth first), the payload size, a flags byte (plus an array
index, property guid or extension byte when the flags say so) and the payload. The
object's properties end at the name "None".
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple
from uuid import UUID

from ._property_writer import PropertyWriter

_HAS_ARRAY_INDEX = 0x01
_HAS_PROPERTY_GUID = 0x02
_HAS_PROPERTY_EXTENSIONS = 0x04


@dataclass(frozen=True)
class PropertySpan:
    name: str
    start: int
    end: int
    type_names: Tuple[str, ...]  # the type tree, depth first


class PropertyEditor:
    """Walks and rewrites the top-level properties of one object binary.

    `decode_name` / `encode_name` turn name-table ids into names and back (for a save:
    its name table, adding names that are missing). `start` is where the first property
    begins (the parsed object's first property `name_position`).
    """

    def __init__(self, data: bytes, start: int, decode_name: Callable[[int], Optional[str]],
                 encode_name: Callable[[str], int]):
        self.data = bytes(data)
        self.start = start
        self.decode_name = decode_name
        self.writer = PropertyWriter(encode_name)

    # -- reading -------------------------------------------------------------------------

    def _name(self, pos: int) -> Tuple[str, int]:
        name_id, = struct.unpack_from("<I", self.data, pos)
        name = self.decode_name(name_id)
        if name is None:
            raise ValueError(f"Unknown name id {name_id} at {pos}")
        return name, pos + 8  # id and instance number

    def _type(self, pos: int, out: List[str]) -> int:
        name, pos = self._name(pos)
        inner, = struct.unpack_from("<i", self.data, pos)
        pos += 4
        out.append(name)
        for _ in range(inner):
            pos = self._type(pos, out)
        return pos

    def spans(self) -> List[PropertySpan]:
        """Every top-level property, in order, up to (not including) the final None."""
        out = []
        pos = self.start
        while True:
            name, after_name = self._name(pos)
            if name == "None":
                self.end = pos
                return out
            type_names: List[str] = []
            p = self._type(after_name, type_names)
            size, flags = struct.unpack_from("<iB", self.data, p)
            p += 5
            if flags & _HAS_ARRAY_INDEX:
                p += 4
            if flags & _HAS_PROPERTY_GUID:
                p += 16
            if flags & _HAS_PROPERTY_EXTENSIONS:
                p += 1
            end = p + size
            out.append(PropertySpan(name, pos, end, tuple(type_names)))
            pos = end

    def find(self, name: str) -> Optional[PropertySpan]:
        return next((s for s in self.spans() if s.name == name), None)

    # -- writing -------------------------------------------------------------------------

    def remove(self, name: str) -> bool:
        """Drop every top-level property called `name`; whether there was one."""
        removed = False
        while True:
            span = self.find(name)
            if span is None:
                return removed
            self.data = self.data[:span.start] + self.data[span.end:]
            removed = True

    def put(self, name: str, encoded: Optional[bytes]) -> None:
        """Replace property `name` with `encoded` (a whole property, as built by the
        writer); None removes it. A new property goes in front of the others."""
        if not encoded:
            self.remove(name)
            return
        span = self.find(name)
        if span is not None:
            self.data = self.data[:span.start] + encoded + self.data[span.end:]
            self.remove_duplicates(name, keep_first=True)
        else:
            self.data = self.data[:self.start] + encoded + self.data[self.start:]

    def remove_duplicates(self, name: str, keep_first: bool = True) -> None:
        spans = [s for s in self.spans() if s.name == name]
        for s in reversed(spans[1:] if keep_first else spans):
            self.data = self.data[:s.start] + self.data[s.end:]

    # -- building properties -------------------------------------------------------------

    @staticmethod
    def reference(uuid: UUID) -> bytes:
        """An object reference by UUID: reference type 0 and the 16 bytes."""
        return struct.pack("<h", 0) + uuid.bytes

    def object_property(self, name: str, uuid: Optional[UUID]) -> Optional[bytes]:
        if uuid is None:
            return None
        return self.writer.property(name, ("ObjectProperty",), self.reference(uuid))

    def object_array(self, name: str, uuids: Sequence[UUID]) -> Optional[bytes]:
        if not uuids:
            return None
        return self.writer.array(name, ("ObjectProperty",), (self.reference(u) for u in uuids))

    def _object_set(self, name: str, uuids: Sequence[UUID]) -> bytes:
        body = struct.pack("<ii", 0, len(uuids)) + b"".join(self.reference(u) for u in uuids)
        return self.writer.name(name) + self.writer.name("SetProperty") + struct.pack("<i", 1) \
            + self.writer.name("ObjectProperty") + struct.pack("<i", 0) + struct.pack("<iB", len(body), 0) + body

    def wireless_refs(self, channels: Dict[str, Tuple[Sequence[UUID], Sequence[UUID]]]) -> Optional[bytes]:
        """WirelessExchangeRefs: per channel name, (sources, consumers)."""
        if not channels:
            return None
        body = bytearray(struct.pack("<ii", 0, len(channels)))
        for channel, (sources, consumers) in channels.items():
            body += self.writer.name(channel)
            body += self._object_set("WirelessSources", list(sources))
            body += self._object_set("WirelessConsumers", list(consumers))
            body += self.writer.none()
        w = self.writer
        head = w.name("WirelessExchangeRefs") + w.name("MapProperty") + struct.pack("<i", 2) \
            + w.name("NameProperty") + struct.pack("<i", 0) \
            + w.name("StructProperty") + struct.pack("<i", 1) \
            + w.name("PrimalWirelessReferences") + struct.pack("<i", 1) \
            + w.name("/Script/ShooterGame") + struct.pack("<i", 0)
        return head + struct.pack("<iB", len(body), 0) + bytes(body)
