"""Which boss unlocks which engrams: writes src/arkparse/assets/boss_engrams.json from the DevKit's files, without the editor.

    python boss_engrams.py          about a minute: it also looks through all creatures for bosses that aren't here yet

Three places in the game have them:
- PrimalPlayerDataBP_Base, `BossEngramReferenceMap`: a row for each boss in the order of `ROWS` (the order of the game's own list of boss names), with a set each for gamma, beta and alpha.
- `PlayerForceLearnEngrams` of a mission that ends with a boss.
- `DeathGiveEngramClasses` of a boss itself: all that aren't in the first list, such as those of Astraeos. For who is in both it says the same (checked here).
  A boss with one difficulty stands under all three.
Not in it: what an arena with two or three bosses gives on top (`VictoryGiveEngrams`), since that is set on the arenas placed in the maps.
"""
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor

import loot_from_files as files

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "..", "src", "arkparse", "assets", "boss_engrams.json")
LEVELS = ("Gamma", "Beta", "Alpha")
ROWS = ("Broodmother Lysrix", "Megapithecus", "Dragon", "Manticore", "Overseer", "Rockwell", "King Titan", "Corrupted Master Controller", "Rockwell Prime")
TAGS = ("Uberspider", "Megapithecus", "Dragon", "Manticore", "Guardian", "Rockwell", "King Titan", "VRMainBoss", "Gen2Rockwell")        # the game's names for the same rows
MISSIONS = {"Lost Queen": "LostColony/Missions/Bossfight/Modules/MissionModule_Cinematic_LC_Bossfight_PrepAscensionAndReward_",
            "Titan Dragon": "Dragontopia/Missions/TitanDragonBoss/MissionModule_Wait_DT_TitanDragonBoss_"}
EASY, ONE, ASTRAEOS = ("Easy", "Medium", "Hard"), ("", "", ""), "Mods/Astraeos/Assets/CoreBlueprints/Creatures/"
ITSELF = {"Corrupted Master Controller": ("Genesis/Dinos/VRMainBoss/VRMainBoss_Character_", EASY),
          "Rockwell Prime": ("Genesis2/Missions/ModularMission/FinalBattleAlt/Difficulties/{0}/RockwellNode_Character_BP_Boss_", LEVELS),
          "Broodmother Lysrix": ("PrimalEarth/Dinos/Spider-Large/SpiderL_Character_BP_", EASY),
          "Megapithecus": ("PrimalEarth/Dinos/Gorilla/Gorilla_Character_BP_", EASY),
          "Dragon": ("PrimalEarth/Dinos/Dragon/Dragon_Character_BP_Boss_", EASY),
          "Manticore": ("ScorchedEarth/Dinos/Manticore/Manticore_Character_BP_", EASY),
          "Rockwell": ("Aberration/Boss/Rockwell/Rockwell_Character_BP_", EASY),
          "Moeder": ("Genesis/Dinos/EelBoss/EelBoss_Character_BP_", EASY),
          "Desert Titan": ("Extinction/Dinos/DesertKaiju/DesertKaiju_Character_BP", ONE),
          "Forest Titan": ("Extinction/Dinos/ForestKaiju/ForestKaiju_Character_BP", ONE),
          "Ice Titan": ("Extinction/Dinos/IceKaiju/IceKaiju_Character_BP", ONE),
          "Nunatak": ("ASA/Dinos/IceWyvern/Boss/RagWyvBoss_Character_BP_", EASY),
          "Grendel": ("ASA/Dinos/Megaraptor/Boss/ValMegaraptor_Character_BP_Boss_", EASY),
          "Thodes the Widowmaker": (ASTRAEOS + "Cyclops/Boss_Cyclops_Character_BP_", EASY),
          "Natrix the Devious": (ASTRAEOS + "Gorgon/Boss_Gorgon_Character_BP_", LEVELS),
          "Hydraskos the Unbroken": (ASTRAEOS + "Hydra/Boss/Hydra_Character_BP_Boss_", EASY),
          "Abyssalus the Void Beneath": (ASTRAEOS + "Kraken/Kraken/Kraken_Character_BP_", LEVELS),
          "Shallocis the Void Above": (ASTRAEOS + "Kraken/Kraken/AboveWater/Kraken_Character_BP_AboveWater_", LEVELS),
          "Lost King": ("LostColony/Missions/Bossfight/Modules/Fights/LostKing/BossBat_Character_BP_LostKing_", LEVELS),
          "Lost Queen": ("LostColony/Missions/Bossfight/Modules/Fights/LostQueen/LostQueen_Character_BP_", LEVELS)}
