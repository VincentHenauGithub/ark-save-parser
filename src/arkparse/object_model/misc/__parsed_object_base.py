
from uuid import UUID, uuid4
import json
from arkparse.parsing import ArkBinaryParser
from pathlib import Path
from arkparse.logging import ArkSaveLogger
from arkparse.utils.import_file import store_export_info
from importlib.resources import files
from typing import Collection, Dict, TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from ..ark_game_object import ArkGameObject
    from arkparse import AsaSave

class ParsedObjectBase:
    _binary: ArkBinaryParser = None
    object: "ArkGameObject" = None
    props_initialized: bool = False
    save: "AsaSave" = None

    @property
    def uuid(self) -> UUID:
        return self.object.uuid if self.object is not None else None
    
    @property
    def blueprint(self) -> str:
        return self.object.blueprint if self.object is not None else None
    
    @property
    def short_name(self) -> str:
        return self.object.get_short_name() if self.object is not None else None

    def __init_props__(self):
        pass

    def __init__(
        self,
        uuid: UUID = None,
        save: "AsaSave" = None,
        selected_property_names: Optional[Collection[str]] = None,
    ):
        if uuid is None or save is None:
            return

        self.save = save
        if not save.is_in_db(uuid) and not save.is_hibernated(uuid):
            ArkSaveLogger.error_log(f"Could not find binary for game object {uuid} in save")
        else:
            self.object = save.get_game_object_by_id(
                uuid,
                selected_property_names=selected_property_names,
            )

        self.__init_props__()

    @property
    def is_hibernated(self) -> bool:
        return self.object is not None and self.object.is_hibernated

    @property
    def binary(self) -> ArkBinaryParser:
        if self.is_hibernated:
            raise ValueError(f"{self.object.blueprint} ({self.object.uuid}) is in the hibernation store: it can be read, not edited")
        if self._binary is None and self.object is not None and self.save is not None:
            self._binary = self.save.get_parser_for_game_object(self.object.uuid)
        return self._binary

    @staticmethod
    def _generate(save: "AsaSave", template_path: str):
        if save.save_context.uses_legacy_object_format():
            # The templates were taken from a post-UE5.5 save; their property
            # format can't be read back from an older save.
            raise NotImplementedError(
                f"Generating objects from templates needs a save of version 14 or newer "
                f"(this save is version {save.save_context.save_version})")
        package = 'arkparse.assets'
        path = files(package) / template_path
        name_path = files(package) / (template_path + "_n.json")
        bin = path.read_bytes()
        names: Dict[int, str] = json.loads(name_path.read_text())
        parser = ArkBinaryParser(bin, save.save_context)
        new_uuid = uuid4()
        parser.replace_name_ids(names, save)
        ParsedObjectBase._replace_own_uuid(parser, new_uuid)
        save.add_obj_to_db(new_uuid, parser.byte_buffer)
        return new_uuid, parser

    @staticmethod
    def _replace_own_uuid(parser: ArkBinaryParser, new_uuid: UUID):
        """An object's properties are followed by None, 1 and the object's own
        UUID (and, for components, a flag). In a template that UUID is still the
        one of the object it was taken from, so every object generated from it
        would share it."""
        from ..ark_game_object import ArkGameObject
        template = ArkGameObject(uuid=new_uuid, binary_reader=parser)
        last = template.properties[-1]
        position = last.name_position + len(last.bytes) + 8  # past the closing None
        parser.set_position(position)
        if parser.read_uint32() != 1 or parser.size() - parser.position < 16:
            raise ValueError(f"Template object has no UUID after its properties (at {position})")
        parser.replace_bytes(new_uuid.bytes, position=position + 4)

    def reidentify(self, new_uuid: UUID = None, update=True):
        from ..ark_game_object import ArkGameObject
        self.replace_uuid(new_uuid=new_uuid)
        self.renumber_name()
        uuid = new_uuid if new_uuid is not None else self.object.uuid

        # creation_time = self.object.find_property("OriginalCreationTime")
        # if creation_time is not None:
        #     self.binary.replace_double(creation_time, self.save.save_context.game_time)

        self.object = ArkGameObject(uuid=uuid, blueprint=self.object.blueprint, binary_reader=self.binary)

        if update:
            self.update_binary()

    def replace_uuid(self, new_uuid: UUID = None, uuid_to_replace: UUID = None):
        if new_uuid is  None:
            new_uuid = uuid4()
        
        uuid_as_bytes = new_uuid.bytes           
        old_uuid_bytes = self.object.uuid.bytes if uuid_to_replace is None else uuid_to_replace.bytes
        self.binary.byte_buffer = self.binary.byte_buffer.replace(old_uuid_bytes, uuid_as_bytes)

        if uuid_to_replace is None:
            self.object.uuid = new_uuid

    def renumber_name(self, new_number: bytes = None):
        self.binary.byte_buffer = self.object.re_number_names(self.binary, new_number)

    def replace_name_at_index_with(self, index: int, new_name: str):
        from ..ark_game_object import ArkGameObject
        if self.object is None:
            ArkSaveLogger.error_log("This object has no ArkGameObject associated with it, cannot replace name")
            return

        if index < 0 or index >= len(self.object.name_metadata):
            ArkSaveLogger.error_log(f"Index {index} out of bounds for name metadata")
            return

        md = self.object.name_metadata[index]
        new_bytes = new_name.encode("utf-8")
        self.binary.replace_bytes(new_bytes, md.offset, md.length)

    def store_binary(self, path: Path, name: str = None, prefix: str = "obj_", no_suffix= False):
        name = name if name is not None else str(self.object.uuid)
        file_path = path / (f"{prefix}{name}.bin" if not no_suffix else f"{prefix}{name}")
        name_path = path / (f"{prefix}{name}_n.json")

        if not path.exists():
            path.mkdir(parents=True, exist_ok=True)

        with open(file_path, "wb") as file:
            file.write(self.binary.byte_buffer)

        with open(name_path, "w") as file:
            json.dump(self.binary.find_names(), file, indent=4)

        store_export_info(path, f"{prefix}{name}", self.save.save_context)

    def update_binary(self):

        if self.object is None:
            ArkSaveLogger.error_log("This object has no ArkGameObject associated with it, cannot update binary as not in save")
            return
        if self.save is not None:
            self.save.modify_game_obj(self.object.uuid, self.binary.byte_buffer)
        else:
            ArkSaveLogger.error_log("Parsed objects should have a save attached")

    def update_object(self):
        if self.object is None:
            ArkSaveLogger.error_log("This object has no ArkGameObject associated with it, cannot update object")
            return
        if self.binary is None:
            ArkSaveLogger.error_log("This object has no binary associated with it, cannot update object")
            return

        from ..ark_game_object import ArkGameObject
        self.object = ArkGameObject(uuid=self.object.uuid, blueprint=self.object.blueprint, binary_reader=self.binary)
        self.__init_props__()

    def reload(self):
        """Read this object again from the save, after something else than this object wrote it."""
        self._binary = None
        self.object = self.save.get_game_object_by_id(self.object.uuid, reparse=True)
        self.__init_props__()

    def set_properties(self, **props):
        """Replace, add or (None) remove top-level properties; see `arkparse.parsing.object_properties`."""
        from arkparse.parsing.object_properties import set_properties
        if self.save is None or self.object is None or not self.save.is_in_db(self.object.uuid):
            raise ValueError("Only an object of its own in a save can be edited, not one in a cryopod, "
                             "in the hibernation store or uploaded")
        set_properties(self.save, self.object.uuid, **props)
        self.reload()

    def get_short_name(self):
        return self.object.get_short_name() if self.object is not None else None
