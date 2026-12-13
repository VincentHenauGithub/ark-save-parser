from ._base_value_validator import BaseValueValidator
from typing import List, TYPE_CHECKING

if TYPE_CHECKING:
    from arkparse.saves.asa_save import AsaSave

class PropertyInsertor(BaseValueValidator):
    def __init__(self, data: bytes, save_context=None):
        super().__init__(data, save_context)

    def insert_name(self, name: str, position: int = None):
        if self.save_context is None:
            raise ValueError("Save context is not set")

        if position is not None:
            self.position = position

        name = self.save_context.get_name_id(name)

        if name is None:
            raise ValueError(f"Name {name} not found in save context")
        
        name_bytes = name.to_bytes(4, byteorder="little")
        name_bytes += b'\x00\x00\x00\x00'

        self.insert_bytes(name_bytes, position)

    def insert_string(self, string: str, position: int = None):
        if position is not None:
            self.position = position

        string_bytes = string.encode("utf-8") + b'\x00'
        length = len(string_bytes)
        
        self.insert_uint32(length)
        self.insert_bytes(string_bytes)

    def insert_uint32(self, value: int, position: int = None):
        if position is not None:
            self.position = position
        value_bytes = value.to_bytes(4, byteorder="little")
        self.insert_bytes(value_bytes)

    def insert_byte(self, value: int, position: int = None):
        if position is not None:
            self.position = position
        value_bytes = value.to_bytes(1, byteorder="little")
        self.insert_bytes(value_bytes)

    def insert_byte_property(self, binary_position: int, name: str, value: int, prop_position: int):
        self.position = binary_position
        self.insert_name(name)
        self.insert_name("ByteProperty")
        self.insert_uint32(0)
        self.insert_uint32(1)
        if prop_position == 0:
            self.insert_byte(0)
        else:
            self.insert_byte(1)
            self.insert_uint32(prop_position)
        self.insert_byte(value)

    def insert_int_property(self, binary_position: int, name: str, value: int):
        """Insert a top-level IntProperty, laid out as the game writes them
        (name, type, 0, data size 4, 0, value)."""
        self.position = binary_position
        self.insert_name(name)
        self.insert_name("IntProperty")
        self.insert_uint32(0)
        self.insert_uint32(4)
        self.insert_byte(0)
        self.insert_bytes(value.to_bytes(4, byteorder="little", signed=True))

    def insert_string_property(self, binary_position: int, name: str, value: str):
        """Insert a top-level StrProperty, laid out as the game writes them
        (name, type, 0, data size, 0, FString)."""
        if value.isascii():
            data = value.encode("ascii") + b"\x00"
            length = len(data)
        else:
            # Non-ASCII strings are UTF-16, with the length negated.
            data = value.encode("utf-16-le") + b"\x00\x00"
            length = -(len(data) // 2)
        self.position = binary_position
        self.insert_name(name)
        self.insert_name("StrProperty")
        self.insert_uint32(0)
        self.insert_uint32(4 + len(data))
        self.insert_byte(0)
        self.insert_bytes(length.to_bytes(4, byteorder="little", signed=True) + data)

        
    def insert_array(self, array_name: str, property_type: str, item_bytes: List[bytes], nr_of_items: int, type_int: int, position: int = None):
        if self.save_context is None:
            raise ValueError("Save context is not set")
    
        if property_type == "StructProperty":
            raise NotImplementedError("Replacing StructProperty arrays is not implemented yet")
        
        if position is not None:
            self.position = position

        array_length = len(item_bytes) * len(item_bytes[0]) + 4 # 4 bytes for array length

        self.insert_name(array_name)
        self.insert_name("ArrayProperty")
        self.insert_uint32(nr_of_items)
        self.insert_name(property_type)
        self.insert_uint32(type_int)
        self.insert_uint32(array_length)
        self.insert_bytes(b'\x00')
        self.insert_uint32(len(item_bytes))

        for item in item_bytes:
            self.insert_bytes(item)
        