"""Which boss unlocks which engrams: writes src/arkparse/assets/boss_engrams.json from the DevKit's files, without the editor.

    python boss_engrams.py          some seconds

Three places in the game have them:
- PrimalPlayerDataBP_Base, `BossEngramReferenceMap`: a row for each boss in the order of `ROWS` (the order of the game's own list of boss names), with a set each for gamma, beta and alpha.
- `PlayerForceLearnEngrams` of a mission that ends with a boss.
- `DeathGiveEngramClasses` of a boss itself; for the Master Controller and Rockwell Prime it says the same as the first (checked here).
Not in it: what an arena with two or three bosses gives on top (`VictoryGiveEngrams`), since that is set on the arenas placed in the maps.
"""
import glob
import json
import os
import re

import loot_from_files as files

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "..", "src", "arkparse", "assets", "boss_engrams.json")
LEVELS = ("Gamma", "Beta", "Alpha")
ROWS = ("Broodmother Lysrix", "Megapithecus", "Dragon", "Manticore", "Overseer", "Rockwell", "King Titan", "Corrupted Master Controller", "Rockwell Prime")
TAGS = ("Uberspider", "Megapithecus", "Dragon", "Manticore", "Guardian", "Rockwell", "King Titan", "VRMainBoss", "Gen2Rockwell")        # the game's names for the same rows
MISSIONS = {"Lost Queen": "LostColony/Missions/Bossfight/Modules/MissionModule_Cinematic_LC_Bossfight_PrepAscensionAndReward_",
            "Titan Dragon": "Dragontopia/Missions/TitanDragonBoss/MissionModule_Wait_DT_TitanDragonBoss_"}
ITSELF = {"Corrupted Master Controller": ("Genesis/Dinos/VRMainBoss/VRMainBoss_Character_", ("Easy", "Medium", "Hard")),
          "Rockwell Prime": ("Genesis2/Missions/ModularMission/FinalBattleAlt/Difficulties/{0}/RockwellNode_Character_BP_Boss_", LEVELS)}


def classes(paths) -> list:
    return list(dict.fromkeys(str(p).rsplit(".", 1)[-1] for p in paths or [] if p))


def of(path: str) -> dict:
    return files.table(f"/Game/{path}.{path.rsplit('/', 1)[-1]}_C")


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
    for boss, (path, ends) in ITSELF.items():
        for level, end in zip(LEVELS, ends):
            own = classes(of(path.format(level) + end).get("DeathGiveEngramClasses"))
            if more := set(own) ^ set(out[boss][level]):
                print(f"{boss} {level}: the boss itself and the table differ in", *sorted(more))
                out[boss][level] = classes(out[boss][level] + own)
    empty = [b for b, s in out.items() if not any(s.values())]
    out = {b: {level: got for level, got in s.items() if got} for b, s in out.items() if b not in empty}
    with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(out, fh, indent=1)
        fh.write("\n")
    print({b: [len(s.get(level, ())) for level in LEVELS] for b, s in out.items()}, "| without engrams:", empty, "|", len({e for s in out.values() for g in s.values() for e in g}), "engrams")
    more = [p for p in glob.glob(str(files.CONTENT / "**" / "MissionModule_*Boss*.uasset"), recursive=True) if re.search(rb"PlayerForceLearnEngrams", open(p, "rb").read())]
    if new := [p for p in more if not any(m.rsplit("/", 1)[-1].rstrip("_") in p for m in MISSIONS.values())]:
        print("missions that aren't in MISSIONS:", *new, sep="\n  ")
