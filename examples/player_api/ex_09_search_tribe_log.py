from pathlib import Path

from arkparse import AsaSave
from arkparse.api import PlayerApi
from arkparse.enums import ArkMap
from arkparse.ftp import ArkFtpClient
from arkparse.tribe_log import TribeEvent

# retrieve the save file (can also retrieve it from a local path)
save_path = ArkFtpClient.from_config(Path("../../ftp_config.json"), ArkMap.ABERRATION).download_save_file(Path.cwd())
save = AsaSave(save_path)

tribe_id = 0  # add the tribe id here
tribe = PlayerApi(save).get_tribe(tribe_id)

# who was killed in the last ten days?
for entry in tribe.search_log(TribeEvent.KILLED, since_day=save.save_context.current_day - 10):
    print(f"Day {entry.day}, {entry.time}: {entry.what}, by {entry.who or 'nobody known'}")
