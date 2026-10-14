from pathlib import Path
from arkparse.api.dino_api import DinoApi
from arkparse.api.player_api import PlayerApi
from arkparse.classes import Classes
from arkparse.enums import ArkStat
from arkparse.parsing.struct.actor_transform import ActorTransform
from arkparse.parsing.struct.ark_vector import ArkVector
from arkparse.saves.asa_save import AsaSave

save = AsaSave(Path.cwd() / "Ragnarok_WP.ark")                  # load the save file
dino_api = DinoApi(save)
tribe_id = 1510471994                                            # replace with the id of your tribe
location = ActorTransform(vector=ArkVector(x=0.0, y=0.0, z=0.0))  # replace with where the dinos should appear

# a wild level 150 rex, its levels spread over its stats the way wild dinos get them
wild = dino_api.generate_dino(Classes.dinos.rex, location, level=150)
print(f"Generated {wild}")

# a tamed rex with exactly these level-ups, owned by the tribe
owner = PlayerApi(save).get_as_owner(PlayerApi.OwnerType.DINO, tribe_id=tribe_id)
tamed = dino_api.generate_dino(Classes.dinos.rex, location, owner=owner, name="Generated Rex",
                               stat_points={ArkStat.HEALTH: 50, ArkStat.MELEE_DAMAGE: 50}, is_female=True)
print(f"Generated {tamed}")

save.store_db(Path.cwd() / "Ragnarok_WP_generated.ark")
