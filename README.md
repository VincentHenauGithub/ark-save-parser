# ArkParse: A Python Library for Reading and Modifying ARK Save Files

**ArkParse** is a Python library designed for **ARK: Survival Ascended** players, server administrators, and modders. This library enables you to read, analyze, and modify ARK save files with an intuitive API. With ArkParse, you can access detailed information about players, structures, equipment, dinosaurs, and more, enabling powerful tools for automation, analysis, and customization.

## Introduction
Hi everyone,

I originally created this package to manage a private ARK server I started with a few friends. What began as a small project quickly grew into something much bigger than I expected!

The foundation for this work was built on the awesome efforts of [Kakoen](https://github.com/Kakoen) and their contributors, whose Java-based save file property parsing tools were a fantastic starting point. You can check out their work here: [Kakoen's ark-sa-save-tools](https://github.com/Kakoen/ark-sa-save-tools). However, since I'm more comfortable with Python, I decided to start my own package and expand on it significantly.

The package has grown to a pretty expansive set of tools that can be used to retrieve nearly everything in the save files, in a simple object oriented way.

I mainly use this package for server management tasks. Some highlights include:

 - Automatically changing server passwords to control when players can log in.
 - A voting system to reveal dino and base locations.
 - Sending random stats of the server to the chat
 - Monitoring player activity like when people log off and on and such
 - Randomly spawning bases with random loot for my friends to raid; probably my favorite feature (and the most complicated)

Hope you find it useful or inspiring or both! 😊

## Discord
If you use the library a lot or want to chat about functionalities, I made a discord for that, which you can join here: [discord](https://discord.gg/cStrkZVzFE).

## Disclaimer
I'm not a professional Python programmer, so if you come across anything that could be done better, please bear with me, or, feel free to contribute! 😉

Secondly, the package is not fully complete, with some elements missing, such as blueprints in the Classes section, formulas for calculating coordinates for other maps than Abberation, and more. However, I hope the package is designed in a way that makes it relatively easy for you to add your own needs to it.

Last, I've never made an open source package like this so if I'm doing something wrong or don't know some general rules of thumb, feel free to tell me!
I just hope it's usefull for someone!

---
## Features

- **Player API**: Retrieve player and tribe data, including inventory details.
- **Structure API**: Analyze and filter structures by location, owner, and other criteria, create heatmaps and more...
- **Equipment API**: Explore equipment, armor, and saddles. Retrieve blueprints or create and insert custom items.
- **Dino API**: Analyze dino data, generate heatmaps, find specific dinos, or track stats like mutations and levels. Dinos carry their in-game names: `dino.get_game_name()`, and `dino_name` and `dinos_named` in `arkparse.classes`.
- **Egg API**: Find fertilized eggs and embryos with their species, stats, mutations, sex, parents and place.
- **Base API**: Export and import entire bases for custom scenarios.
- **Stackable API**: Simple API for parsing basic resources, ammo, structure items and such...
- **Json API**: Simple API for exporting data as JSON.
- **Live server bridge**: Spawn, change and follow things on a running server through the ArkparseBridge mod. See the [bridge readme](https://github.com/VincentHenauGithub/ark-save-parser/blob/main/src/arkparse/bridge/README.md) and [examples](https://github.com/VincentHenauGithub/ark-save-parser/tree/main/examples/bridge).
- **Points shop**: Run an in-game shop with a program of your own, through the ArkparseShop mod. See the [shop readme](https://github.com/VincentHenauGithub/ark-save-parser/blob/main/src/arkparse/shop/README.md) and [examples](https://github.com/VincentHenauGithub/ark-save-parser/tree/main/examples/shop).
- **General Tools**: Create custom save file content or perform bulk modifications.

---
## Installation

### Standard Installation

Install via pip (Python 3.11 or newer):

```bash
pip install arkparse
```

For faster parsing, install with the optional Rust accelerator (requires pre-built wheels to be available on PyPI):

Current available wheels: MacOS, Windows and Linux; Python 3.9, 3.10, 3.11, 3.12, 3.13, 3.14 (3.13t and 3.14t)
```bash
pip install arkparse[fast]
```

### Recommended python version: Free-Threaded Python (~40% speedup)

ArkParse supports Python 3.13+ free-threaded builds (no-GIL), which provides additional performance benefits through parallel workloads. In my benchmarks this provides over **40% increased performance**, so I would highly recommend it!

ArkParse automatically detects if you are using free-threaded Python and parallelizes intensive tasks accordingly — no code changes required on your end.

Since free-threaded python is experimental I would advise using a virtual environment.

### Development Installation

For local development, clone and install in editable mode:

```bash
git clone https://github.com/VincentHenauGithub/ark-save-parser.git
cd ark-save-parser
pip install -e .
```

**Optional: Rust Accelerator (up to ~20% increased performance single threaded mode and ~5% in free threaded mode)**

The Rust accelerator is something I started and is still very much not finished, it currently provides some decent performance benefits but I would like to see this become a much larger benefit. I will update that package in the future.

Requires [Rust](https://rustup.rs/) and [maturin](https://www.maturin.rs/):
```bash
git clone https://github.com/VincentHenauGithub/arkparse-fast-core.git
cd arkparse-fast-core && pip install maturin && maturin develop --release
```

---

### 4. **Quickstart**

There are quite a few examples under the examples folder, organized by api. These should help you on your way for most of the package functionalities, some of them are listed below already.

#### a. **Player API: Retrieve Player and Inventory Information**

```python
from arkparse import AsaSave
from arkparse.enums import ArkMap
from arkparse.ftp.ark_ftp_client import ArkFtpClient
from arkparse.api.player_api import PlayerApi
from arkparse.object_model.misc.inventory import Inventory

player_api = PlayerApi('../../ftp_config.json', ArkMap.ABERRATION)
save = AsaSave(contents=ArkFtpClient.from_config('../../ftp_config.json', ArkMap.ABERRATION).download_save_file())

for player in player_api.players:
    inventory: Inventory = player_api.get_player_inventory(player, save)
    print(player)
    print(f"{player.name}'s inventory:")
    print(inventory)
    print("\n")
```

A tribe has its `admin_ids`, `alliances` and `rank_groups`, and a log you can search:

```python
from arkparse.tribe_log import TribeEvent

for tribe in player_api.tribes:
    for entry in tribe.search_log(TribeEvent.KILLED, since_day=100):
        print(f"{tribe.name}, day {entry.day}: {entry.what}, by {entry.who}")
```

Only English lines get an event. Any other line keeps its text, so `search_log(text="...")` still finds it.

---

#### b. **Structure API: Analyze Structures and Generate Heatmaps**

Retrieve and filter structures by owner, location, or type. Generate heatmaps for visualization and analysis.

```python
from pathlib import Path
from uuid import UUID
from typing import Dict

from arkparse import AsaSave, Classes
from arkparse.api import StructureApi
from arkparse.ftp import ArkFtpClient
from arkparse.enums import ArkMap
from arkparse.object_model.structures import StructureWithInventory

# retrieve the save file (can also retrieve it from a local path)
save_path = ArkFtpClient.from_config(Path("../../ftp_config.json"), ArkMap.ABERRATION).download_save_file(Path.cwd())
save = AsaSave(save_path)

structure_api = StructureApi(save)
owning_tribe = 0 # add the tribe id here (check the player api examples to see how to get the tribe id)

vaults: Dict[UUID, StructureWithInventory] = structure_api.get_by_class([Classes.structures.placed.utility.vault])
vaults_owned_by = [v for v in vaults.values() if v.owner.tribe_id == owning_tribe]

print(f"Vaults owned by tribe {owning_tribe}:")
for v in vaults_owned_by:
    print(v)
```

Structures also tell what they are doing. Every one has `is_locked`, `is_pin_locked`, `is_powered`, `is_activated`, `skin`, `colors`, `placed_at` and `saddle_dino_uuid` (the dino it is built on); a `Turret`, `Generator`, `CropPlot`, `Sign`, `Bed` or `DeathBag` has more:

```python
from arkparse.object_model.structures import Generator, Turret

for s in structure_api.get_all().values():
    if isinstance(s, Turret) and s.bullets is not None and s.bullets < 100:
        print(f"{s.get_short_name()} of {s.owner.tribe_name}: {s.bullets} bullets, {s.range}, {s.targets}")
    if isinstance(s, Generator) and s.is_activated:
        print(f"{s.get_short_name()} of {s.owner.tribe_name}: runs for {s.seconds_left()} more seconds")
```

A save leaves out what is at its default. Where that default is known you get it, where it isn't you get `None`. On a server with another `FuelConsumptionIntervalMultiplier`, give it to `seconds_left`.

---

#### c. **Equipment API: Manage Equipment and Blueprints**

```python
from pathlib import Path
from uuid import UUID
from typing import Dict

from arkparse.object_model.equipment.weapon import Weapon
from arkparse.saves.asa_save import AsaSave
from arkparse.ftp.ark_ftp_client import ArkFtpClient, ArkMap
from arkparse.api.equipment_api import EquipmentApi
from arkparse.classes.equipment import Weapons

# Retrieve save file
save_path = ArkFtpClient.from_config(Path("../../ftp_config.json"), ArkMap.ABERRATION).download_save_file(Path.cwd())
save = AsaSave(save_path)

equipment_api = EquipmentApi(save)

# Get all longneck blueprints
weapons: Dict[UUID, Weapon] = equipment_api.get_filtered(
    EquipmentApi.Classes.WEAPON,
    classes=[Weapons.advanced.longneck],
    only_blueprints=True
)

highest_dmg_bp = max(weapons.values(), key=lambda x: x.damage)
print(f"Highest damage on longneck bp: {highest_dmg_bp.damage}")
```

---

#### d. **Dino API: Analyze and Find Dinosaurs**

```python
from pathlib import Path

from arkparse.api.dino_api import DinoApi
from arkparse.enums import ArkMap
from arkparse.saves.asa_save import AsaSave
from arkparse.object_model.dinos.tamed_dino import TamedDino

save_path = Path.cwd() / "Aberration_WP.ark"  # Replace with path to your save file
save = AsaSave(save_path)
dino_api = DinoApi(save)

dinos = dino_api.get_all_tamed()

if dinos is None:
    print("No tamed dinos found")
    exit()

most_mutations: TamedDino = None
for dino in dinos.values():
    dino: TamedDino = dino
    curr = 0 if most_mutations is None else most_mutations.stats.get_total_mutations()
    if most_mutations is None or (dino.stats.get_total_mutations() > curr):
        most_mutations = dino

print(f"The dino with the most mutations is a {most_mutations.get_short_name()} with {int(most_mutations.stats.get_total_mutations())} mutations")
print(f"Location: {most_mutations.location.as_map_coords(ArkMap.ABERRATION)}")
print(f"Level: {most_mutations.stats.current_level}")
print(f"Owner: {most_mutations.owner}")
```

---

#### e. **JSON API: Export parsed data as JSON**

```python
from pathlib import Path

from arkparse import AsaSave
from arkparse.api.json_api import JsonApi

save_path = Path.cwd() / "Ragnarok_WP.ark" # replace with path to your save file
save = AsaSave(save_path) # loads save file
json_api = JsonApi(save) # initializes the JSON API

json_api.export_items() # exports items to JSON; all_item_classes=True adds structures as items, skins, costumes, dyes, trophies, ...
```

---

#### f. **Reparsing an updated save**

When you parse the same map repeatedly (each autosave, say), hand the new save the previous parse. Objects whose binary didn't change are taken over instead of parsed again, and changed objects reuse their unchanged properties. The result is identical to a fresh parse.

```python
from pathlib import Path

from arkparse import AsaSave

previous = AsaSave(Path("backups/Astraeos_WP_1.ark"))
previous.get_game_objects()  # only objects the previous save parsed can be reused

save = AsaSave(Path("Astraeos_WP.ark"), previous_save=previous)
objects = save.get_game_objects()  # releases `previous` once everything is parsed
print(save.reuse_stats)  # adopted / changed / new objects, reused properties
```

On two autosaves of a 300 MB Astraeos save taken 2h20m apart, 88% of the objects were unchanged and a full parse went from 33.6 s to 7.0 s. Adopted objects share their parsed property values with the previous save, so treat those as read-only. See [ex_07_reparse_updated_save.py](https://github.com/VincentHenauGithub/ark-save-parser/blob/main/examples/basic_parsing/ex_07_reparse_updated_save.py).

## Contributing

I welcome contributions! If you have updates to this library that you would like to share, feel free!

Special thanks go to [O-S Marin](https://github.com/K07H) for many contributions to the library!
Check out his Arkparse powered save visualizer, [ASI (Ark-Save-Inspector)](https://github.com/K07H/ASA-Save-Inspector) Spoiler alert: it's pretty awesome 😊 

---

## License

This project is licensed under the MIT License. See the [LICENSE](https://github.com/VincentHenauGithub/ark-save-parser/blob/main/LICENSE) file for details.

What changed per version is in the [changelog](https://github.com/VincentHenauGithub/ark-save-parser/blob/main/CHANGELOG.md).

---
## Feedback & Support

- **Issues or Feature Requests**: Open an issue on the repo!
- **Help**: If you need help for something specific, you can always message me, I will try to help you out

## Donation

If you really really love this package you can [donate here](https://www.paypal.com/donate/?hosted_button_id=BV63CTDUW7PKQ)
There is no need, but I also won't say no 😊


