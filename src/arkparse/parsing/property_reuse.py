from typing import TYPE_CHECKING, Dict, Iterable, Optional, Sequence, Tuple

if TYPE_CHECKING:
    from arkparse.parsing.ark_property import ArkProperty

# Bytes after a reused property that must also be identical in both binaries.
# Top-level property reads look slightly past their own end (map and struct-array
# headers peek at `position + data_size` to pick between layouts, and compare
# against the buffer size), so identical property bytes alone do not prove an
# identical parse. Requiring the guard window to match covers that lookahead.
PROPERTY_GUARD_BYTES = 64


class PropertyReuse:
    """Hands out properties of a previous parse of an object while its new
    binary is read, for every top-level property whose bytes are unchanged.

    A property is reused only when it sits at the same offset in both binaries
    with identical bytes (so its stored `name_position` / `value_position` stay
    valid for the in-place editing helpers), the guard window after it matches,
    and it contains none of the name ids whose meaning changed between saves.

    The previous binary isn't needed: properties are read back to back, so the
    bytes that followed a property in the previous binary are the bytes of the
    properties after it. A property without a full guard window of known bytes
    behind it (the last ones, or ones before a property skipped by a selective
    parse) is parsed again.
    """

    __slots__ = ("_candidates", "_new", "_guard", "_conflicts", "reused")

    def __init__(
        self,
        properties: Iterable["ArkProperty"],
        new_binary: bytes,
        conflict_patterns: Sequence[bytes] = (),
        guard: int = PROPERTY_GUARD_BYTES,
    ):
        # name_position -> (property, bytes of its contiguous run, offset of its end in the run)
        self._candidates: Dict[int, Tuple["ArkProperty", bytes, int]] = {}
        self._new = new_binary
        self._guard = guard
        self._conflicts = conflict_patterns
        self.reused = 0

        props = [p for p in properties if getattr(p, "bytes", None)]
        start = 0
        while start < len(props):
            stop = start + 1
            while (stop < len(props)
                   and props[stop].name_position == props[stop - 1].name_position + len(props[stop - 1].bytes)):
                stop += 1
            run = props[start:stop]
            region = b"".join(p.bytes for p in run)
            base = run[0].name_position
            for prop in run:
                end = prop.name_position - base + len(prop.bytes)
                if end + guard <= len(region):
                    self._candidates[prop.name_position] = (prop, region, end)
            start = stop

    def match(self, position: int) -> Optional["ArkProperty"]:
        candidate = self._candidates.get(position)
        if candidate is None:
            return None
        prop, region, region_end = candidate
        data = prop.bytes
        new = self._new
        if not new.startswith(data, position):
            return None
        end = position + len(data)
        if new[end:end + self._guard] != region[region_end:region_end + self._guard]:
            return None
        for pattern in self._conflicts:
            if pattern in data:
                return None
        self.reused += 1
        return prop
