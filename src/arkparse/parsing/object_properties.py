"""Set top-level properties of an object in a save, adding them when the object lacks them.

    set_properties(save, uuid, BoxName="Vault 01", CurrentPinCode=1234, MaxHealth=5e6,
                   bContainerActivated=True)

The Python type picks the property type: bool -> BoolProperty, str -> StrProperty,
int -> IntProperty, float -> FloatProperty. Pass an `(type_name, payload_bytes)` pair for any
other type, e.g. ("UInt32Property", struct.pack("<I", 7)); the type is a tuple of
names when it holds another, as in ("ArrayProperty", "ObjectProperty"). None takes the property away.

A property with a value per index (a dino's points per stat) goes through `set_indexed_property`.
"""
from __future__ import annotations

import struct
from typing import TYPE_CHECKING, Mapping, Optional, Tuple, Union
from uuid import UUID

from arkparse.parsing._property_writer import PropertyWriter
from arkparse.parsing.property_editor import PropertyEditor

if TYPE_CHECKING:
    from arkparse.saves.asa_save import AsaSave

_HAS_ARRAY_INDEX = 0x01
_BOOL_TRUE = 0x10  # UE5.5 tagged layout: a true BoolProperty is a flag, it has no payload

Value = Union[bool, str, int, float, Tuple[Union[str, Tuple[str, ...]], bytes]]


def property_editor(save: "AsaSave", data: bytes) -> PropertyEditor:
    """A PropertyEditor over one object binary of `save`."""
    from arkparse.object_model.ark_game_object import ArkGameObject
    from arkparse.saves.save_connection import object_parser
    from arkparse.utils.import_file import _name_encoder
    obj = ArkGameObject(uuid=None, binary_reader=object_parser(data, save.save_context))
    return PropertyEditor(data, obj.properties[0].name_position, save.save_context.get_name, _name_encoder(save))


def encode_property(editor: PropertyEditor, name: str, value: Value) -> bytes:
    w = editor.writer
    if isinstance(value, tuple):
        type_name, payload = value
        return w.property(name, (type_name,) if isinstance(type_name, str) else type_name, payload)
    if isinstance(value, bool):
        return w.property(name, ("BoolProperty",), b"", flags=_BOOL_TRUE if value else 0)
    if isinstance(value, str):
        return w.property(name, ("StrProperty",), PropertyWriter.string(value))
    if isinstance(value, float):
        return w.property(name, ("FloatProperty",), struct.pack("<f", value))
    if isinstance(value, int):
        return w.property(name, ("IntProperty",), struct.pack("<i", value))
    raise TypeError(f"Can't tell the property type of {name}={value!r}; pass (type_name, payload)")


def set_properties(save: "AsaSave", uuid: UUID, **props: Optional[Value]) -> None:
    """Replace (or add) each property in `props` on object `uuid` and store it in `save`; None removes it."""
    editor = property_editor(save, save.get_parser_for_game_object(uuid).byte_buffer)
    for name, value in props.items():
        editor.put(name, None if value is None else encode_property(editor, name, value))
    save.modify_game_obj(uuid, editor.data)


def set_indexed_property(save: "AsaSave", uuid: UUID, name: str, type_name: str, values: Mapping[int, bytes]) -> None:
    """Make `values` (index -> payload) all the values object `uuid` has of `name`. An index left out is at
    its default, which is how the game writes zeros."""
    editor = property_editor(save, save.get_parser_for_game_object(uuid).byte_buffer)
    w = editor.writer
    encoded = b"".join(
        w.name(name) + w.type_chain(type_name)
        + (struct.pack("<IBi", len(payload), _HAS_ARRAY_INDEX, index) if index else struct.pack("<IB", len(payload), 0))
        + payload
        for index, payload in sorted(values.items()))
    editor.remove(name)
    editor.put(name, encoded or None)
    save.modify_game_obj(uuid, editor.data)
