# ArkparseBridge

ArkparseBridge lets a Python program look at and change a **running** ARK: Survival Ascended server: find and spawn dinos, give items, place structures, follow kills and logins, and more. The rest of arkparse works on save files; the bridge works live, while people play.

It has two halves:

- **The mod**, ArkparseBridge, [CurseForge](https://www.curseforge.com/) project `1872293`. It runs on the server only.
- **The Python client**, `arkparse.bridge`, described here.

This page describes mod version **0.40.0**. Features that need a newer mod than the first ones say so, like *(0.22)*. `client.hello()` tells you which version a server runs.

New since 0.32:

- **0.33:** loot tables and bag chances without a restart (`loot`, `set_loot`), breeding and taming of living dinos (`breeding`), the dino in a cryopod (`pod`), and in `perf` when each longest run was.
- **0.34:** `track_config(records=0)` keeps nothing about players.
- **0.35:** dinos the game calls untameable can be spawned as tames, `cryo` never loses a dino to an empty pod (`not_tamed`, `empty_pod`), and `query(short=True)` gives short rows.
- **0.36:** the engrams a player has, and unlocking more (`engrams`, `unlock_engrams`).
- **0.37:** engrams hidden for everybody while the server runs (`hide_engrams`), the fertilized eggs on the ground (`eggs`), the account of a dino's imprinter (`imprinter_id`), and a player's level, points, experience, hexagons and health (`character`, `set_character`).

Not using Python? [asyncapi.md](asyncapi.md) describes every command, answer and event of the mod.

**Contents:** [How it works](#how-it-works) · [Functions at a glance](#functions-at-a-glance) · [Setup](#setup) · [Read this first](#read-this-first) · [Examples](#examples) · [Reference](#reference) · [Errors](#errors) · [Limits](#limits) · [Testing without a server](#testing-without-a-server) · [The protocol](#the-protocol)

## How it works

Commands go in over RCON. RCON gives no direct answer to them: the mod writes its replies to the server's game log, and the client reads them from there.

```mermaid
sequenceDiagram
    participant P as Your program
    participant C as BridgeClient
    participant S as ARK server (RCON)
    participant M as ArkparseBridge mod
    participant L as Game log
    P->>C: client.notify("Hello")
    C->>S: ScriptCommand AB k3f9.2 notify player=all text=Hello
    S->>M: passes the command on
    M->>L: [AB] k3f9.2 ok {"sent":4}
    loop until the reply with id k3f9.2 is there
        C->>S: GetGameLog
        S->>C: new log lines
    end
    C->>P: 4
    Note over M,L: Events, such as a kill,<br/>go to the same log unasked
```

## Functions at a glance

Every box lists methods of `BridgeClient`.

```mermaid
flowchart LR
    C(["BridgeClient"])
    C --> G1["<b>Connection and safety</b><br/>hello · supports · has · require<br/>config · perf<br/>batch · call · late · waiting"]
    C --> G2["<b>Look things up</b><br/>query · find · get · eggs<br/>breeding · near · state"]
    C --> G3["<b>Dinos</b><br/>spawn_dino · spawn_dinos<br/>dino · order · cryo · pod<br/>made · keep_dino"]
    C --> G4["<b>Items</b><br/>give · fill · take<br/>inventory · gene_scanner<br/>bags · bring_bag<br/>gear · repair<br/>chibis · chibi_state · move_chibi_xp · set_chibi_xp<br/>my_chibi · mark_chibi · bring_chibi<br/>safe_put · safe_give · safe_list"]
    C --> G5["<b>Structures and bases</b><br/>spawn_structure · spawn_structures<br/>structure · link · wall<br/>check_build · build<br/>build_export · undo_build"]
    C --> G6["<b>Players</b><br/>players · notify · tp<br/>stat_points · craft_points<br/>character · set_character<br/>engrams · unlock_engrams<br/>drop_engrams · hide_engrams<br/>buff · hurt · cheat"]
    C --> G7["<b>Live events</b><br/>events · track · untrack<br/>track_config · watch · unwatch<br/>zone · zones · zone_off"]
    C --> G8["<b>Records</b><br/>stats · reset_stats<br/>history · iter_history · deathcaches<br/>stored_events · iter_stored_events<br/>stored_who"]
    C --> G9["<b>Clean up</b><br/>destroy · destroy_count · clear"]
```

## Setup

1. Add mod `1872293` to your server's mod list and restart it.
2. Switch RCON on, with an admin password. Without a password the RCON port doesn't answer.
3. Connect:

```python
from arkparse.api import RconApi
from arkparse.bridge import BridgeClient, RconTransport

rcon = RconApi("your-host", 27020, "your-rcon-password")
client = BridgeClient(RconTransport(rcon))

info = client.hello()
print(info.mod, info.map, info.verbs)
```

`BridgeClient` options:

| Option | Default | Meaning |
|---|---|---|
| `timeout` | 10 | Seconds to wait for a reply. Each part of a long reply starts the wait again |
| `poll` | 0.25 | Seconds between two looks at the log |
| `retries` | 1 | How often an unanswered command is tried again. A command that changes something is only sent again if the mod can recognise the repeat *(0.24)*; with older mods the client sends it once and waits longer instead |
| `patience` | 300 | Longest wait, in seconds, for a command the mod says it is still working on *(0.28)*. See [Limits](#limits) |

## Read this first

> [!WARNING]
> **Only one program may read a server's game log.** The server hands each log line to one reader only. If two programs poll the same server (two scripts, or a script and a chat bot or admin tool that calls `GetGameLog`), they steal each other's lines, and replies and events go missing. Inside one program, share a single `RconApi` between everything that reads the log: it gives every subscriber all lines.

> [!WARNING]
> **A timeout doesn't mean the command failed.** After a `BridgeTimeout` you don't know whether the dino was spawned or the items were given. Look first, with `query` or `inventory`, before you send a new command. See [Errors](#errors).

> [!CAUTION]
> **There is no undo.** `destroy`, `clear`, `dino(kill=True)`, `dino(destroy=True)`, `near(kill=...)`, `take`, `hurt`, `cheat` and a `zone` with rules act on the live world at once. To see what is there, use `query`, which can't change anything. Then remove what you found by id.

Good to know:

- **Units** are the game's own: 100 units are 1 metre, a foundation is 300 wide.
- **`team`** is the tribe id (or the player's id without a tribe). `players()` shows it. Numbers below 50000 belong to the game itself, so a dino given such a team doesn't count as tamed. A tame that was unclaimed has team 2000000000.
- **Player ids** are the `id` in `players()`. Each survivor has its own; `account` *(0.23)* stays the same for all survivors of one person.
- **Tags** you put on dinos and structures are gone after a server restart. Keep the ids if you need them later.
- **Areas** are circles seen from above, given as `x, y, r`. `destroy` with `r` needs `x` and `y` too.
- **Give a height (`z`) when you know it** *(0.26)*: `z=` with `query` and `destroy`, or `area=(x, y, r, z)`. Only what is within 100 m above or below it counts then, and the server finds it much faster. Older mods ignore the height, so there a `destroy` with `z` still takes everything in the circle.
- **Names and messages** can have accents, Greek, Cyrillic, curly quotes, `€` and line breaks *(0.25)*. Emoji and other scripts, such as Chinese, arrive as codes like `%F0%9F`. Before 0.25 use plain ASCII. Each such character takes at least 6 of the 466 a command can have.

## Examples

Short scripts in [examples/bridge](../../../examples/bridge). They run against a simulated server, so you can try them right away. Only ex_14 needs something from you: the folder of an exported base.

| Example | Shows |
|---|---|
| [ex_01_connect](../../../examples/bridge/ex_01_connect.py) | Connecting, version and commands |
| [ex_02_find_dinos](../../../examples/bridge/ex_02_find_dinos.py) | Finding dinos |
| [ex_03_spawn_dino](../../../examples/bridge/ex_03_spawn_dino.py) | Spawning a wild and a tamed dino |
| [ex_04_change_dino](../../../examples/bridge/ex_04_change_dino.py) | Changing and moving a dino |
| [ex_05_give_items](../../../examples/bridge/ex_05_give_items.py) | Giving items to a player |
| [ex_06_spawn_structure](../../../examples/bridge/ex_06_spawn_structure.py) | Placing a filled storage box |
| [ex_07_build_base](../../../examples/bridge/ex_07_build_base.py) | Building several linked pieces |
| [ex_08_players](../../../examples/bridge/ex_08_players.py) | Listing players, sending a message |
| [ex_09_live_events](../../../examples/bridge/ex_09_live_events.py) | Following kills and deaths |
| [ex_10_stored_events](../../../examples/bridge/ex_10_stored_events.py) | Reading events you missed |
| [ex_11_batch](../../../examples/bridge/ex_11_batch.py) | Several commands at once |
| [ex_12_safety_settings](../../../examples/bridge/ex_12_safety_settings.py) | Limiting what the bridge may do |
| [ex_13_remove_dinos](../../../examples/bridge/ex_13_remove_dinos.py) | Removing dinos (**destroys**) |
| [ex_14_build_from_export](../../../examples/bridge/ex_14_build_from_export.py) | Building an exported base |
| [ex_15_zones](../../../examples/bridge/ex_15_zones.py) | Following who enters an area, and keeping it free of buildings |
| [ex_16_dino_orders](../../../examples/bridge/ex_16_dino_orders.py) | Letting tamed dinos follow or stay |
| [ex_17_death_bag](../../../examples/bridge/ex_17_death_bag.py) | Bringing a player what they lost when they died |
| [ex_18_safe](../../../examples/bridge/ex_18_safe.py) | Keeping an item in the safe and handing it out (**takes an item**) |
| [ex_19_raid](../../../examples/bridge/ex_19_raid.py) | Checking a base's turrets, and following who damages it |
| [ex_20_spawn_once](../../../examples/bridge/ex_20_spawn_once.py) | Spawning a dino that can't be made twice |
| [ex_21_find_everywhere](../../../examples/bridge/ex_21_find_everywhere.py) | Searching the whole map in pages |
| [ex_22_take_items](../../../examples/bridge/ex_22_take_items.py) | Taking an exact number of an item (**takes items**) |

## Reference

### Connection and safety

| Method | Does |
|---|---|
| `hello()` | Returns a `ServerInfo`: `mod`, `map`, `verbs`, `limits`, `enabled`, `deny` |
| `supports(verb)` | True if the server has this command and doesn't refuse it |
| `require(verb)` | The same check, but raises `Unsupported`, or `BridgeError` if the server refuses the command |
| `has(feature)` | True if the mod names this feature in `hello`: `"once"` *(0.24)*, `"fields"` *(0.25)*, `"stacks"` *(0.26)*, `"broken"`, `"notify_area"` *(0.27)*, `"queue"` *(0.28)*, `"raids"`, `"tame_death"`, `"zones"`, `"pages"` *(0.29)*, `"made"` *(0.30)*, `"breeding"`, `"pods"`, `"loot"` *(0.33)* |
| `config(...)` *(0.18)* | Reads the safety settings, or changes the ones you give |
| `batch([(verb, args), ...])` *(0.15)* | Runs several commands together. Returns one result per command; a failed one is a `BridgeError` in the list, not an exception. With `wait=False` it only sends them and returns an empty list, so you don't hear whether they worked |
| `call(verb, args)` | Sends any command as it is and returns the reply |
| `late(req_id)` | The reply to a call that timed out, if it came in since |
| `waiting(seconds)` | For the calls inside a `with`: another limit for long commands. See [Limits](#limits) |
| `perf(reset=False)` *(0.25)* | How long the mod's own work takes on the server: `rows` with `name`, `runs`, `avg_ms` and `max_ms`, longest first, and `max_at` *(0.33)*, the unix time of the longest run. `reset=True` starts the count again after this answer. From 0.28 also `queue`, the long commands at work or waiting, and `unfinished`, those a restart cut off |

Settings of `config`, saved on the server:

| Setting | Default | Meaning |
|---|---|---|
| `enabled` | True | False switches off every command except `hello` and `config` |
| `deny` | `["cheat"]` *(0.23)* | Commands to refuse. A new list replaces the old one; `[]` allows everything. A server that already ran an older version keeps its saved list: send `config(deny=["cheat"])` once |
| `max_destroy_r` | 50000 | Largest radius for `destroy`, `clear`, `dino`, `structure`, `near` and `order` |
| `max_spawns_min` | 600 | Most `spawn` commands a minute (`wall` isn't counted) |
| `cryo_cooldown_s` *(0.19)* | -1 | Seconds a player waits after deploying a cryopod. 0 is none, -1 the game's own time |
| `cryo_sickness_s` *(0.19)* | -1 | Seconds of cryo sickness on the deployed dino, same values |
| `one_log` *(0.26)* | False | True writes the mod's lines only to the game log, which RCON reads, and no longer to `ShooterGame.log` as well |
| `queue_ms` *(0.28)* | 5 | Milliseconds of work on long commands in one server tick. 0 does each command all at once, which can make the server stutter |
| `zone_rules_s` *(0.29)* | 2 | Seconds between two looks of the zones' rules at pieces and dinos, one time for all zones. Kept as you give it, but the mod works with 0.5 to 60. See [Zones](#zones) |

These settings guard against mistakes, not against people: anyone with the RCON password can change them. Denying `destroy` alone also doesn't stop all removing, because `dino`, `near`, `structure`, `clear`, `take`, `zone` and `hurt` can do harm too.

### Look things up

| Method | Does |
|---|---|
| `query(x, y, r, kind="dino", cls=, team=, tag=, limit=, z=)` | Dinos or structures (`kind="structure"`) in a circle, as `ActorRef`s with `id`, `cls`, `position` and the full state in `raw`. `cls` is the exact class name, like `Rex_Character_BP_C` |
| `eggs(cls=, team=, area=, limit=100, wild=False)` *(0.37)* | The fertilized eggs on the ground, of nests and of players: `class` (of the item), `pos`, `level`, points per stat (`base`, `mutated`), `colors`, `traits`, `hatch_s` and `by`, who dropped it (empty for a nest's). `wild` leaves out those of players and tames, `.total` counts them all. The nest itself is a structure |
| `find(kind="dino", cls=, team=, tag=, area=)` *(0.29)* | The same for searches with many results, on the whole map or in an `area`. It reads them page by page while you loop over it, so the server never has to send them all at once. What disappears meanwhile is left out. Don't wait over a minute between two pages |
| `get(what, kind=)` *(0.12)* | Everything about one thing. `what` is an id with `kind` `"dino"`, `"structure"`, `"player"`, `"item"` or `"tribe"`, or an object arkparse read from a save |
| `breeding(dino)` *(0.33)* | A living dino as `dino` gives it, plus `breeding` (`can_mate`, `mating_ready_in` in seconds, `pregnancy` with its percentage and the baby's stats, `next_cuddle_time`, `wants_cuddle`, `cuddle_type`, ...) and, for a wild one, `taming` (`affinity`, `required`, `percentage`). The names are those of arkparse's `TamedDino`. Who the father is can't be read live |
| `loot()`, `set_loot(table)`, `set_bag_chance(dino, value)`, `reset_loot(what)` *(0.33)* | Loot without a restart: what a dino drops, what new supply crates hold (`CrateLoot`, as in a Game.ini line) and how often a kind of dino leaves a bag. Until the server restarts; `loot()` tells what is changed |
| `near(x, y, z, r, h=1500)` *(0.22)* | Living players and tamed dinos around a point. **With `kill=<radius>` every dino within that radius dies, tamed ones too**. With `bodies=<radius>` *(0.30)* dead dinos there go away, and what they carried stays in a bag for half an hour |
| `state(id)`, `state(area=(x, y, r))` *(0.29)* | Can a base defend itself? Lists the structures that need power or fuel, can be switched on, or shoot, with what applies of `powered`, `on`, `fuel`, `ammo`, `range`, `targets` and `ready` (a turret that would shoot). `team=` and `cls=` narrow it down |

A `query` without `z` goes through every dino or structure on the map in one server tick, so ask few and narrow questions rather than many in a loop. With `z` *(0.26)* the server looks only around that place. `get` with the id of a structure or a tamed dino doesn't go through the map either *(0.25)*; with the id of a wild dino it does.

Dino ids are the same live and in the save (`<DinoID1>_<DinoID2>`). Structure ids are `s` plus the StructureID. A save's UUIDs don't exist on the live server; `get(uuid, save=save)` looks the right id up for you.

### Dinos

| Method | Does |
|---|---|
| `spawn_dino(DinoSpec(...))` | Spawns a dino and returns its `ActorRef` |
| `spawn_dinos([...])` | The same for a list |
| `spawn_dino(spec, keep=True)` *(0.30)* | The same, and the world save remembers the dino under `spec.tag`. One tag is one dino for good: a second spawn with it makes nothing and returns the older one, with `existed` |
| `made(tag)` *(0.30)* | Whether a dino with that tag was ever made, also when it is dead or in a cryopod now: `{"row", "since", "now", "pending"}`. `row["removed"]` is when the bridge itself took it away. No row says "never made" only for a request after `since`, that can't arrive any more, with `pending` false |
| `keep_dino(id, tag)` *(0.30)* | Remembers a dino that is there already, for `made` |
| `order(id, ...)` *(0.29)* | Gives orders to tamed dinos: `follow=<player id>` or `stay=True`, `stance=` `"passive"`, `"neutral"`, `"aggressive"` or `"flee"`, and `attack=` a dino id or a player id. Returns what each dino does now |
| `dino(id, ...)` | Changes a dino and returns its new state |
| `cryo(id, player=)` or `cryo(id, into=)` *(0.7)* | Moves a dino into a cryopod, in a player's inventory or in a container. Before 0.30 the pod looks empty until the player moves it |
| `pod(item_id, where=)` *(0.33)* | The dino in a cryopod, without letting it out: `{"id", "class", "owner", "dino", "saddle"}`. `dino` has the id, levels, points, colors, traits, imprint, mutations and `mating_ready_in`, or is `None` for an empty pod. Give `where` (`"player"` or `"structure"`) if you know it, or the mod looks through every inventory |

`DinoSpec(blueprint, transform, ...)`:

- `level`, **or** `base_points` for exact stats. `mutated_points` and `tamed_points` add to them. Points are given by stat: `{"HEALTH": 40, "MELEE_DAMAGE": 35}`.
- `owner=Owner(team, player_id=, player_name=, tribe_name=)` makes it tamed. `name`, `tamed_points` and `imprint_pct` need an owner.
- `is_female`, `colors` (up to six ids), `baby_age` (0 to 1), `neutered`, `imprinter_name`, `tag`. `imprinter_id` *(0.37)* is the imprinter's account (`account` in `players`): the rider's bonus goes by it, the name is only shown.
- `gene_traits` *(0.7)*: `["Name[tier]"]`. The game gives many new dinos a random trait of its own; with `exact_traits=True` *(0.31)* the dino has only yours, or none.
- `inventory`: a list of `ItemSpec`; needs an owner, since wild dinos have no inventory.

`dino()` takes one id, or picks more with `by="tag"` or `area=(x, y, r)` (narrow an area with `of_team=`). So does `order()`. It changes only what you name:

- the same properties as above, except the sex, which is fixed at the spawn. `owner` moves a tamed dino to another team and tames a wild one;
- `heal`, `wild` (untames it), `to=Transform.at(...)`, `add_traits`, `remove_traits`. With `exact_traits=True` *(0.31)* the dino loses all its traits first, so it keeps only those in `add_traits`, or none. Before 0.25, don't move a wild dino that is far from every player: the game then removes it;
- `damage` takes exactly that much health; with `scaled=True` it counts as a hit that armour reduces. `by_player` makes it that player's hit;
- `kill` and `destroy`.

`order()` leaves out wild dinos. A dino only keeps following a player of its own tribe; for others the game drops the order within seconds. A wild dino to attack has to be within 150 m of the first dino you order. After `attack` without a `stance`, a dino stays on the game's "attack my target", and its `stance` is `None`.

`DinoSpec` is also used for save files. The mutation counters (`mutations_male`, `mutations_female`) need mod 0.25. A live dino spawns without `boss`, `passive` and `ground=Ground.SNAP`, and only its yaw counts. `spec.live_unsupported()` names what is left out. `spawn_dino` warns about it (Python's `warnings`), and `spawn_dino(spec, strict=True)` refuses such a spec.

### Items

| Method | Does |
|---|---|
| `give(player_id, items)` | Adds items to an online player's inventory |
| `fill(id, items, kind="dino")` | Adds items to a tamed dino, or to a container with `kind="structure"` |
| `take(item, amount, player=)`, or `dino=` or `structure=` *(0.29)* | **Takes away** exactly that many and returns the number. `item` is a blueprint, or an item's `id` from `inventory`. A blueprint only counts plain items: no blueprints, nothing worn, no gear with stats. With fewer there, nothing is taken and you get a `BridgeError` `short`; with `part=True` it takes what is there |
| `inventory(id, kind=)` or `inventory(player=)` | Lists the items. A player also has engrams and skins of their account in there, often hundreds of lines, so don't ask it in a loop. `goods=True` leaves those and worn items out, but only works from mod 0.32; older ones list everything |
| `gear(player_id)` *(0.32)* | Lists what the player carries or wears that is damaged and can be repaired, with `dur`, `max` and `worn` (worn or on the hotbar) |
| `repair(player_id, everything=False, items=None)` *(0.32)* | Makes those pieces whole again without materials, broken ones too: what is worn or on the hotbar, `everything`, or only `items` (ids from `gear`) |
| `chibis(player_id)` *(0.32)* | The chibis they carry or wear, with `level`, `xp`, `worn` and `mine` |
| `chibi_state(player_id)` *(0.32)* | `chibis` and `my_chibi` in one question: `{"player","mine","chibis"}` |
| `move_chibi_xp(player_id, source, target)` *(0.32)* | All XP of one chibi to another. A chibi holds 2,025,000 at most; what is over stays with the first |
| `set_chibi_xp(player_id, item_id, xp)` *(0.32)* | Gives a chibi exactly that much XP, and the level that goes with it |
| `mark_chibi(player_id, item_id)` *(0.32)* | Makes this chibi the player's own, in place of the one before |
| `my_chibi(player_id)` *(0.32)* | The player's own chibi as it was last seen: `class`, `level`, `xp`, `at`; `None` without one |
| `bring_chibi(player_id)` *(0.32)* | Brings the player's own chibi back as it was last seen, wherever it is. The old one disappears as soon as it is in the inventory of somebody online |
| `gene_scanner(player, species, traits)` *(0.20)* | Gives a gene scanner holding 1 to 10 traits of one species. Using it needs the Bob's Tall Tales DLC |

**`clear=True` on `give` or `fill` deletes everything in the inventory first**, equipped items included.

The result says how many were `added`, which `failed`, and which were `unequipped`: items that should have been equipped but didn't fit, and stay in the inventory. If the inventory is full, `short` says how many are missing of each item *(0.26)*.

Before 0.26 the mod overwrote a stack that was already there: 10 ingots given to someone with 150 left them with 10. With such a mod the client doesn't send items that could land on a stack. They are under `failed` and `held`.

`ItemSpec(blueprint, quantity=1, ...)`: `is_blueprint`, `equipped`, `stats` in in-game values (`{"ARMOR": 150, "DURABILITY": 300}`), and `cryopod=DinoSpec(...)` for a cryopod with a new dino in it. `quality` is a random roll, as in a supply crate. For an exact tier, use `exact_item(blueprint, quality_index)` from `arkparse.bridge.spec`, from 0 (Primitive) to 5 (Ascendant) *(0.15)*. `custom_name` and `durability_pct` have no effect live.

Use mod 0.22.1 or later for giving items: before that, players saw the wrong amounts until they logged in again. Before 0.28 only the first piece of one `ItemSpec` got its stats and tier, so give several pieces of gear one by one there.

#### What a player lost when they died

| Method | Does |
|---|---|
| `bags(player_id)` *(0.26)* | The player's own bodies and death bags that still have something in them, anywhere on the map: `id`, `kind` (`"body"` or `"cache"`), `items`, `pos`, `left` (seconds until it is gone, -1 if unknown), `fit` *(0.30)* (how many items the player can carry now, -1 if they are dead or offline) and `free` *(0.31)* (how many of the items are skins or chibis) |
| `bring_bag(player_id, bag_id)` *(0.26)* | **Moves** everything in it into the player's inventory, also what the body wears: `moved`, `left`. What doesn't fit stays where it was. The player has to be alive and online |

`bags` only looks. From 0.31 the skins of the account itself don't count, since every new body has them again.

#### The safe

The safe keeps items for your own program, for example for a shop or a trade. Players can't see or open it.

| Method | Does |
|---|---|
| `safe_put(player_id, item_id, amount=)` *(0.26)* | **Takes** an item out of the player's inventory into the safe, all of a stack or `amount` of it, and returns its `key`. `item_id` is the `id` from `inventory` |
| `safe_give(player_id, key)` *(0.26)* | Hands it out to a player, who can be somebody else. If it doesn't fit (`full`), it stays in the safe |
| `safe_list()` *(0.26)* | `rows`: what is in the safe, with `key`, `who` put it in, `n`, `at` (time) and `item`. `gone`: the last 1,000 that were handed out, as `{key: player id}` |

- An item keeps its stats, durability and tier. It goes into the safe and out of the inventory in the same moment, so it is never lost or doubled, also not in a crash.
- Not possible: worn items, implants, and anything that spoils.
- The safe is in the world save. **Its items are gone after a wipe**, and a server put back to an older save has the safe of that time. After either, compare your own records with `safe_list()`.
- Each item takes about 4 KB in the save, so don't store thousands.

### Structures and bases

| Method | Does |
|---|---|
| `spawn_structure(StructureSpec(...), parent=)` | Places one structure. With `parent` *(0.17)*, a structure id, it rests on that piece and collapses with it. From 0.29 a parent that is gone is refused with `not_found`, and nothing is placed |
| `spawn_structures([...])` | The same for a list, without parents |
| `structure(id, ...)` | Changes structures, picked like in `dino()`: `owner`, `max_health`, `health_pct`, `heal`, `damage`, `locked`, `text` (signs, *0.7*), `add_tag`, `on` *(0.22)*, and for turrets `range_` (0 low, 1 medium, 2 high) and `targets` *(0.29)* |
| `link(a, b)` *(0.17)* | Connects two structures, for example for power |
| `wall(blueprint, columns, rows=, step=)` *(0.22)* | Places many copies of one piece. Each column is `(x, y, z, yaw)`, with `rows` pieces going up, `step` apart |
| `check_build(base)` | What `build` would do, without placing anything. `build_plan(base)` gives only the order of the pieces |
| `build(base)` *(0.17)* | Builds a whole `BaseSpec`: structures, links and dinos. If a step fails, it removes what it had placed |
| `build_export(folder, at=, yaw=, owner=)` | Builds a base exported with `Base.store_binary`, see below |
| `undo_build(refs)` | **Removes** what `build` placed |

`targets` is a number from 0 to 5, a place in the game's own list: 0 everything, 1 survivors and tamed dinos (a new turret), 2 survivors, 3 wild dinos, 4 tamed dinos, 5 survivors and their mounts. Only 1 has been checked in the game; the others follow the order of the icons in the turret's menu.

Before 0.30, a pillar placed with `parent` stayed in the air when what it stood on was gone, together with the turrets on it.

`StructureSpec(blueprint, transform, ...)`: `owner`, `max_health`, `health_pct`, `locked`, `sign_text`, `items`, `tag`, and `key`, its name inside a base. Pitch and roll aren't possible, only yaw.

A `BaseSpec` has `structures`, `links`, `dinos`, an `owner` and a `keystone` (the first piece). A `LinkSpec(LinkKind.SUPPORT, source, target)` says that `source` rests on `target`. If `clear_foliage_radius` is set, trees and rocks around the keystone are cleared first.

`arkparse.bridge.basespec.from_generated` turns a base from `arkparse.basegen` into a `BaseSpec`, and `convert.dino_spec` turns a dino from a save into a `DinoSpec`.

To build a base exported with `Base.store_binary`, call `client.build_export(folder, at=(x, y, z), yaw=90, owner=...)`. It copies the structures, their positions and their power and wireless links, and works out which piece rests on which. Leaning pieces stay behind (`leaning` lists them), because the bridge can turn a structure but not tilt it. With `contents` you choose what else comes along: `"items"`, `"ammo"`, `"fuel"`, `"health"`, `"locks"`, `"signs"`, or `exports.ALL`. Item names, pin codes and the dinos in cryopods can't come along (`lost` counts them), and neither can paint. `dryrun=True` places nothing and gives a `report`. To change the base before building it, `exports.export_spec` gives the `BaseSpec`; pass it through `basespec.holders`, then to `build`. See [ex_14](../../../examples/bridge/ex_14_build_from_export.py).

Not possible live: pin codes, power state and custom names of items. Set those in a save. `check_build` and `spawn_structure(strict=True)` tell you when a structure asks for them; without `strict`, `spawn_structure`, `give` and `fill` leave them out with a warning. `on=True` switches on things that have what they need, such as fuel.

**The same specs, live or in a save.** `Placer(LiveBackend(client)).place([...])` places specs on the server, and `Placer(SaveBackend(save)).place([...])` writes them into a save file. `Placer.check([...])` lists what the chosen side can't do. A save takes the same dinos (mutations, imprint, gene traits, age, a filled inventory), items, locks and sign texts as the server. On top of that it takes pin codes, power switches, raw properties, and the durability and custom name of items. It can't roll an item's `quality`: give `stats` instead. Structures in a save also need `templates=`, see the notes in [place.py](place.py).

### Players

| Method | Does |
|---|---|
| `players()` | All online players: `id`, `name`, `tribe`, `team`, `pos`, `level`, `health`, `riding`, `dead`, `admin`, `account` *(0.23)*, their counters in `stats` and their current state in `live` (AFK, in a fight, enemies near, ...). After the call `client.world_clock` has the game's own `day` and `time`, and `boot`, a number that is new at every server start *(0.24)* |
| `players(fields=[...])` *(0.25)* | The same with less in it, for asking often: `[]` gives only the basics, about a tenth of the text. Add what you need of `"body"` (weight, items, ...), `"stats"` and `"live"`. Older mods give everything |
| `notify(text, player="all", secs=, color=)` | Shows a message on screen. `color` is `(r, g, b)` from 0 to 1 |
| `notify(text, area=(x, y, r), ...)` *(0.27)* | The same for every living player in that circle. With `area=(x, y, r, z)` only up to `h=1500` above or below z |
| `tp(player_id, to)` | Teleports a player to `(x, y, z)` or a `Transform`. Before 0.27 a falling player kept their speed and could die on landing |
| `buff(player_id, add=)` or `buff(player_id, remove=)` | Adds or removes a buff |
| `stat_points(player_id)` *(0.32)* | Their stat points: `points`, `max` and `per` (what one more point adds), 12 numbers in the order of `STAT_NAMES`. The four percentages (melee, speed, fortitude, crafting) count from 0 |
| `craft_points(player_id, on)` *(0.32)* | Moves all their points into crafting skill, or back to where they were. Health keeps its number, and what the lower maximum cuts off comes back with the points, so it heals nobody |
| `character(player_id)` *(0.37)* | Their `level`, `extra` (levels above 1), `spend` (levels not given to a stat yet), `xp`, `hexagons`, and per stat `points`, `now`, `max` and `per`, 12 numbers in the order of `STAT_NAMES` |
| `set_character(player_id, extra=, points=, xp=, engram_points=, hexagons=, now=)` *(0.37)* | Changes them, answers like `character`. `points` are all 12 at once, `now` goes by name: `{"HEALTH": 200}`. Every value is the one it shall be |
| `engrams(player_id)` *(0.36)* | The engrams they have unlocked, as class names of the items |
| `unlock_engrams(player_id, items, force=False, quiet=False)` *(0.36)* | Unlocks engrams by the class paths of their items: `{"player","done","had","refused"}`; "had" are those they had before. The game's rules count (level, points, the engrams before it) unless `force`. The points are taken either way, with `force` below zero too. `quiet`: no message on the player's screen. |
| `drop_engrams(player_id, items)` *(0.38)* | Takes engrams away, by the class paths of their items: `{"player","taken","without","refused","left"}`. `engrams` leaves them out at once, but the player can use them until they have a new body, after a death. Their points don't come back |
| `hide_engrams(names)` *(0.37)* | Hides these engrams for everybody, at once and until the server restarts, and shows all others: `{"hidden","unknown"}`. Names as `Campfire` or `EngramEntry_Campfire_C`. Who has one keeps it. **It replaces `OverrideNamedEngramEntries` of Game.ini** until the restart, so give what is hidden there as well; other mods' engrams aren't known |
| `hidden_engrams()` *(0.37)* | What is hidden this way |
| `engrams_now(item=)` *(0.37)* | `{"hidden","used"}`: the same, and whether Game.ini's list was replaced since the start. With the class path of an item also `item`: whether the game hides its engram now. Ask it once after a game update: the mod goes by the game's list of when it was built |
| `hurt(player_id, damage)` *(0.21)* | Takes exactly that much health. **Enough of it kills the player** |
| `cheat(as_player, command)` | Runs a console command as an online admin. Refused by default since 0.23; allow it with `config(deny=[])` |

### Live events

`events(timeout=)` gives the events received so far and waits up to `timeout` seconds for more. Each has `sub`, `name` and `data`. They come from:

- **Always there**, with `sub == "*"`: player events the mod writes to the log anyway. `log_events(lines)` finds the same ones in log lines you already have.
- **`track(["death", "session"])`** *(0.10)*: a subscription to player events; `untrack()` ends it. There is one for the whole server, and a new one replaces the old.
- **`watch(id, on=["death", "damage", "destroyed"])`** *(0.8)*: events of certain dinos or structures (`kind="structure"`), picked by id, tag or area, and with `team=` only those of one tribe. `unwatch(sub)` ends it.
- **`watch(..., kind="structure", on=["broken"])`** *(0.27)*: one event for each structure broken by damage, with who did it (`player`, `tribe`, `cause`), what with (`weapon`, `causer`, `dtype`) and whether a dino did it (`dino`, `mount`). C4 has `cause` "structure", with the `player` who placed it. Nothing comes for a structure that `destroy` took away, or that was picked up, demolished or fell with its floor. `structure(id, damage=...)` counts as damage by nobody. After a server restart, watch again by area and `team=`: subscriptions and tags are gone.
- **`watch(..., kind="structure", on=["damaged"])`** *(0.29)*: the hits of one attacker on one structure together in one event, `every` seconds (5 by default), with the same keys as `broken` and `first`, `hits`, `amount`, `health` and `max_health`.
- **`watch(team=, everywhere=True, kind="structure", on=["damaged", "broken"])`** *(0.29)*: everything a tribe has, or every structure on the map without `team`, also what is built later. The mod needs some time to find them all; a `watching` event says when it has.
- **`zone(...)`** *(0.29)*: who enters and leaves an area. See [Zones](#zones).

`track` and `watch` return the `sub` their events carry. An event that is always logged and also tracked arrives twice, once with each `sub`, so look at one of them. Both subscriptions end when the server restarts.

| Player event | When | Always logged |
|---|---|---|
| `death`, `kill` | A player dies; a player or a tribe's tame kills something | yes |
| `ko` | A player is knocked out | yes |
| `tame_death` *(0.29)* | A tamed dino dies, whatever killed it, with who or what did it as in `broken` | no |
| `tame_owner` *(0.31)* | A tamed dino has another owner: `id`, `class`, and the teams `from` and `to` | yes |
| `pvp_hit` *(0.13)* | A player hits another player | yes |
| `hit` | A player takes any damage | no |
| `combat_start`, `combat_end` | A fight with another tribe | yes |
| `enemy_near`, `enemy_base` | An enemy player or enemy structures come within range | yes |
| `suspect` | Movement or a state that looks like cheating: teleport, speed, fly, noclip, god | yes |
| `session` | Login and logout | yes |
| `respawn` *(0.14)* | A player gets a new body | no |
| `afk` | A player goes AFK or comes back | no |

The mod looks at players every 3 seconds, so some events come a little late.

New in the events of mod 0.31:

- **How somebody died or was knocked out:** `how` in `death` and `ko` is `fall`, `drown`, `starve`, `thirst`, `cold` or `heat`. It isn't there when a hit did it.
- **Who gets the kill:** whoever hit a player last keeps it for 30 seconds, also when the player then drowns or falls. `after` says how many seconds before the death that hit was. Older mods blamed the last attacker however long ago it was.
- **Earlier owners:** `victim` in the `kill` of a tame that changed hands has `owners`, like `"1234567890:1800000000;..."`: team and time since when, newest first, at most four. The mod knows them since the last server start.
- Killing an unclaimed tame counts in `kills`, no longer in `kills_tame`.

`track_config(log=[...])` changes which events are always logged, and `track_config(afk=300)` sets values such as the seconds until a player counts as AFK. The keys and defaults are in its docstring. A list you set with `log=` is saved and stays as it is, so add new events such as `tame_owner` to it yourself.

**Keep nothing about players** *(0.34)*: `track_config(records=0)` switches off everything the mod keeps about them: the counters, where they were and died, their names, and past events (`stored_events` then gives empty rows, so that numbers go on). It is saved. Live events go on; `track_config(log=[])` stops those. What was kept before stays until `track_config(forget=True)` takes it away, for all players and for good. `track_config(records=0, forget=True)` does both. A public server may need this: CurseForge asks mods that collect statistics about players for a way out.

The log also has `[AB] ev * boot` when the mod starts, `[AB] ev * audit` for every changing command *(0.18)*, and after a restart `[AB] ev * unfinished` for a long command it cut off *(0.28)*. The mod never goes on with such a command by itself.

### Zones

New in mod 0.29.

| Method | Does |
|---|---|
| `zone(name, (x, y, r))`, `zone(name, corners=[(x, y), ...])` | Makes a zone, a circle or 3 to 32 corners, at any height or within `height=(z, h)`. Returns its `sub` and who is `inside`. The same name replaces a zone; at most 20 |
| `zones()` | All zones: who is inside, their rules, and how many pieces (`built`) and wild dinos (`wild`) the rules took away |
| `zone_off(name)` | Ends a zone, or all of them without a name |

- **Players:** `enter` and `leave` events. The mod looks every `every` seconds, 0.5 by default.
- **`no_building=True`:** takes away what players place inside, with a `built` event for each piece. What was there before stays, and so does what the bridge places and what the tribes in `free=[...]` place. The materials aren't given back.
- **`no_wild=True`: removes every wild dino inside, also those already there when you make the zone.** Unconscious ones stay.
- **These two rules don't act at once.** They don't go by `every` but by `config(zone_rules_s=)`, 2 seconds for all zones together. So a forbidden piece can stand, and a wild dino can be inside, for about 2 seconds, at worst about 4. With very much in the zones it takes longer.

Zones are gone after a server restart: make them again.

### Records

| Method | Does |
|---|---|
| `stats(who=)` *(0.11)* | Counters per player (`"p<id>"`) and tribe (`"t<id>"`), offline players too: kills, deaths, damage, distance, play time, ... `TRACK_STATS` lists them all |
| `reset_stats(who=)` | **Sets counters back to zero**, of everyone if you leave out `who` |
| `history(player=, since=)`, `iter_history(...)` *(0.11)* | Where players were, one `HistRow` every 10 seconds. The mod keeps the last 20,000. From 0.29 `history` gives at most 1,000 rows a call; `iter_history` gives them all |
| `deathcaches(player)` *(0.14)* | Bodies, item caches and structures at a player's last death spots |
| `stored_events(since=)`, `iter_stored_events(since=)` *(0.24)* | Past events, oldest first, as `StoredEvent`s |
| `stored_who()` *(0.24)* | All players and tribes the mod knows, with account and last name |

**Stored events** *(0.24)* are for programs that don't run all the time. The mod keeps the last 50,000 kills, deaths, knock-outs, fights, logins and logouts in the world save. Remember the last `seq` you handled and pass it as `since` next time. A live event has the same number as `data["n"]`, so you can tell which ones you already saw, and `StoredEvent.live()` gives an event in the form the log had. Hits in one fight between two players are one row that grows. `StoredEvent.pos` is where it happened, `(x, y, z)` to the nearest metre, or `None` if unknown. For a death without an attacker, `StoredEvent.cls` says how, like `drown` *(0.31)*.

Because they are in the world save, a server put back to an older save also goes back to its older events and counters, and a new world starts empty.

### Clean up

> [!CAUTION]
> These remove things from the live world. Run `query` first.

| Method | Does |
|---|---|
| `destroy(id=)` or `destroy(tag=)` or `destroy(x=, y=, r=)` | Removes dinos, or structures with `kind="structure"`; `cls=`, `team=` and `z=` narrow it down. Returns the ids |
| `destroy_count(...)` *(0.22)* | The same, but returns only the number. For thousands of pieces |
| `clear(x, y, z, r)` *(0.6)* | Harvests trees, bushes and rocks. About 1000 per call, so repeat while `remaining` is above 0. `regrow=True` brings them back. Use small circles: a large one can take too long to answer |

## Errors

| Exception | Meaning |
|---|---|
| `BridgeError` | The mod refused or couldn't do it. `code` says why |
| `Unsupported` | This mod version doesn't have the command, or it can't be done live |
| `BridgeTimeout` | No reply in time. **The command may still have been carried out** |

The mod's codes, in `BridgeError.code`. They are also in `wire.ERROR_CODES`:

| `code` | Meaning |
|---|---|
| `not_found` | No such dino, structure, item or online player |
| `unknown_verb` | The mod doesn't know the command |
| `bad_args` | Something is missing or wrong in the command |
| `bad_class` | The blueprint path can't be loaded |
| `spawn_failed` | The game didn't create it |
| `not_tamed` | `spawn_dino` with an owner: the game didn't tame it, and nothing is left behind. `cryo`: the dino is wild. It stays where it is |
| `empty_pod` | `cryo`: the game gave no data for this dino. It stays where it is |
| `no_inventory` | The target can't hold items, or the item couldn't be added |
| `dead` | The player has no living body |
| `disabled`, `denied`, `limit` | Refused by the settings in `config`. `limit` is also a zone too many |
| `short` | `take`: there are fewer; the message is how many. Nothing was taken |
| `no_bag` | `bring_bag`: it is gone or empty |
| `no_item`, `bad_amount`, `spoils`, `kept` | `safe_put`: the player doesn't carry it or wears it; there are fewer; it spoils or is an implant; the game didn't let go of it. The player still has it |
| `no_key`, `full`, `refused` | `safe_give`: not in the safe; no room in the inventory; the inventory didn't take it. After the last two it is still in the safe |
| `exists` | `keep_dino`: the tag is another dino's |
| `expired` | `find`: too long between two pages. Search again |
| `taken` | `mark_chibi`, `move_chibi_xp`, `set_chibi_xp`, `safe_put`: the chibi is another player's own |
| `none_marked`, `with_you` | `bring_chibi`: the player has no chibi of their own; they have it with them |
| `too_many` | `craft_points`: a stat would get over 254 points |
| `no_data` | `engrams`: the game hasn't loaded the player's data yet |
| `no_set` | The beginning of this list of engrams isn't there any more, or another list came in between. Send all of it again |
| `no_table`, `incomplete` | `set_loot`: a line of the table got lost. Send it again |
| `unsupported` | It can't be done on a live server. Comes as `Unsupported` |

After a timeout, keep reading and ask for the late reply:

```python
try:
    client.give(player_id, items)
except BridgeTimeout as error:
    for event in client.events(timeout=10):   # reads on; replies are kept too
        ...
    reply = client.late(error.req_id)         # None if there is still no answer
```

A long `give` or `fill` goes out in several commands, and some of them may have worked. `client.known_items(error)` gives the result as far as it is known. If `late` has the reply after all, `client.late_items(reply.data, error)` gives the full result.

If you never get a reply: check that the mod is loaded, and that no other program reads the game log.

## Limits

- A command is one line of at most 466 characters (`wire.MAX_LINE`); hosts have been seen to drop longer ones. The client splits long `give`, `fill`, `batch` and `wall` calls and long dino spawns by itself. Anything else that is too long raises `wire.WireError`.
- From mod 0.28, `wall`, `destroy`, `fill`/`give`, `clear` and `batch` do their work a part per tick (see `queue_ms` in `config`), one at a time of each kind (`give` counts as `fill`). So a short `batch` waits until every batch sent before it is done, also those of other programs. Send what can't wait as a single command, such as `tp`: that runs at once.
- While the mod says that it is still at work on a command, the client waits on, for 5 minutes at most. Then you get a `BridgeTimeout`. Set another limit with `BridgeClient(..., patience=600)`, or for some calls: `with client.waiting(900): client.destroy_count(tag="old")`.
- `config(enabled=False)` also ends what is waiting or half done, and none of it starts again later. Those commands fail with `disabled`, and the message says how far they came. A `give` or `fill` that had begun answers as usual, with the rest under `failed` and `short`.
- Commands that act on a player need them online. The records (`stats`, `history`, `deathcaches`, `stored_events`) also cover players who are offline.

## Testing without a server

`FakeMod` stands in for the server and the mod, and keeps a small world in memory:

```python
from arkparse.bridge import BridgeClient
from arkparse.bridge.testing import FakeMod

server = FakeMod(players=[111, 222])
client = BridgeClient(server)

server.kill_player(222, by=111)     # make something happen
print([event.name for event in client.events()])
```

**It plays mod 0.25 unless you ask for another version:** `FakeMod(version="0.31")`.

Other things it can simulate: `join`, `logout`, `hit_player`, `knock_out`, `respawn`, `kill_dino`, `hit_structure`, `break_structure`, `player_builds`, and `tick(secs)` to let time pass. Like a new server it refuses `cheat`, until you send `client.config(deny=[])`. It is simpler than the game: its ids look different, and it accepts places and items the real server may refuse.

## The protocol

You only need this to talk to the mod without arkparse. [asyncapi.md](asyncapi.md) describes every command, answer and event, also as a file for tools: [asyncapi.yaml](asyncapi.yaml). [wire.py](wire.py) has the code for the lines themselves.

```
ScriptCommand AB <id> <verb> key=value key=value ...      over RCON

[AB] <id> ok {json}                                       in the game log
[AB] <id> err <code> <message>
[AB] <id> part <i>/<n> <text>                             a long reply in pieces
[AB] ev <sub> <event> {json}                              an event
```

- `<id>` is any text without spaces. The reply carries the same one, so use a new id for each command. If a command changes something, the very same line sent again within 120 seconds is not run again and gets the first answer *(0.24)*.
- In values, write a space as `%20`, `=` as `%3D`, `"` as `%22`, `'` as `%27`, `|` as `%7C` and `%` as `%25`. From 0.25 a line break is `%0A`, and accents, Greek and Cyrillic are their UTF-8 bytes, like `%C3%A9` for `é`.
- Joined in order, the `part` texts form `ok {json}`. From 0.29 they are spread over several ticks, so start your timeout again with each part.
- From 0.29, counters that are 0 are left out of `players` and `get`. `BridgeClient` puts them back; without it, read a missing counter as 0.
- From 0.28 a long command that is sent again while it runs gets `[AB] ev * working {"id", "verb", "done", "of", "all"}`. It is still coming as long as `all` goes up.
- Player chat is in the same log. Trust a line only if `[AB]` is the first thing after the timestamp.

A sister mod, ArkparseShop, uses the same protocol with the tag `SH`; its client is `arkparse.shop`.
