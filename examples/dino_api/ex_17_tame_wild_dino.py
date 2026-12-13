from pathlib import Path
from arkparse.api.dino_api import DinoApi
from arkparse.api.player_api import PlayerApi
from arkparse.saves.asa_save import AsaSave

save = AsaSave(Path.cwd() / "Ragnarok_WP.ark")                  # load the save file
dino_api = DinoApi(save)
tribe_id = 1510471994                                            # replace with the id of your tribe

# the tribe the dino gets tamed into (pass player_id=... too for a dino owned by that player)
owner = PlayerApi(save).get_as_owner(PlayerApi.OwnerType.DINO, tribe_id=tribe_id)

# tame the highest level wild rex; it keeps its level, stats, colors and location
rex = max((d for d in dino_api.get_all_wild_tamables().values() if "Rex_Character" in d.object.blueprint),
          key=lambda d: d.stats.current_level)
tamed = dino_api.tame(rex, owner, name="Wild Rex", server_name="My Server")
print(f"Tamed {tamed.get_short_name()} (lv {tamed.stats.current_level}) for {tamed.owner}")

save.store_db(Path.cwd() / "Ragnarok_WP_tamed.ark")
