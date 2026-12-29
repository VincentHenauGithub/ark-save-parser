from pathlib import Path

from arkparse import AsaSave
from arkparse.api import StructureApi
from arkparse.enums import ArkMap
from arkparse.ftp import ArkFtpClient
from arkparse.object_model.structures import Turret

# retrieve the save file (can also retrieve it from a local path)
save_path = ArkFtpClient.from_config(Path("../../ftp_config.json"), ArkMap.ABERRATION).download_save_file(Path.cwd())
save = AsaSave(save_path)

save.set_map(ArkMap.ABERRATION)
owning_tribe = 0  # add the tribe id here (check the player api examples to see how to get the tribe id)

for structure in StructureApi(save).get_owned_by(owner_tribe_id=owning_tribe).values():
    # bullets is None for turrets that don't count them, such as Plant Species X
    if isinstance(structure, Turret) and structure.bullets is not None and structure.bullets < 100:
        print(f"{structure.get_short_name()}: {structure.bullets} bullets, at {structure.map_coordinates}")
