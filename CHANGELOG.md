# Changelog

## Unreleased (since 0.7.1)

### Changed: check your code
- `arkparse.loot` is now `arkparse.config.loot`: write `from arkparse.config.loot.model import CrateLoot`.
- `StackableApi.get_all(AMMO)` gives only ammunition and `get_all(RESOURCE)` no longer does; `get_all()` gives all stacks. `get_by_class` is unchanged.
- Python 3.11 or newer is needed. That was already so, because of numpy; now the package says it.
- Armor, durability and insulation of equipment without a saved value now come from the game's own data, so some numbers differ from 0.7.1.
- `JsonApi.export_items`: BattleRig parts and Armadoggo gear only have the stats they have in the game. Parts always had a `Damage`, gear always an `Armor` and insulation.

### New: live servers
- `arkparse.bridge`: find, spawn and change things on a running server through the ArkparseBridge mod. See its [readme](src/arkparse/bridge/README.md), the [examples](examples/bridge) and, for other languages, the [API description](src/arkparse/bridge/asyncapi.md).
- `arkparse.shop`: run a points shop in the game through the ArkparseShop mod. See its [readme](src/arkparse/shop/README.md), the [examples](examples/shop) and the [API description](src/arkparse/shop/asyncapi.md).
- Both have a simulated server to try things on: `arkparse.bridge.testing` and `arkparse.shop.testing`.
- An RCON client that keeps its connection open.

### New: save files
- Dinos: breeding state, mating, pregnancy, cuddles and gene traits. Mutation points, imprint, age and inventory can be set.
- Dinos carry the game's own names (Bloodstalker for the class BogSpider): `Dino.get_game_name()`, `dino_name` and `dinos_named` in `arkparse.classes`, and `GameName` in the JSON export. `IsGameNameKnown` is false where the name comes from the class, as for mods.
- Which engrams a boss unlocks, per difficulty, for the bosses of all maps: `boss_engrams()` and `bosses_of(engram)` in `arkparse.classes.boss_engrams`.
- Tamed dinos: `taming_effectiveness` (also in the JSON export) and `downloaded_at`, when a dino arrived from another server.
- Items: `skin`, and `crafted_skill_bonus` for equipment.
- Fertilized eggs and embryos, with species, stats, mutations and parents (`EggApi`).
- Structures: locks, power, skins, colors and the dino they are built on; more for turrets, generators, crop plots, signs, beds and death bags.
- Tribes: admins, alliances, rank groups and a log you can search.
- `StackableApi` counts what is in dedicated storage boxes.
- `ObjectOwner.matches_or_unknown` says by name what `==` does: a missing tribe or player fits everybody.
- `PlayerApi.left_out_players` and `left_out_tribes` list the records that couldn't be read, with the reason.
- Wild dinos in version 10 hibernation stores are read.
- Bases can be turned when they are moved or imported (`yaw=`).
- `arkparse.basegen` generates raid bases and floating hubs.
- Saves are read faster: opening one, everything that asks for certain classes, `BaseApi.get_all_bases` and the players of a server with many tribes.
- `EquipmentApi` also gives harpoon launchers, Tek railguns, electric prods, climbing picks and Goo guns (weapons), and Mek backpacks and Doggo saddles (saddles).
- `EquipmentApi` has two new kinds: `COMPANION_GEAR` (`get_companion_gear`), what an Armadoggo wears next to its saddle, and `VEHICLE_PART` (`get_vehicle_parts`), the parts of a BattleRig. The quality of a part and the armor of the armor plate are given as they are saved.
- `JsonApi.export_items(all_item_classes=True)` also exports structures as items, skins, costumes, dyes, trophies and every other item class.

### New: server settings and maps
- `arkparse.config`: read and write Game.ini, GameUserSettings.ini and Engine.ini, with a catalogue of the settings and the game's loot tables.
- FTP: a settings file is put up whole or not at all, and a save can be replaced.
- `arkparse.terrain`: ground height, water and floors. The terrain packs can't be downloaded yet.
- A warning in the log when map coordinates are asked for on Crystal Isles or Deimos: those maps aren't measured yet, so the numbers differ from the game's.
- Map pictures for Astraeos, Extinction, Genesis 2, Ragnarok, Scorched Earth, The Center and Valguero.

### Fixed
- `from_inventory_item` of weapons, armor and saddles works; it always failed. Shields and the new kinds have it too.
- Uploaded equipment (`PlayerApi.cluster_data`) shows the stats of its class; durability was far too low. An uploaded item trait, Thrall glider or saddle of a mod no longer stops the cluster file from being read.
- Asking a dino in a cryopod for its location made the box it is in vanish from searches by place, and could crash `BaseApi.get_all_bases`.
- `StructureApi.remove_at_location` with only a tribe name or only an id also removed structures that have none.
- `StructureApi.filter_by_owner(invert=True)` gave everything instead of the others.
- Heatmaps cover the whole map at any `resolution`, and pieces just off the map no longer count at the opposite edge.
- `PlayerApi.get_xp()` and `get_player_with(Stat.XP)` work without a player name. `get_player_inventory` and `get_player_location` work without passing the save.
- Dino searches by class look in Dino Depot balls too, and `get_all(include_babies=False)` leaves out babies that were read before.
- On maps with two parts (Genesis) a search by place without `sub_map_name` says what is missing instead of crashing.
- `Classes.dinos.magmasaur` finds Magmasaurs: its path was cut off.
- Objects that can't be read in one save are no longer skipped in the next one, and reading leaves the log settings alone.

Older versions: see the [releases](https://github.com/VincentHenauGithub/ark-save-parser/releases) and [tags](https://github.com/VincentHenauGithub/ark-save-parser/tags).
