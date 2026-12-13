from pathlib import Path
from arkparse import Classes
from arkparse.api.dino_api import DinoApi
from arkparse.api.structure_api import StructureApi
from arkparse.saves.asa_save import AsaSave

save = AsaSave(Path.cwd() / "Ragnarok_WP.ark")                  # load the save file
dino_api = DinoApi(save)
tribe_id = 1510471994                                            # replace with the id of your tribe

# the vault the cryopods go into
vault = next(v for v in StructureApi(save).get_by_class([Classes.structures.placed.utility.vault]).values()
             if v.owner.tribe_id == tribe_id)

# 1. put a dino from the world into a cryopod, straight into the vault
#    (leave out `inventory` to get a cryopod that isn't in any inventory yet,
#    and add it later with `vault.inventory.add_item(cryopod.uuid)`)
dino = next(d for d in dino_api.get_all_tamed(include_cryopodded=False).values()
            if d.owner.tribe_id == tribe_id and (d.inventory is None or not d.inventory.items))
cryopod = dino_api.cryopod_dino(dino, inventory=vault.inventory)
print(f"Put {cryopod.dino.get_short_name()} (lv {cryopod.dino.stats.current_level}) in cryopod {cryopod.uuid}")

# 2. export a dino as a cryopod -- one already in a cryopod, or one in the world (which stays there)
export_path = Path.cwd() / "exports" / str(cryopod.uuid)
dino_api.export_as_cryopod(cryopod.dino, export_path)

# 3. import it again (here into the same save), as a new cryopod in the vault
imported = dino_api.import_cryopod(export_path, inventory=vault.inventory)
print(f"Imported {imported}")

# a dino exported from the world (TamedDino.store_binary, see ex_13) can be imported straight into a cryopod too:
# dino_api.import_dino_as_cryopod(path_of_world_export, inventory=vault.inventory)

# 4. take a dino out of its cryopod, into the world next to the vault (the cryopod is used up)
from arkparse.parsing.struct.actor_transform import ActorTransform
location = ActorTransform()
location.x, location.y, location.z = vault.location.x + 500, vault.location.y, vault.location.z + 100
released = dino_api.release_from_cryopod(imported, location)
print(f"Released {released.get_short_name()} at {location}")

# an exported cryopod can also go straight into the world:
# dino_api.import_cryopod_to_world(export_path, location)

save.store_db(Path.cwd() / "Ragnarok_WP_cryopods.ark")
