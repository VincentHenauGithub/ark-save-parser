from pathlib import Path

from arkparse import AsaSave
from arkparse.api import StructureApi
from arkparse.enums import ArkMap
from arkparse.ftp import ArkFtpClient
from arkparse.object_model.structures import Generator

# retrieve the save file (can also retrieve it from a local path)
save_path = ArkFtpClient.from_config(Path("../../ftp_config.json"), ArkMap.ABERRATION).download_save_file(Path.cwd())
save = AsaSave(save_path)
save.set_map(ArkMap.ABERRATION)

for structure in StructureApi(save).get_all().values():
    if isinstance(structure, Generator) and structure.is_activated:
        seconds = structure.seconds_left()  # None when it burns something of which the burn time isn't known
        if seconds is not None and seconds < 24 * 3600:
            print(f"{structure.get_short_name()} of {structure.owner.tribe_name}: "
                  f"{seconds / 3600:.1f} hours left, at {structure.map_coordinates}")
