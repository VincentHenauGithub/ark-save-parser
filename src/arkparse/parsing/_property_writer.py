import struct
from typing import Callable, Iterable


class PropertyWriter:
    """Builds property bytes in the tagged layout arkparse reads (UE5.5 saves).

    Names are written as a name-table id followed by a zero instance number;
    `encode_name` maps a name to its id, so the same writer serves both a save's
    name table and the local table of embedded cryopod data.
    """

    def __init__(self, encode_name: Callable[[str], int]):
        self.encode_name = encode_name

    def name(self, name: str) -> bytes:
        return struct.pack("<II", self.encode_name(name), 0)

    def type_chain(self, *names: str) -> bytes:
        """A property type: each name holds the next (ArrayProperty -> StructProperty
        -> CustomItemData -> /Script/ShooterGame), the last one holds nothing."""
        out = bytearray()
        for i, name in enumerate(names):
            out += self.name(name) + struct.pack("<I", 1 if i < len(names) - 1 else 0)
        return bytes(out)

    def property(self, name: str, type_chain: Iterable[str], payload: bytes, flags: int = 0) -> bytes:
        return self.name(name) + self.type_chain(*type_chain) \
            + struct.pack("<IB", len(payload), flags) + payload

    def array(self, name: str, type_chain: Iterable[str], items: Iterable[bytes]) -> bytes:
        items = list(items)
        return self.property(name, ("ArrayProperty", *type_chain),
                             struct.pack("<I", len(items)) + b"".join(items))

    def struct(self, name: str, struct_type: str, body: bytes, package: str = "/Script/ShooterGame") -> bytes:
        return self.property(name, ("StructProperty", struct_type, package), body)

    def none(self) -> bytes:
        return self.name("None")

    @staticmethod
    def string(value) -> bytes:
        """An FString; None is the empty string the game writes as length 0."""
        if value is None:
            return struct.pack("<i", 0)
        if value.isascii():
            data = value.encode("ascii") + b"\x00"
            return struct.pack("<i", len(data)) + data
        data = value.encode("utf-16-le") + b"\x00\x00"
        return struct.pack("<i", -(len(data) // 2)) + data
