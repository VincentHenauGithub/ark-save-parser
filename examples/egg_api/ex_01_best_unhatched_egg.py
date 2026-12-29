from pathlib import Path
from arkparse.api import EggApi
from arkparse.classes import Classes
from arkparse.enums import ArkMap, ArkStat
from arkparse.saves.asa_save import AsaSave

save = AsaSave(Path.cwd() / "Ragnarok_WP.ark")                  # load the save file
egg_api = EggApi(save)

print("Eggs by species:")
for species, count in sorted(egg_api.count_by_species().items(), key=lambda item: -item[1]):
    print(f" - {species or 'unknown'}: {count}")

egg, points, _ = egg_api.get_best_egg_for_stat(Classes.dinos.rex, ArkStat.HEALTH)
if egg is None:
    print("No Rex eggs")
else:
    place = egg.location.as_map_coords(ArkMap.RAGNAROK) if egg.location else "place unknown"
    holder = "on the ground" if egg.is_on_ground else f"in {egg.container.get_short_name() if egg.container else 'an unknown container'}"
    print(f"Best Rex egg for health: {egg}, {points} points, {holder} of {egg.owner_name}, {place}")
    if egg.is_bred:
        print(f"Parents: {egg.mother.name} and {egg.father.name}")
