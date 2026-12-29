from pathlib import Path
from arkparse.api.dino_api import DinoApi
from arkparse.saves.asa_save import AsaSave

save = AsaSave(Path.cwd() / "LostColony_WP.ark")                # load the save file
dino_api = DinoApi(save)

# everything is about the moment of the save
print("Can mate now:")
for dino in dino_api.get_all_able_to_mate().values():
    where = "in a cryopod" if dino.is_cryopodded else "mating on" if dino.mating_enabled else "mating off"
    print(f" - {dino.get_short_name()} {dino.tamed_name}, {'female' if dino.is_female else 'male'}, {dino.owner.tribe} ({where})")

print("Pregnant:")
for dino in dino_api.get_all_pregnant().values():
    baby = dino.pregnancy
    print(f" - {dino.get_short_name()} {dino.tamed_name}, {baby.percentage:.1f}%: level {baby.level}, father {baby.father.name}")

print("Want a cuddle:")
for baby in dino_api.get_all_wanting_cuddle().values():
    what = baby.cuddle_food.split(".")[-1] if baby.cuddle_food else baby.cuddle_type.value.lower()
    print(f" - {baby.get_short_name()} {baby.tamed_name}, {baby.percentage_matured:.0f}% grown, "
          f"{baby.percentage_imprinted:.0f}% imprinted: {what}")
