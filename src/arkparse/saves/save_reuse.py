"""Reuse of a previous parse when parsing an updated version of the same save.

ARK rewrites the whole save every time, but between two saves of a running
server the large majority of game objects is byte-for-byte identical, and the
ones that changed usually differ in a handful of bytes (a timestamp, a stat).
`SaveReuse` lets a new `AsaSave` take over the work of a previous one:

* objects whose binary is identical are adopted from the previous parse
  without being parsed again (a shallow copy with refreshed location/section);
* changed objects are parsed, but every top-level property whose bytes are
  unchanged is taken from the previous parse (see `PropertyReuse`);
* unchanged actor transform records are taken over as well.

Identity is decided against the bytes the previous parse actually read: every
parsed object records a digest of its binary (`binary_digest`). The previous
save's database is never read, so it may already be closed.

Name references in object binaries are ids into the save's name table, so an
identical binary only parses identically if those ids still mean the same
names. Ids whose name changed between the two saves are treated as conflicts:
binaries and properties containing them are always parsed again. Ids that were
dropped from the new name table are not conflicts - ARK writes the names the
save uses, so an unchanged object cannot reference an id the new save no longer
has.

Adopted objects share their property values with the previous save. All
editing in arkparse goes through the binary and a reparse, so parsed property
values are never changed in place.
"""
import hashlib
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Dict, Optional, Tuple

from arkparse.logging import ArkSaveLogger
from arkparse.object_model.ark_game_object import ArkGameObject, _NameMetadata
from arkparse.parsing import ArkBinaryParser
from arkparse.parsing.ark_property import ArkProperty
from arkparse.parsing.property_reuse import PropertyReuse
from arkparse.parsing.struct.actor_transform import ActorTransform
from arkparse.saves.save_context import SaveContext

if TYPE_CHECKING:
    from arkparse.saves.asa_save import AsaSave

# With more name ids changing meaning than this, the previous save is treated as
# unrelated: every reuse would need a byte scan per conflicting id.
MAX_NAME_CONFLICTS = 64

_ACTOR_TRANSFORM_RECORD = 16 + 7 * 8  # uuid + 7 doubles
_ZERO_UUID = bytes(16)


def binary_digest(binary: bytes) -> bytes:
    """Fingerprint of an object binary, stored on every parsed object."""
    return hashlib.blake2b(binary, digest_size=16).digest()


@dataclass
class ReuseStats:
    adopted_objects: int = 0
    """Objects with an identical binary, taken over without parsing."""
    changed_objects: int = 0
    """Objects parsed again because their binary changed (property reuse candidates)."""
    reused_properties: int = 0
    """Top-level properties of changed objects taken over instead of parsed."""
    fresh_objects: int = 0
    """Objects parsed with nothing to reuse (new, or not parsed in the previous save)."""
    reused_actor_transforms: int = 0
    parsed_actor_transforms: int = 0


def _copy_name_metadata(md: _NameMetadata) -> _NameMetadata:
    copy = object.__new__(_NameMetadata)
    copy.__dict__ = md.__dict__.copy()
    return copy


def _fast_uuid(b: bytes) -> uuid.UUID:
    u = object.__new__(uuid.UUID)
    object.__setattr__(u, 'int', int.from_bytes(b, 'big'))
    object.__setattr__(u, 'is_safe', uuid.SafeUUID.unknown)
    return u