# known, and not a boss of its own: a base of those above, a variant on another map that gives less, a leftover
OTHERS = ("SpiderL_Character_BP.", "EndBossSpiderL_Character_BP", "SpiderL_Character_BP_TheCenter", "Gorilla_Character_BP_TheCenter", "RockwellNode_Character_BP_Boss", "BossBat_Character_BP_LostKing", "KrakenBoss_Character_BP", "EndBoss_Character_Hard")


def classes(paths) -> list:
    return list(dict.fromkeys(str(p).rsplit(".", 1)[-1] for p in paths or [] if p))


def of(path: str) -> dict:
    return files.table(f"/Game/{path}.{path.rsplit('/', 1)[-1]}_C")


def not_listed() -> list:
    """Creatures with engrams of their own that are neither in ITSELF nor in OTHERS, and missions with engrams that aren't in MISSIONS."""
    mine = {(path.format(level) + end).rsplit("/", 1)[-1] for path, ends in ITSELF.values() for level, end in zip(LEVELS, ends)}
    missions = tuple(m.rsplit("/", 1)[-1].rstrip("_") for m in MISSIONS.values())
    look = []
    for folder, inner, inside in os.walk(files.CONTENT):
        inner[:] = [d for d in inner if not d.startswith("__")]
        look += [(os.path.join(folder, f), "DeathGiveEngramClasses") for f in inside if re.search(r"_Character.*\.uasset$", f) and "BP" in f and f[:-7] not in mine and not f.startswith(OTHERS)]
        look += [(os.path.join(folder, f), "PlayerForceLearnEngrams") for f in inside if re.match(r"MissionModule_.*Boss.*\.uasset$", f) and not f.startswith(missions)]

    def has(one):
        with open(one[0], "rb") as fh:
            return one[1].encode() in fh.read(400_000)          # the names stand at the beginning
    with ThreadPoolExecutor(16) as pool:
        found = [one for one, yes in zip(look, pool.map(has, look)) if yes]
    paths = [(os.path.relpath(f, files.CONTENT)[:-7].replace(os.sep, "/"), key) for f, key in found]
    return [p for p, key in paths if of(p).get(key)]


if __name__ == "__main__":
    files.KEPT = {"BossEngramReferenceMap", "BossDinoNameTagAscensionDataMap", "PlayerForceLearnEngrams", "DeathGiveEngramClasses"}
    raw = files.file_of("/Game/PrimalEarth/CoreBlueprints/PrimalPlayerDataBP_Base.x").read_bytes()
    if missing := [t for t in TAGS if t.encode() not in raw]:
        raise SystemExit(f"the game's boss names changed, look at the order of the rows again: {missing}")
    rows = of("PrimalEarth/CoreBlueprints/PrimalPlayerDataBP_Base")["BossEngramReferenceMap"]
    if len(rows) != len(ROWS):
        raise SystemExit(f"{len(rows)} rows of bosses instead of {len(ROWS)}: name the new ones")
    out = {boss: {level: classes(s["EngramSetToUnlock"]) for level, s in zip(LEVELS, row["EngramSets"])} for boss, row in zip(ROWS, rows)}
    for boss, path in MISSIONS.items():
        out[boss] = {level: classes(of(path + level).get("PlayerForceLearnEngrams")) for level in LEVELS}
    rows_too = set(out)
    for boss, (path, ends) in ITSELF.items():
        for level, end in zip(LEVELS, ends):
            own = classes(of(path.format(level) + end).get("DeathGiveEngramClasses"))
            if boss not in rows_too:
                out.setdefault(boss, {})[level] = own
            elif more := set(own) ^ set(out[boss][level]):
                print(f"{boss} {level}: the boss itself and the table differ in", *sorted(more))
                out[boss][level] = classes(out[boss][level] + own)
    empty = [b for b, s in out.items() if not any(s.values())]
    out = {b: {level: got for level, got in s.items() if got} for b, s in out.items() if b not in empty}
    with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(out, fh, indent=1)
        fh.write("\n")
    print({b: [len(s.get(level, ())) for level in LEVELS] for b, s in out.items()}, "| without engrams:", empty, "|", len({e for s in out.values() for g in s.values() for e in g}), "engrams", flush=True)
    if new := not_listed():
        print("with engrams, but not listed here:", *new, sep="\n  ")
