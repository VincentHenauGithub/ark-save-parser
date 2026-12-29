"""
Reads plain properties in one go.

Nearly all properties of a save are numbers, flags, names and object references, and a save has about a
million of them. Read one value at a time through `ArkBinaryParser`, each takes a dozen calls. Their layout
is fixed, so here one unpack gets the whole head and the value follows directly: about five times faster.

Everything else is left to `ArkProperty.read_property`: structs, arrays, enums, names that aren't in the name
table, the marker that ends a list, and anything that doesn't fit. `read_plain` stops in front of it and the
caller reads on from there, so both ways give exactly the same properties (and the same errors).
"""
from __future__ import annotations

import struct
from typing import TYPE_CHECKING, Collection, Dict, List, Optional, Tuple

from arkparse.logging import ArkSaveLogger
from arkparse.parsing._base_value_parser import is_numbered
from arkparse.parsing.struct.object_reference import ObjectReference

if TYPE_CHECKING:
    from arkparse.parsing import ArkBinaryParser
    from arkparse.parsing.ark_property import ArkProperty
    from arkparse.saves.save_context import SaveContext

# A property's head: name (id, number), type (id, number), size of the data, index.
_HEAD = struct.Struct("<IiIiii").unpack_from
_HEAD_SIZE = 24
_NAME = struct.Struct("<Ii").unpack_from
_INT = struct.Struct("<i").unpack_from
_SHORT = struct.Struct("<h").unpack_from

# How a type's value is stored behind the head.
_INDEXED, _COUNTED, _BYTE, _FLAG, _OBJECT, _NAMED, _TEXT = range(7)

# type name in the save -> (what ArkProperty calls it, how it is stored, number format, size of the number)
_TYPES: Dict[str, Tuple[str, int, Optional[object], int]] = {
    # a byte that says whether an index follows, then the value
    "FloatProperty": ("Float", _INDEXED, struct.Struct("<f").unpack_from, 4),
    "Int8Property": ("Int8", _INDEXED, struct.Struct("<B").unpack_from, 1),
    "Int16Property": ("Int16", _INDEXED, _SHORT, 2),
    "UInt16Property": ("UInt16", _INDEXED, struct.Struct("<H").unpack_from, 2),
    # an unknown byte, then the value
    "DoubleProperty": ("Double", _COUNTED, struct.Struct("<d").unpack_from, 8),
    "UInt32Property": ("UInt32", _COUNTED, struct.Struct("<I").unpack_from, 4),
    "IntProperty": ("Int", _COUNTED, _INT, 4),
    "Int64Property": ("Int64", _COUNTED, struct.Struct("<q").unpack_from, 8),
    "UInt64Property": ("UInt64", _COUNTED, struct.Struct("<Q").unpack_from, 8),
    "ByteProperty": ("Byte", _BYTE, None, 1),
    "BoolProperty": ("Boolean", _FLAG, None, 1),
    "ObjectProperty": ("Object", _OBJECT, None, 0),
    "NameProperty": ("Name", _NAMED, None, 8),
    "StrProperty": ("String", _TEXT, None, 0),
}


class _NameTable:
    """A save's name table, sorted out for reading properties."""

    __slots__ = ("source", "names", "numbered", "types")

    def __init__(self, source: Dict[int, str]) -> None:
        self.source = source
        self.numbered = {i: n for i, n in source.items() if "Volume" in n and is_numbered(n)}
        # "None" ends a list of properties: left out, so that reading stops there.
        self.names = {i: n for i, n in source.items() if n != "None" and i not in self.numbered}
        self.types = {i: _TYPES[n] for i, n in source.items() if n in _TYPES}


def _name_table(context: "SaveContext") -> Optional[_NameTable]:
    names = context.names
    if not names:
        return None
    table = context.plain_names
    if table is None or table.source is not names:
        # Names added later aren't in it: properties that use one are read the other way.
        table = context.plain_names = _NameTable(names)
    return table


