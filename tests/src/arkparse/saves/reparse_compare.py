"""Deep comparison of parsed game objects, used to prove that reparsing with a
previous save gives exactly what a fresh parse gives."""
import enum
import hashlib
import struct
import uuid
from typing import Any, Dict, List

from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.parsing._binary_reader_base import BinaryReaderBase
from arkparse.saves.save_context import SaveContext

# Derived lookup structures, rebuilt from `properties`.
_SKIPPED_ATTRIBUTES = {"_prop_index", "_nested_containers"}


def canonical(value: Any) -> Any:
    """A hashable, comparable structure capturing every parsed field of `value`,
    recursively (including property positions and raw bytes)."""
    if value is None or isinstance(value, (bool, int, str, bytes)):
        return value
    if isinstance(value, float):
        return ("f", struct.pack("<d", value))  # NaN-safe
    if isinstance(value, (list, tuple)):
        return (type(value).__name__, tuple(canonical(v) for v in value))
    if isinstance(value, dict):
        return ("dict", tuple(sorted((repr(k), canonical(v)) for k, v in value.items())))
    if isinstance(value, (set, frozenset)):
        return ("set", tuple(sorted(repr(canonical(v)) for v in value)))
    if isinstance(value, uuid.UUID):
        return ("uuid", value.int)
    if isinstance(value, enum.Enum):
        return ("enum", type(value).__name__, value.name)
    if isinstance(value, type):
        return ("type", value.__module__, value.__qualname__)
    if isinstance(value, (SaveContext, BinaryReaderBase)):
        raise TypeError(f"parsed value holds a {type(value).__name__}")

    state: Dict[str, Any] = {}
    if hasattr(value, "__dict__"):
        state.update(vars(value))
    for cls in type(value).__mro__:
        for slot in getattr(cls, "__slots__", ()):
            if hasattr(value, slot):
                state[slot] = getattr(value, slot)
    return (
        type(value).__qualname__,
        tuple((k, canonical(v)) for k, v in sorted(state.items()) if k not in _SKIPPED_ATTRIBUTES),
    )


def object_digest(obj: ArkGameObject) -> bytes:
    """Digest of `canonical(obj)`, with the section compared by its text (section
    instances belong to each save's own header)."""
    section = obj.section
    try:
        obj.section = str(section) if section is not None else None
        return hashlib.blake2b(repr(canonical(obj)).encode(), digest_size=20).digest()
    finally:
        obj.section = section


def digests(objects: Dict[uuid.UUID, ArkGameObject]) -> Dict[uuid.UUID, bytes]:
    return {k: object_digest(v) for k, v in objects.items()}


def differing(expected: Dict[uuid.UUID, bytes], actual: Dict[uuid.UUID, bytes]) -> List[str]:
    problems = []
    for key in expected.keys() - actual.keys():
        problems.append(f"missing {key}")
    for key in actual.keys() - expected.keys():
        problems.append(f"unexpected {key}")
    for key in expected.keys() & actual.keys():
        if expected[key] != actual[key]:
            problems.append(f"differs {key}")
    return problems