class SaveReuse:
    def __init__(self, previous: "AsaSave", save_context: SaveContext, reuse_properties: bool = True):
        self.previous = previous
        self.stats = ReuseStats()
        self.reuse_properties = reuse_properties
        self.enabled = False
        self.reason: Optional[str] = None

        self._ctx = save_context
        self.prev_objects: Dict[uuid.UUID, ArkGameObject] = {}
        self.conflict_patterns: Tuple[bytes, ...] = ()
        self._section_map: Dict[int, object] = {}
        self._sections_grew = False

        reason = self._check_compatibility()
        if reason is not None:
            self.reason = reason
            ArkSaveLogger.warning_log(f"Not reusing the previous save: {reason}")
            return

        self.enabled = True
        connection = previous.save_connection
        self.prev_objects = connection.parsed_objects if connection is not None else previous.parsed_objects
        ArkSaveLogger.save_log(
            f"Reusing previous save: {len(self.prev_objects)} parsed objects, "
            f"{len(self.conflict_patterns)} conflicting name ids"
        )

    def _check_compatibility(self) -> Optional[str]:
        prev_ctx = self.previous.save_context
        if prev_ctx.save_version != self._ctx.save_version:
            return f"save versions differ ({prev_ctx.save_version} -> {self._ctx.save_version})"

        new_names = self._ctx.names
        conflicts = []
        for name_id, name in prev_ctx.names.items():
            new_name = new_names.get(name_id)
            if new_name is not None and new_name != name:
                conflicts.append(name_id)
        if len(conflicts) > MAX_NAME_CONFLICTS:
            return f"{len(conflicts)} name ids changed meaning, the saves look unrelated"
        self.conflict_patterns = tuple(i.to_bytes(4, byteorder="little") for i in conflicts)

        # Objects store their section as an index into the header's section list;
        # remap the previous save's section instances by index.
        new_sections = self._ctx.sections
        self._section_map = {
            id(section): (new_sections[i] if i < len(new_sections) else None)
            for i, section in enumerate(prev_ctx.sections)
        }
        # A section index out of range in the previous save parsed to None but may
        # resolve now, so such objects can't be adopted blindly.
        self._sections_grew = len(new_sections) > len(prev_ctx.sections)
        return None

    # ------------------------------------------------------------------ #
    # Game objects
    # ------------------------------------------------------------------ #
    def previous_object(self, obj_uuid: uuid.UUID) -> Optional[ArkGameObject]:
        return self.prev_objects.get(obj_uuid)

    def is_unchanged(self, old: ArkGameObject, binary: bytes) -> bool:
        """Whether `binary` is what `old` was parsed from, and parses the same in
        this save (no conflicting name ids, section still resolvable)."""
        digest = getattr(old, "_binary_digest", None)
        if digest is None or binary_digest(binary) != digest:
            return False
        for pattern in self.conflict_patterns:
            if pattern in binary:
                return False
        if old.section is not None:
            return id(old.section) in self._section_map
        return not self._sections_grew

    def adopt(self, obj_uuid: uuid.UUID, old: ArkGameObject) -> ArkGameObject:
        """A copy of `old` for this save (check `is_unchanged` first)."""
        state = old.__dict__.copy()
        state["uuid"] = obj_uuid
        state["location"] = self._ctx.get_actor_transform(obj_uuid) or None
        if old.section is not None:
            state["section"] = self._section_map[id(old.section)]
        # Renaming helpers update name metadata in place; keep those edits per save.
        state["name_metadata"] = [_copy_name_metadata(md) for md in old.name_metadata]
        adopted = object.__new__(ArkGameObject)
        adopted.__dict__ = state
        self.stats.adopted_objects += 1
        return adopted

    def property_reuse(self, old: Optional[ArkGameObject], new_binary: bytes) -> Optional[PropertyReuse]:
        if not self.reuse_properties or old is None:
            return None
        if old.parser_type is not ArkProperty or not old.properties:
            return None
        return PropertyReuse(old.properties, new_binary, self.conflict_patterns)

    # ------------------------------------------------------------------ #
    # Actor transforms
    # ------------------------------------------------------------------ #
    def read_actor_transforms(self, parser: ArkBinaryParser) -> Optional[Tuple[Dict, Dict]]:
        """`ArkBinaryParser.read_actor_transforms` for the new save, taking over
        every record that is unchanged in the bytes the previous save parsed.
        Returns None when the previous save kept no source to compare against."""
        old_buf: Optional[bytes] = getattr(self.previous, "_actor_transforms_source", None)
        if old_buf is None:
            return None
        prev_ctx = self.previous.save_context
        old_transforms = prev_ctx.actor_transforms
        old_positions = prev_ctx.actor_transform_positions
        old_uuid_at = {pos: u for u, pos in old_positions.items()}

        new_buf = parser.byte_buffer
        record = _ACTOR_TRANSFORM_RECORD
        transforms: Dict[uuid.UUID, ActorTransform] = {}
        positions: Dict[uuid.UUID, int] = {}
        reused = parsed = 0
        pos = parser.get_position()
        end = len(new_buf)

        while pos + 16 <= end:
            key = new_buf[pos:pos + 16]
            if key == _ZERO_UUID:
                break
            new_record = new_buf[pos:pos + record]
            # Fast path: same record at the same offset (no actor added/removed before it).
            obj_uuid = old_uuid_at.get(pos)
            if obj_uuid is not None and old_buf[pos:pos + record] == new_record:
                transform = old_transforms.get(obj_uuid)
            else:
                obj_uuid = _fast_uuid(key)
                old_pos = old_positions.get(obj_uuid)
                transform = None
                if old_pos is not None and old_buf[old_pos:old_pos + record] == new_record:
                    transform = old_transforms.get(obj_uuid)

            if transform is None:
                parser.set_position(pos + 16)
                transform = ActorTransform(parser)
                parsed += 1
            else:
                reused += 1
            transforms[obj_uuid] = transform
            positions[obj_uuid] = pos
            pos += record

        if pos + 16 > end:
            # Ran off the end without a terminator: let the regular reader raise
            # exactly as a fresh parse would.
            parser.set_position(pos)
            parser.read_uuid()

        parser.set_position(pos + 16)
        self.stats.reused_actor_transforms += reused
        self.stats.parsed_actor_transforms += parsed
        return transforms, positions

    def release(self):
        self.previous = None
        self.prev_objects = {}
        self._section_map = {}
        self.enabled = False
