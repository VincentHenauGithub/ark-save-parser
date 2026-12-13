from uuid import UUID
from typing import Callable, Dict, Optional, TYPE_CHECKING
from pathlib import Path
import json
import struct

if TYPE_CHECKING:
    from arkparse.parsing import ArkBinaryParser
    from arkparse.saves.asa_save import AsaSave
    from arkparse.saves.save_context import SaveContext


def _uses_legacy_object_format(save_version: int) -> bool:
    return 0 < save_version < 14


def store_export_info(directory: Path, stem: str, save_context: "SaveContext"):
    """Record next to an exported binary (`<stem>.bin` and `<stem>_n.json`) which
    save version it was written in, so an import can tell its format."""
    (directory / f"{stem}_info.json").write_text(json.dumps({"save_version": save_context.save_version}, indent=4))


class ImportFile:
    def __init__(self, path: str):
        def read_bytes_from_file(file_path: Path) -> bytes:
            with open(file_path, "rb") as f:
                return f.read()

        file = path.replace("\\", "/").split("/")[-1]
        uuid = UUID(file.split("_")[1].split('.')[0])
        t = file.split("_")[0]
        name_path = None if t == "loc" else Path(path).parent / (file.split('.')[0] + "_n.json")
        info_path = Path(path).parent / (file.split('.')[0] + "_info.json")

        self.path: Path = Path(path)
        self.type: str = t
        self.uuid: UUID = uuid
        self.names: Dict[int, str] = json.loads(name_path.read_text()) if name_path is not None else None
        self.bytes = read_bytes_from_file(path)
        # The version of the save the binary was exported from; None for exports
        # made before it was recorded
        self.save_version: Optional[int] = \
            json.loads(info_path.read_text())["save_version"] if info_path.exists() else None

    def uses_legacy_object_format(self) -> Optional[bool]:
        """Whether the binary is in the format of saves before version 14 (see
        `SaveContext.uses_legacy_object_format`), or None when that can't be told."""
        if self.save_version is not None:
            return _uses_legacy_object_format(self.save_version)
        return self._detect_legacy_object_format()

    def _detect_legacy_object_format(self) -> Optional[bool]:
        # Exports without a recorded version: the first property name follows the
        # section index after one byte in the old format and after two in the new.
        # Before them: the class name, 4 zero bytes and the object's names.
        try:
            position = 16
            for _ in range(struct.unpack_from("<i", self.bytes, 12)[0]):
                length = struct.unpack_from("<i", self.bytes, position)[0]
                position += 4 + (length if length >= 0 else -2 * length)
        except struct.error:
            return None
        position += 4
        legacy, new = str(position + 1) in self.names, str(position + 2) in self.names
        return legacy if legacy != new else None

    def parser_for(self, save: "AsaSave") -> "ArkBinaryParser":
        """The binary as an object of `save`: its names re-pointed at the save's name
        table, and an object of a save from before version 14 converted to the
        newer format when `save` uses that."""
        from arkparse.parsing import ArkBinaryParser
        from arkparse.saves.save_connection import object_parser

        context = save.save_context
        source_legacy = self.uses_legacy_object_format()
        target_legacy = context.uses_legacy_object_format()
        if source_legacy is not None and source_legacy != target_legacy:
            source = f"version {self.save_version}" if self.save_version is not None else \
                ("before version 14" if source_legacy else "version 14 or newer")
            if not source_legacy:
                raise ValueError(
                    f"{self.path.name} was exported from a save of {source}; objects in that "
                    f"format can't be imported into a save of version {context.save_version}")
            from arkparse.parsing._legacy_parsing.object_converter import convert_legacy_object
            names = {int.from_bytes(self.bytes[int(position):int(position) + 4], "little"): name
                     for position, name in self.names.items()}
            converted = convert_legacy_object(self.bytes, names, _name_encoder(save))
            return object_parser(converted, context)

        parser = ArkBinaryParser(self.bytes, context)
        parser.replace_name_ids(self.names, save)
        return object_parser(parser.byte_buffer, context)

    def standalone_parser(self) -> "ArkBinaryParser":
        """A parser for the binary on its own, without a save: its names are read from
        the export's own name table. For reading an export; not for adding to a save."""
        from arkparse.saves.save_context import SaveContext
        from arkparse.saves.save_connection import object_parser

        if self.names is None:
            raise ValueError(f"{self.path.name} has no name table")
        context = SaveContext()
        # The version only selects the object format here; 14 is the first of the newer one.
        context.save_version = self.save_version or (13 if self.uses_legacy_object_format() else 14)
        context.set_names({int.from_bytes(self.bytes[int(position):int(position) + 4], "little"): name
                           for position, name in self.names.items()})
        return object_parser(self.bytes, context)


def _name_encoder(save: "AsaSave") -> Callable[[str], int]:
    """The id of a name in `save`'s name table, adding it when missing."""
    ids = {name: name_id for name_id, name in save.save_context.names.items()}

    def encode(name: str) -> int:
        if name not in ids:
            save.add_name_to_name_table(name)
            name_id = save.save_context.get_name_id(name)
            if name_id is None:
                raise ValueError(f"Could not add name {name} to the save's name table")
            ids[name] = name_id
        return ids[name]

    return encode
