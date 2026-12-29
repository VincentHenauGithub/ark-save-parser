"""Build src/arkparse/assets/config/keys.json from the TSV inputs in this folder.

Inputs (descriptions are our own short paraphrases; facts from ark.wiki.gg's Server configuration page):
- wiki_game.tsv: Game.ini [/script/shootergame.shootergamemode]
- wiki_gus.tsv:  GameUserSettings.ini sections
- extra.tsv:     keys found in real server files or the DevKit but missing from the wiki tables
- engine.tsv:    Engine.ini networking keys (Unreal engine settings; other Engine.ini sections pass through)
- help.tsv:      clearer descriptions and examples for the workbench, by key (and file when a key is in
                 several files); an empty description keeps the one from the tables above

Run: python tools/config_catalog/build.py
"""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

HERE = Path(__file__).parent
OUT = HERE.parent.parent / "src" / "arkparse" / "assets" / "config" / "keys.json"

GAME = "Game.ini"
GUS = "GameUserSettings.ini"
ENGINE = "Engine.ini"
CMD = "CommandLine"
GAME_SECTION = "/script/shootergame.shootergamemode"

STAT_INDICES = ["Health", "Stamina", "Torpidity", "Oxygen", "Food", "Water", "Temperature", "Weight",
                "MeleeDamage", "MovementSpeed", "Fortitude", "CraftingSpeed"]
ITEM_STAT_INDICES = ["GenericQuality", "Armor", "MaxDurability", "WeaponDamagePercent", "WeaponClipAmmo",
                     "HypothermalInsulation", "Weight", "HyperthermalInsulation"]

# Keys Nitrado sets itself from its control panel at start ("deploy both"): file key -> panel path.
NITRADO = {
    "ActiveMods": ("config.active-mods", False),
    "DestroyTamesOverLevelClamp": ("config.DestroyTamesOverLevel", False),
    "CrossARKAllowForeignDinoDownloads": ("start-param.CrossARKAllowForeignDinoDownloads", False),
    "MinimumDinoReuploadInterval": ("start-param.MinimumDinoReuploadInterval", False),
    "AutoDestroyStructures": ("start-param.AutoDestroyStructures", False),
    "converttostore": ("general.ConvertToStoreOnNextStartup", False),
    "DisableCustomCosmetics": ("config.DisableCustomCosmetics", False),
    "ForceRespawnDinos": ("config.ForceRespawnDinos", False),
    "NoBattlEye": ("general.battleye", True),  # inverted: battleye on = NoBattlEye off
    "servergamelog": ("config.servergamelog", False),
    "UseItemDupeCheck": ("general.UseItemDupeCheck", False),
    "usestore": ("general.UseStore", False),
}

# Command-line flags/options that only Nitrado's panel can set (there is no ini line for them).
COMMAND_LINE = [
    ("AutoDestroyStructures", "bool", "False", "Enables auto-destruction of old structures (see AutoDestroyOldStructuresMultiplier)."),
    ("converttostore", "bool", "False", "Converts the save to the new store format at the next start."),
    ("DisableCustomCosmetics", "bool", "False", "Blocks custom cosmetic mods."),
    ("ForceRespawnDinos", "bool", "False", "Respawns all wild creatures at the next start."),
    ("NoBattlEye", "bool", "False", "Starts the server without BattlEye."),
    ("servergamelog", "bool", "False", "Writes the server game log (needed for RCON getgamelog)."),
    ("UseItemDupeCheck", "bool", "False", "Extra checks against item duplication."),
    ("usestore", "bool", "False", "Uses the per-file store for players and tribes."),
]

# key -> typed model (arkparse.config.typed); filled for the structured keys
MODELS = {
    "ConfigOverrideSupplyCrateItems": "CrateLoot",
    "ConfigOverrideItemMaxQuantity": "MaxQuantity",
    "ConfigOverrideItemCraftingCosts": "CraftingCost",
    "ConfigAddNPCSpawnEntriesContainer": "SpawnContainerEdit",
    "ConfigOverrideNPCSpawnEntriesContainer": "SpawnContainerEdit",
    "ConfigSubtractNPCSpawnEntriesContainer": "SpawnContainerEdit",
    "NPCReplacements": "Replacement",
    "OverrideNamedEngramEntries": "EngramOverride",
    "OverrideEngramEntries": "EngramOverride",
    "EngramEntryAutoUnlocks": "AutoUnlock",
    "LevelExperienceRampOverrides": "ExperienceRamp",
    "DinoClassDamageMultipliers": "ClassMultiplier",
    "DinoClassResistanceMultipliers": "ClassMultiplier",
    "DinoClassSpeedMultipliers": "ClassMultiplier",
    "TamedDinoClassDamageMultipliers": "ClassMultiplier",
    "TamedDinoClassResistanceMultipliers": "ClassMultiplier",
    "TamedDinoClassSpeedMultipliers": "ClassMultiplier",
    "TamedDinoClassStaminaMultipliers": "ClassMultiplier",
    "HarvestResourceItemAmountClassMultipliers": "ClassMultiplier",
    "DinoSpawnWeightMultipliers": "SpawnWeight",
    "CheatTeleportLocations": "TeleportLocation",
}