def applies_to(reader: "ArkBinaryParser") -> bool:
    """Whether the plain properties of this binary can be read in one go."""
    # Cryopods store references in another way; the parser's log and whoever records names see every step.
    return (not (reader.in_cryopod or reader.step_by_step or ArkSaveLogger._parser_log_enabled)
            and _name_table(reader.save_context) is not None)


def read_plain(reader: "ArkBinaryParser", properties: List["ArkProperty"], end: int,
               property_class: type, selected: Optional[Collection[str]] = None) -> None:
    """
    Append the plain properties from the reader's position on to `properties`, up to the first one that isn't
    plain (or `end`), and leave the reader there. With `selected`, properties of other names are passed over.
    """
    table = _name_table(reader.save_context)
    names, numbered, types = table.names, table.numbered, table.types
    data = reader.byte_buffer
    size = len(data)
    end = min(end, size)
    new, append = object.__new__, properties.append
    start = reader.position
    try:
        while start < end:
            name_id, number, type_id, _, data_size, index = _HEAD(data, start)
            kind = types.get(type_id)
            if kind is None:
                break
            name = names.get(name_id)
            if name is None:
                name = numbered.get(name_id)
                if name is None:
                    break
                name = f"{name}_{hex(number)}"
            type_name, stored, unpack, width = kind
            at = start + _HEAD_SIZE
            unknown = data[at]
            if unknown & 2 and stored != _FLAG:
                break               # a property guid stands before the value (saves written by the DevKit)

            if stored == _FLAG:
                value = unknown != 0
                unknown = 0
                stop = at + 1
            elif stored == _COUNTED:
                at += 1
                value = unpack(data, at)[0]
                stop = at + width
            else:
                if stored == _BYTE and data_size != 0:
                    break           # an enum
                if unknown == 1:
                    index = _INT(data, at + 1)[0]
                    at += 5
                    unknown = True
                else:
                    index = 0
                    at += 1
                    unknown = False
                if stored == _INDEXED:
                    value = unpack(data, at)[0]
                    stop = at + width
                elif stored == _BYTE:
                    value = data[at]
                    stop = at + 1
                    unknown = 0
                elif stored == _OBJECT:
                    reference = _SHORT(data, at)[0]
                    value = new(ObjectReference)
                    value.raw_type = reference
                    if reference == 0:
                        stop = at + 18
                        if stop > size:
                            break
                        text = data[at + 2:stop].hex()
                        value.type = 0
                        value.value = f"{text[:8]}-{text[8:12]}-{text[12:16]}-{text[16:20]}-{text[20:]}"
                    elif reference == 1 or reference == 256:
                        path_id, path_number = _NAME(data, at + 2)
                        path = names.get(path_id)
                        if path is None:
                            break
                        value.type = 1
                        value.value = path
                        stop = at + 10
                    else:
                        break
                elif stored == _NAMED:
                    value_id, value_number = _NAME(data, at)
                    value = names.get(value_id)
                    if value is None:
                        value = numbered.get(value_id)
                        if value is None:
                            break
                        value = f"{value}_{hex(value_number)}"
                    stop = at + 8
                else:
                    length = _INT(data, at)[0]
                    stop = at + 4 + length
                    if length <= 0 or stop > size or data[stop - 1] != 0:
                        break       # empty, or not ASCII
                    value = data[at + 4:stop - 1].decode("ascii", errors="ignore")

            if selected is None or name in selected:
                prop = new(property_class)
                prop.name = name
                prop.type = type_name
                prop.position = index
                prop.unknown_byte = unknown
                prop.value = value
                prop.nr_of_bytes = data_size
                prop.name_position = start
                prop.value_position = at
                prop.bytes = data[start:stop]
                append(prop)
            start = stop
    except (struct.error, IndexError):
        pass                        # it runs past the end: read_property reports it
    reader.position = start
