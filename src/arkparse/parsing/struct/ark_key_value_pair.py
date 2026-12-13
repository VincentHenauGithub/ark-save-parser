import struct
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from arkparse.parsing import ArkBinaryParser
    from arkparse.parsing._property_writer import PropertyWriter

@dataclass
class ArkKeyValuePair:
    key: str
    value: str

    def __init__(self, binary_data: "ArkBinaryParser" = None, key: int = 0, value: int = 0):
        if binary_data is None:
            self.key = key
            self.value = value
            return

        binary_data.validate_name("Key")
        binary_data.validate_name("IntProperty")
        binary_data.validate_uint32(0)
        binary_data.validate_uint32(4) #size 
        binary_data.validate_byte(0)
        self.key = binary_data.read_int()

        binary_data.validate_name("Value")
        binary_data.validate_name("IntProperty")
        binary_data.validate_uint32(0)
        binary_data.validate_uint32(4)
        binary_data.validate_byte(0)
        self.value = binary_data.read_int()

    def to_bytes(self, writer: "PropertyWriter") -> bytes:
        """Key and Value, without the None that closes the struct."""
        return writer.property("Key", ("IntProperty",), struct.pack("<i", self.key)) \
            + writer.property("Value", ("IntProperty",), struct.pack("<i", self.value))