GROUP_RULES = [  # first match wins: (group, regex on key)
    ("Loot", r"SupplyCrate|LootCrate|ExcludeItemIndices|FishingLoot|CrateSpawn"),
    ("Items", r"ItemMaxQuantity|CraftingCost|ItemStat|StackSize|Spoil|ItemDecomposition|CraftingSkill|CustomRecipe|Wireless|ItemSpoiling"),
    ("Breeding", r"Baby|Mating|Egg|Imprint|Mature|Breeding|MateBoost|Cuddle|Mutagen"),
    ("Experience", r"XP|Experience|Engram|LevelUp"),
    ("Stats", r"PerLevelStats|BaseStatMultipliers|Resistance|Damage|Health|Stamina|Food|Water|Torpor|Oxygen|FallSpeed|SpeedLeveling|Swim"),
    ("Creatures", r"Dino|Tame|Taming|NPC|Spawn|Flyer|Unicorn|Cryo|Raid|Gacha|Armadoggo|IceFox|Unclaim|Saddle|Platform"),
    ("Harvesting", r"Harvest|Resource|Crop|Poop|Hair"),
    ("Structures", r"Structure|Turret|Generator|Bunker|Decay|Pipe|Pickup|Replicator|Building|Gate|Hexagon|Prevention"),
    ("Transfers", r"Tribute|Download|Upload|Transfer|CrossARK"),
    ("Tribes", r"Tribe|Alliance"),
    ("PvP / PvE", r"PvP|PvE|Offline|FriendlyFire|Hardcore|Respawn|Gamma"),
    ("World", r"Day|Night|Time|Temperature|Weather|Fog|Volcano|Difficulty|Supply|Buff|Mission|Genesis|Kaiju|Outpost"),
    ("Server", r"."),
]

SECRET = re.compile(r"password$", re.I)


def group_of(key: str) -> str:
    for g, rx in GROUP_RULES:
        if re.search(rx, key, re.I):
            return g
    return "Server"


def entry(file, section, key, type_, default, game, repeat, meaning):
    e = {"file": file, "section": section, "key": key, "type": type_, "default": default or None,
         "game": "ASA" if game == "ASA" else "both", "repeat": bool(repeat), "group": group_of(key),
         "description": meaning.strip()}
    if file == ENGINE:
        e["group"] = "Engine (network)"
    if type_ == "indexed":
        e["indices"] = "item_stats" if key.startswith("ItemStatClamps") else "stats"
        e["repeat"] = True
    if key in MODELS:
        e["model"] = MODELS[key]
    if key in NITRADO:
        e["nitrado_path"], inv = NITRADO[key]
        if inv:
            e["nitrado_inverted"] = True
    if SECRET.search(key):
        e["secret"] = True
    if "deprecated" in meaning.lower():
        e["deprecated"] = True
    return e


def read_tsv(name):
    p = HERE / name
    if not p.exists():
        return []
    with p.open(encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE))


def apply_help(keys):
    """help.tsv: a better description and an example per key; warns about rows naming no key."""
    by_key = {}
    for k in keys:
        by_key.setdefault(k["key"].lower(), []).append(k)
    for r in read_tsv("help.tsv"):
        if None in r:
            print(f"help.tsv: too many columns for {r['key']}")
        r = {c: (r.get(c) or "") for c in ("key", "file", "description", "example")}
        targets = [k for k in by_key.get(r["key"].lower(), []) if not r["file"] or k["file"] == r["file"]]
        if not targets:
            print(f"help.tsv: no key {r['file'] + ':' if r['file'] else ''}{r['key']}")
            continue
        for k in targets:
            if r["description"].strip():
                k["description"] = r["description"].strip()
            if r["example"].strip():
                k["example"] = r["example"].strip()


def build():
    keys = []
    for r in read_tsv("wiki_game.tsv"):
        keys.append(entry(GAME, GAME_SECTION, r["key"], r["type"], r["default"], r["game"],
                          r["repeat"] == "yes", r["meaning"]))
    for r in read_tsv("wiki_gus.tsv"):
        keys.append(entry(GUS, r["section"], r["key"], r["type"], r["default"], r["game"], False, r["meaning"]))
    for r in read_tsv("extra.tsv"):
        keys.append(entry(r["file"], r["section"], r["key"], r["type"], r["default"], r["game"],
                          r.get("repeat") == "yes", r["meaning"]))
    for r in read_tsv("engine.tsv"):
        keys.append(entry(r["file"], r["section"], r["key"], r["type"], r["default"], r["game"],
                          r.get("repeat") == "yes", r["meaning"]))
    for key, t, d, meaning in COMMAND_LINE:
        keys.append(entry(CMD, "", key, t, d, "both", False, meaning))

    apply_help(keys)

    seen, out = set(), []
    for k in keys:
        ident = (k["file"], k["section"].lower(), k["key"].lower())
        if ident in seen:
            continue
        seen.add(ident)
        out.append(k)
    out.sort(key=lambda k: (k["file"], k["section"].lower(), k["key"].lower()))

    doc = {
        "about": "Server configuration keys for ARK: Survival Ascended. Built by tools/config_catalog/build.py.",
        "files": {GAME: [GAME_SECTION], GUS: ["ServerSettings", "SessionSettings", "/Script/Engine.GameSession",
                                               "MessageOfTheDay", "Ragnarok"], CMD: [""],
                  ENGINE: sorted({r["section"] for r in read_tsv("engine.tsv")})},
        # files whose other sections are not mods but plain engine settings (console variables and the like)
        "passthrough": {ENGINE: "engine"},
        "client_sections": ["/Script/Engine.GameUserSettings", "/Script/ShooterGame.ShooterGameUserSettings",
                            "ScalabilityGroups", "/Script/Engine.InputSettings"],
        "tool_sections": ["Beacon", "ArkparseWorkbench"],
        "indices": {"stats": STAT_INDICES, "item_stats": ITEM_STAT_INDICES},
        "groups": [g for g, _ in GROUP_RULES] + ["Engine (network)"],
        "keys": out,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return doc


if __name__ == "__main__":
    d = build()
    print(f"{len(d['keys'])} keys -> {OUT}")
