# ArkparseBridge

Version 0.37.0

**Contents:** [How it works](#how-it-works) · [What to watch out for](#what-to-watch-out-for) · [Units](#units) · [Stats](#stats) · [Counters](#counters) · [Sending a command](#sending-a-command) · [Reading the answer](#reading-the-answer) · [Commands](#commands) · [Events](#events) · [Shared parts](#shapes) · [Errors](#errors)

ArkparseBridge lets your own program look at and change a running ARK: Survival Ascended server. The mod runs on the server only; players don't need it.

It is project `1872293` on CurseForge.

With Python you don't need this page: the package `arkparse` has a client. This page is for programs in any other language.

## How it works

1. Send a command as one line over RCON.
2. RCON gives no answer to it. The mod writes the answer to the server's game log.
3. Read the log with the RCON command `GetGameLog` and look for lines that begin with `[AB]` and your id.

```
you send    ScriptCommand AB k3f9.2 notify player=all text=Hello
the log     2026.12.29_10.02.11: [AB] k3f9.2 ok {"sent":4}
```

`GetGameLog` gives each line only once. Two programs that both read it take lines away from each other.

## What to watch out for

- **No answer doesn't mean it failed.** Look with `query` or `inv` before you send a command again under a new id.
- **Sending the same line again is safe** within 120 seconds, id and all (0.24): the mod gives its first answer again and does nothing. Commands that only read run again.
- **Trust a line only when `[AB]` is the first thing after the time.** What players write in chat is in the same log.
- **Arguments the mod doesn't know are ignored** without a word, also those of a newer version. Ask `hello` what the mod can do.
- **Each line in the log costs the server some milliseconds.** Ask for little, and not too often.

## Units

Places and lengths are in centimeters, as in the game's `cheat SetPlayerPos`. A foundation is 300 wide. Times are unix time or seconds unless it says otherwise. A tribe's number is `team` everywhere.

Classes go in as a path with the class name at the end, like `/Game/PrimalEarth/Dinos/Raptor/Raptor_Character_BP.Raptor_Character_BP_C`, and come out as the bare name, `Raptor_Character_BP_C`.

## Stats

The names, in the order of every list of 12: `HEALTH`, `STAMINA`, `TORPIDITY`, `OXYGEN`, `FOOD`, `WATER`, `TEMPERATURE`, `WEIGHT`, `MELEE_DAMAGE`, `MOVEMENT_SPEED`, `FORTITUDE`, `CRAFTING_SPEED`.

## Counters

The mod counts these for each player. Those that are 0 are left out (0.29). For the tames of a tribe it counts the first five. Distances are in centimeters, times in seconds.

`kills`, `kills_player`, `kills_tame`, `kills_wild`, `kills_friendly`, `deaths`, `deaths_player`, `deaths_tame`, `deaths_wild`, `deaths_structure`, `deaths_env`, `deaths_self`, `deaths_friendly`, `kill_streak`, `best_kill_streak`, `death_streak`, `worst_death_streak`, `knockouts`, `kos_dealt`, `dmg_dealt_player`, `dmg_dealt_tame`, `dmg_dealt_wild`, `dmg_dealt_structure`, `dmg_dealt_friendly`, `dmg_dealt_other`, `dmg_taken_player`, `dmg_taken_tame`, `dmg_taken_wild`, `dmg_taken_structure`, `dmg_taken_env`, `dmg_taken_self`, `dmg_taken_friendly`, `dist_foot`, `dist_mounted`, `play_total`, `play_active`, `play_afk`, `sessions`, `respawns`, `life_longest`, `fights`, `suspect_teleport`, `suspect_speed`, `suspect_fly`, `suspect_noclip`, `suspect_god`, `hits_dealt_player`, `hits_taken_player`

## Sending a command

`ScriptCommand AB <id> <command> key=value key=value ...`

- `<id>` is any text without a space. The answer carries it. Use a new one for each command.
- The line may have 466 characters, counted from `AB`. Some hosts drop the connection on longer ones.
- `key` alone, without `=`, counts as `key=1`. An argument that is 0 or 1 is on only when it is exactly `1`.
- In a value, write these as `%` and two digits: space `%20`, `=` `%3D`, `"` `%22`, `'` `%27`, `|` `%7C`, `%` `%25`. From 0.25 also a line break, `%0A`, and accents, Greek and Cyrillic as UTF-8: `%C3%A9` is `é`.

The tables below show the values before they are encoded.

## Reading the answer

Every line of the mod begins with `[AB]`:

```
[AB] <id> ok {json}
[AB] <id> err <code> <message>
[AB] <id> part <i>/<n> <text>
[AB] ev <sub> <event> {json}
```

The last one is an event. `<sub>` is the id of the `track`, `watch` or `zone` command that asked for it, or `*` for those that always come. An event that you asked for and that is always logged comes twice, once with each.

Read JSON loosely: a newer mod can add names.

### An error

`[AB] <id> err <code> <message>`. The message is for people; go by the code. All codes are under [Errors](#errors).

| Name | Type | Meaning |
| --- | --- | --- |
| `code` | text |  |
| `message` | text |  |

```
[AB] k3f9.12 err bad_args need player
```

### A part of a long answer

An answer of over 800 characters comes in parts: `[AB] <id> part <i>/<n> <text>`. Put the texts together in the order of `i`: they make `ok {...}`. Don't trim them, a part can begin or end with a space. Other lines can come in between, and the parts can take several ticks (0.29): start your timeout again with each.

| Name | Type | Meaning |
| --- | --- | --- |
| `i` | whole number<br>1 or more | Which part |
| `n` | whole number<br>1 or more | Of how many |
| `text` | text |  |

```
[AB] k3f9.12 part 1/3 ok {"actors":[{"id":"s18
```

## Commands

### The bridge itself

| Command | What it does |
| --- | --- |
| [`hello`](#hello) | Says which mod is there and what it can do |
| [`config`](#config) | Reads or changes the settings |
| [`batch`](#batch) | Runs several commands from one line |
| [`perf`](#perf) | Tells how much time the mod takes on the server |

### `hello`

Says which mod is there and what it can do

Ask this first. Go by the names of what it can do rather than by the version number. A name that isn't there means: this mod can't. The list `verbs` in the example is cut short.

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `proto` | whole number<br>default `1` | Version of the protocol you speak. The mod doesn't look at it |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `proto` | whole number | Version of the protocol: 1 |
| `mod` | text | Version of the mod |
| `map` | text | Name of the map |
| `deny` | text | Commands this server refuses, with commas between them<br>*(since 0.18)* |
| `enabled` | true or false | False: only `hello` and `config` work<br>*(since 0.18)* |
| `verbs` | list of text | The commands this mod knows |
| `reply` | text | Where answers go: `log`, the game log |
| `once` | `true` | A line sent again isn't carried out twice<br>*(since 0.24)* |
| `fields` | `true` | `players` takes `fields=`<br>*(since 0.25)* |
| `stacks` | `true` | Given items join the stacks that are there<br>*(since 0.26)* |
| `broken` | `true` | `watch` knows `broken`<br>*(since 0.27)* |
| `notify_area` | `true` | `notify` takes a place<br>*(since 0.27)* |
| `queue` | `true` | Long commands are spread over many ticks<br>*(since 0.28)* |
| `pages` | `true` | `query` takes `page=`<br>*(since 0.29)* |
| `raids` | `true` | `watch` knows `damaged`, and works without a place<br>*(since 0.29)* |
| `tame_death` | `true` | `track` knows `tame_death`<br>*(since 0.29)* |
| `zones` | `true` | *(since 0.29)* |
| `zone_rules` | list of text | *(since 0.29)* |
| `made` | `true` | *(since 0.30)* |
| `breeding` | `true` | *(since 0.33)* |
| `short_rows` *(not always)* | `true` | `query` takes `ids=1`<br>*(since 0.35)* |
| `pods` | `true` | *(since 0.33)* |
| `eggs` *(not always)* | `true` | `query` knows `kind=egg`<br>*(since 0.37)* |
| `hide_engrams` *(not always)* | `true` | `engram` takes `hide`, `show` and `hidden`<br>*(since 0.37)* |
| `imprinter_id` *(not always)* | `true` | `dino` and `spawn` take `imprinter_id`, `get` of a dino tells it, also with `fields=breeding`<br>*(since 0.37)* |
| `loot` | `true` | *(since 0.33)* |
| `loot_shared` *(not always)* | `true` | `loot` takes the shared sets of the hexagon crates<br>*(since 0.38)* |
| `drop_engrams` *(not always)* | `true` | `engram` takes `drop`<br>*(since 0.38)* |
| `limits` | object |  |
| `limits.line` | whole number | Longest line it takes, from `AB` on |
| `limits.chunk` | whole number | Length of the parts of a long answer |
| `unsupported_edit` | list of text | What can't be changed on something that is there |

#### Example

```
ScriptCommand AB k3f9.1 hello proto=1
[AB] k3f9.1 ok {"proto":1,"mod":"0.35.0","map":"TheIsland_WP","deny":"cheat","enabled":true,"verbs":["hello","spawn","dino"],"reply":"log","once":true,"fields":true,"stacks":true,"broken":true,"notify_area":true,"queue":true,"pages":true,"short_rows":true,"raids":true,"tame_death":true,"zones":true,"zone_rules":["nobuild","nowild"],"made":true,"breeding":true,"pods":true,"loot":true,"limits":{"line":466,"chunk":700},"unsupported_edit":["sex","pin"]}
```

<a id="config"></a>

### `config` *(since 0.18)*

Reads or changes the settings

Send only what you want to change. The answer always has all settings. They are kept in the world save. A new server refuses `cheat` until you allow it (0.23).

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `enabled` | `0` \| `1` | 0 switches every command but `hello` and `config` off |
| `deny` | text | Commands to refuse, with commas between them. `none` allows all |
| `max_destroy_r` | number<br>0 or more, default `50000` | Largest `r` for `destroy`, `clear`, `dino`, `structure`, `near` and `order` |
| `max_spawns_min` | number<br>0 or more, default `600` | Most spawns in a minute |
| `cryo_cooldown_s` | number<br>-1 or more, default `-1` | Seconds a player waits between two cryopods. 0: not at all; -1: as the game has it<br>*(since 0.19)* |
| `cryo_sickness_s` | number<br>-1 or more, default `-1` | Seconds of cryo sickness. 0: none; -1: as the game has it<br>*(since 0.19)* |
| `one_log` | `0` \| `1`<br>default `0` | 1 writes to the game log only, not to `ShooterGame.log` too<br>*(since 0.26)* |
| `queue_ms` | number<br>0 or more, default `5` | Milliseconds a tick for long commands. 0 does each in one go<br>*(since 0.28)* |
| `zone_rules_s` | number<br>0 or more, default `2` | Seconds between two looks for the rules of zones. The mod works with 0.5 to 60<br>*(since 0.29)* |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `enabled` | true or false |  |
| `deny` | text |  |
| `max_destroy_r` | number |  |
| `max_spawns_min` | number |  |
| `cryo_cooldown_s` | number |  |
| `cryo_sickness_s` | number |  |
| `one_log` | number |  |
| `queue_ms` | number |  |
| `zone_rules_s` | number |  |

#### Example

```
ScriptCommand AB k3f9.2 config deny=cheat,destroy max_spawns_min=60
[AB] k3f9.2 ok {"enabled":true,"deny":"cheat,destroy","max_destroy_r":50000,"max_spawns_min":60,"cryo_cooldown_s":-1,"cryo_sickness_s":-1,"one_log":0,"queue_ms":5,"zone_rules_s":2}
```

<a id="batch"></a>

### `batch` *(since 0.15)*

Runs several commands from one line

Each command answers by itself, with the id of the line, a dot and its number: `k3f9.3.1`, `k3f9.3.2`. Then comes the answer of the batch.

Values inside the commands are encoded first, then the whole of `cmds`. A space in a text is `%2520` in the end.

The line keeps its limit of 466 characters. A batch with `watch` or `config` in it runs in one go; others are spread over ticks (0.28).

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `cmds` *(required)* | text | The commands with `\|` between them, each as `verb key=value ...`. Encode the whole text once more: `\|` becomes `%7C` |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `n` | whole number | How many commands there were |

#### Example

```
ScriptCommand AB k3f9.3 batch cmds=tp%20player%3D1001%20to%3D0:0:500%7Cnotify%20player%3D1001%20text%3DWelcome
[AB] k3f9.3 ok {"n":2}
```

<a id="perf"></a>

### `perf` *(since 0.25)*

Tells how much time the mod takes on the server

Names begin with `cmd`, `timer`, `event`, `tick` (a long command's work in one tick), `job` (until its answer), `part` (of a batch) or `log`. One server tick has about 33 ms.

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `reset` | `0` \| `1` | 1 starts the count again after this answer |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `since` | number | Seconds measured |
| `queue` | whole number | Long commands at work or waiting<br>*(since 0.28)* |
| `unfinished` | list of object | Long commands that the last restart cut off<br>*(since 0.28)* |
| `unfinished[].id` | text |  |
| `unfinished[].verb` | text |  |
| `unfinished[].done` | whole number |  |
| `unfinished[].of` | whole number |  |
| `rows` | list of anything | One list per kind of work: name, how often, milliseconds on average, milliseconds of the longest, and when that was in unix time (0.33) |

#### Example

```
ScriptCommand AB k3f9.4 perf
[AB] k3f9.4 ok {"since":3600,"queue":0,"unfinished":[],"rows":[["cmd query structure near",41,1.2,6.5,1798526889],["timer TrackScan",1200,0.9,3.1,1798526102]]}
```

### Find

| Command | What it does |
| --- | --- |
| [`query`](#query) | Finds dinos, structures or eggs |
| [`get`](#get) | Tells everything about one thing |
| [`near`](#near) | Lists players and tames around a place, and can kill the dinos there |
| [`state`](#state) | Tells whether a base can defend itself |

### `query`

Finds dinos, structures or eggs

All filters must fit. Without a place, or without `z`, the mod walks over everything on the map in one go. Ask few and narrow questions.

With `page` the list is made once, so nothing comes twice; what is gone meanwhile is left out. A search ends 60 seconds after its last page, and the mod keeps four at a time: `expired` then. Pages don't work in a batch that runs in one go: `unsupported`.

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `id` | text | One by its id |
| `tag` | text | All that were given this tag. Tags are gone after a server restart |
| `class` | text | Only this class: its exact name, like `Raptor_Character_BP_C` |
| `x` | number | Middle of a circle |
| `y` | number |  |
| `r` | number<br>0 or more | Radius of the circle. Height doesn't count |
| `z` | number | With `x`, `y` and `r`: only within 10,000 above or below. **Give it when you can:** the search is much faster then<br>*(since 0.26)* |
| `team` | whole number | Only this tribe's |
| `kind` | `dino` \| `structure` \| `egg`<br>default `dino` | `egg` (since 0.37): fertilized eggs on the ground. Only `class` (of the item), `team`, `x` `y` `r`, `wild` and `limit` count then |
| `wild` | `0` \| `1`<br>default `0` | 1 with `kind=egg`: without those a player or a tame dropped. `team` doesn't tell them apart<br>*(since 0.37)* |
| `limit` | whole number<br>1 or more, default `1000` | Most to list; 100 for eggs |
| `page` | whole number<br>1 to 100, default `40` | Read the list in pages of this size<br>*(since 0.29)* |
| `cursor` | text | Goes on with a search: `next` of the page before<br>*(since 0.29)* |
| `ids` | `0` \| `1`<br>default `0` | 1 gives short rows: only what is needed to pick from a list. Send it with every page<br>*(since 0.35)* |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `actors` | list of [Dino](#shape-dino) or [Structure](#shape-structure) or [Short row](#shape-shortrow) or object | Empty when nothing fits |
| `n` *(not always)* | whole number | Only with `kind=egg`: how many there are, also those over the limit<br>*(since 0.37)* |

#### Answer with page or cursor *(since 0.29)*

| Name | Type | Meaning |
| --- | --- | --- |
| `actors` | list of [Dino](#shape-dino) or [Structure](#shape-structure) or [Short row](#shape-shortrow) |  |
| `n` | whole number | How many the search found |
| `next` | text or null | Send it as `cursor` for the next page. null: this was the last |

**Errors:** [`expired`](#errors), [`unsupported`](#errors)

#### Examples

```
ScriptCommand AB k3f9.5 query kind=structure class=StorageBox_Small_C x=12000 y=-4500 z=300 r=2000
[AB] k3f9.5 ok {"actors":[{"id":"s1823345","kind":"structure","class":"StorageBox_Small_C","pos":[12000,-4500,320],"yaw":90,"team":1300000001,"health":1000,"max_health":1000,"tname":"Pack","pid":1001,"pname":"Ann"}]}
```

```
ScriptCommand AB k3f9.6 query kind=structure class=StorageBox_Small_C page=1
[AB] k3f9.6 ok {"actors":[{"id":"s1823345","kind":"structure","class":"StorageBox_Small_C","pos":[12000,-4500,320],"yaw":90,"team":1300000001,"health":1000,"max_health":1000,"tname":"Pack","pid":1001,"pname":"Ann"}],"n":212,"next":"7.1"}
```

```
ScriptCommand AB k3f9.77 query kind=egg
```

<a id="get"></a>

### `get` *(since 0.12)*

Tells everything about one thing

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `id` *(required)* | text | Dino, structure (`s123`) or item id, or the number of a player or tribe |
| `kind` | `dino` \| `structure` \| `player` \| `item` \| `tribe`<br>default `dino` |  |
| `in` | `player` \| `dino` \| `structure` | Of an item: where to look. Without it the mod looks through every inventory |
| `fields` | `breeding` | Of a dino: adds `breeding` and `taming`<br>*(since 0.33)* |
| `pod` | `0` \| `1` | 1, of an item: adds `pod`, the dino in a cryopod<br>*(since 0.33)* |

#### Answer for a dino

Everything of [Dino](#shape-dino), and:

| Name | Type | Meaning |
| --- | --- | --- |
| `stats` *(not always)* | object: name to list of 2 numbers | Per stat: now and most |
| `mutations` *(not always)* | object | The mutation counters |
| `mutations.female` | whole number |  |
| `mutations.male` | whole number |  |
| `baby_age` *(not always)* | number | 0 newborn, 1 grown up |
| `tamer` *(not always)* | text |  |
| `imprinter_name` *(not always)* | text |  |
| `imprinter_id` *(not always)* | text | Account of who imprinted it<br>*(since 0.37)* |
| `owning_player_id` *(not always)* | whole number |  |
| `owning_player_name` *(not always)* | text |  |
| `aggression` *(not always)* | whole number |  |
| `tamed_on_server` *(not always)* | text |  |
| `uploaded_from` *(not always)* | text |  |
| `ancestors` *(not always)* | anything | The mother's line |
| `ancestors_male` *(not always)* | anything | The father's line |
| `items` *(not always)* | list of [Item](#shape-item) |  |
| `breeding` *(not always)* | object | Only with `fields=breeding`<br>*(since 0.33)* |
| `breeding.game_time` | number | The game's clock in seconds. The times below go by it |
| `breeding.dead` | true or false |  |
| `breeding.baby` | true or false |  |
| `breeding.baby_age` | number |  |
| `breeding.mating_enabled` | true or false |  |
| `breeding.next_mating_time` | number | 0 when it never had to wait |
| `breeding.next_cuddle_time` | number |  |
| `breeding.cuddle_type` | whole number | 0 pet, 1 food, 2 walk |
| `breeding.cuddle_food` | text |  |
| `breeding.pregnancy` | object or null | null when there is none |
| `breeding.pregnancy.progress` | number | 0 to 1 |
| `breeding.pregnancy.updated_at` | number |  |
| `breeding.pregnancy.time_left` | anything | As the game tells it. Its unit isn't known |
| `breeding.pregnancy.base` | list of number | The young one's points, in the order of [Stats](#stats) |
| `breeding.pregnancy.mutated` | list of number |  |
| `breeding.pregnancy.colors` | list of whole number |  |
| `breeding.pregnancy.traits` | list of text |  |
| `breeding.pregnancy.mutations_maternal` | whole number |  |
| `breeding.pregnancy.mutations_paternal` | whole number |  |
| `breeding.pregnancy.gender_override` | anything |  |
| `taming` *(not always)* | object or null | Only with `fields=breeding`. null for a tame<br>*(since 0.33)* |
| `taming.affinity` | number |  |
| `taming.required` | number |  |

#### Answer for a structure

Everything of [Structure](#shape-structure), and:

| Name | Type | Meaning |
| --- | --- | --- |
| `linked` | whole number | Structures linked to it |
| `container` | true or false | Can hold items |
| `locked` *(not always)* | true or false |  |
| `items` *(not always)* | list of [Item](#shape-item) |  |

#### Answer for a player

All of `players`, and the inventory.

Everything of [Player](#shape-player), and:

| Name | Type | Meaning |
| --- | --- | --- |
| `inventory` | list of [Item](#shape-item) |  |

#### Answer for an item

Everything of [Item](#shape-item), and:

| Name | Type | Meaning |
| --- | --- | --- |
| `owner` | text | `p` and the number of a player, a dino id or a structure id |
| `pod` *(not always)* | object or null | Only with `pod=1`. null when the game has no dino stored in it<br>*(since 0.33)* |
| `pod.sizes` | list of whole number | Lengths of the byte lists the dino is stored in |
| `pod.n` | whole number | Bytes in all |
| `pod.b64` | text | The bytes in base64, the first 8,000 at most |

#### Answer for a tribe

| Name | Type | Meaning |
| --- | --- | --- |
| `id` | whole number |  |
| `kind` | `tribe` |  |
| `members` | object: name to text | Number and name of each member, online or not |
| `tame_stats` | object: name to number | [Counters](#counters) of the tribe's tames |

**Errors:** [`bad_args`](#errors), [`not_found`](#errors)

#### Examples

```
ScriptCommand AB k3f9.7 get kind=structure id=s1823345
[AB] k3f9.7 ok {"id":"s1823345","kind":"structure","class":"StorageBox_Small_C","pos":[12000,-4500,320],"yaw":90,"team":1300000001,"health":1000,"max_health":1000,"tname":"Pack","pid":1001,"pname":"Ann","linked":0,"container":true,"locked":false,"items":[]}
```

```
ScriptCommand AB k3f9.8 get kind=tribe id=1300000001
[AB] k3f9.8 ok {"id":1300000001,"kind":"tribe","members":{"1001":"Ann"},"tame_stats":{"kills":4}}
```

<a id="near"></a>

### `near` *(since 0.22)*

Lists players and tames around a place, and can kill the dinos there

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `x` *(required)* | number |  |
| `y` *(required)* | number |  |
| `z` *(required)* | number |  |
| `r` *(required)* | number<br>0 or more | Radius. Height doesn't count |
| `h` | number<br>0 or more, default `1500` | How far up and down |
| `kill` | number<br>0 or more | Kills every dino within this radius, wild or tame |
| `bodies` | number<br>0 or more | Takes dead dinos within this radius away. What they carried stays in a bag for half an hour<br>*(since 0.30)* |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `players` | list of object |  |
| `players[].key` | text | `p` and the player's number |
| `players[].name` | text |  |
| `players[].team` | whole number |  |
| `players[].pos` | list of 3 numbers |  |
| `players[].god` | true or false |  |
| `players[].fly` | true or false |  |
| `dinos` | list of object | Tamed dinos. Wild ones only when `kill` hit them |
| `dinos[].id` | text |  |
| `dinos[].class` | text |  |
| `dinos[].name` | text |  |
| `dinos[].tname` | text |  |
| `dinos[].team` | whole number |  |
| `dinos[].tamed` | true or false |  |
| `dinos[].pos` | list of 3 numbers |  |
| `dinos[].killed` | true or false |  |
| `bodies` | whole number | How many bodies went away<br>*(since 0.30)* |

**Errors:** [`bad_args`](#errors), [`limit`](#errors)

#### Example

```
ScriptCommand AB k3f9.9 near x=12000 y=-4500 z=320 r=3000
[AB] k3f9.9 ok {"players":[{"key":"p1001","name":"Ann","team":1300000001,"pos":[12100,-4400,330],"god":false,"fly":false}],"dinos":[],"bodies":0}
```

<a id="state"></a>

### `state` *(since 0.29)*

Tells whether a base can defend itself

Lists only what needs power or fuel, can be switched, or shoots. Each row has only the keys that make sense for it.

#### Arguments

Needs `id` or `tag` or `r`.

| Argument | Type | Meaning |
| --- | --- | --- |
| `id` | text | One by its id |
| `tag` | text | All that were given this tag. Tags are gone after a server restart |
| `class` | text | Only this class: its exact name, like `Raptor_Character_BP_C` |
| `x` | number | Middle of a circle |
| `y` | number |  |
| `r` | number<br>0 or more | Radius of the circle. Height doesn't count |
| `z` | number | With `x`, `y` and `r`: only within 10,000 above or below. **Give it when you can:** the search is much faster then<br>*(since 0.26)* |
| `team` | whole number | Only this tribe's |
| `from` | whole number<br>0 or more, default `0` | Where the page begins |
| `limit` | whole number<br>1 to 100, default `40` |  |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `n` | whole number | How many there are |
| `next` | whole number or null | `from` of the next page. null: this was the last |
| `rows` | list of object |  |
| `rows[].id` | text |  |
| `rows[].class` | text |  |
| `rows[].pos` | list of 3 numbers |  |
| `rows[].team` | whole number |  |
| `rows[].powered` *(not always)* | true or false |  |
| `rows[].on` *(not always)* | true or false |  |
| `rows[].fuel` *(not always)* | true or false | It has some |
| `rows[].ammo` *(not always)* | number |  |
| `rows[].range` *(not always)* | `0` \| `1` \| `2` | Turrets: low, medium, high |
| `rows[].targets` *(not always)* | whole number | Turrets: place in the game's own list, 0 to 5 |
| `rows[].ready` *(not always)* | true or false | The turret would shoot |

**Errors:** [`bad_args`](#errors), [`not_found`](#errors)

#### Example

```
ScriptCommand AB k3f9.10 state x=12000 y=-4500 z=320 r=5000
[AB] k3f9.10 ok {"n":1,"next":null,"rows":[{"id":"s1823399","class":"StructureTurretBaseBP_C","pos":[12300,-4100,640],"team":1300000001,"powered":true,"ammo":400,"range":2,"targets":1,"ready":true}]}
```

### Dinos

| Command | What it does |
| --- | --- |
| [`spawn`](#spawn) | Makes a dino or a structure |
| [`dino`](#dino) | Changes dinos |
| [`order`](#order) | Gives orders to tamed dinos |
| [`made`](#made) | Tells whether a dino with this tag was ever made |
| [`cryo`](#cryo) | Puts a dino into a cryopod |

### `spawn`

Makes a dino or a structure

The dino or structure stands exactly at the place you give: you need to know the height of the ground. A dino with a `team` is tame, one without is wild.

A line has 466 characters. When a dino needs more, spawn it with `bp`, place, points and owner, and send the rest with `dino`.

The game makes Tek dinos 20 % higher than the level you ask for.

#### Arguments

##### A dino

| Argument | Type | Meaning |
| --- | --- | --- |
| `kind` *(required)* | `dino` | Makes a dino |
| `bp` *(required)* | text | Path of the class |
| `x` *(required)* | number |  |
| `y` *(required)* | number |  |
| `z` *(required)* | number |  |
| `yaw` | number<br>default `0` | The way it faces, in degrees |
| `lvl` | whole number<br>1 or more | Level. The game spreads the points. Not together with `pts` |
| `sex` | `m` \| `f` | Can't be changed later |
| `tag` | text | A name of your own to find it by, until the server restarts |
| `keep` | `0` \| `1` | 1 remembers in the world save, under `tag`, that this dino was made. The same tag never makes a second one<br>*(since 0.30)* |
| `team` | whole number | The tribe it will belong to |
| `pid` | whole number | Number of the player it will belong to |
| `pname` | text | Name of that player |
| `tname` | text | Name of the tribe |
| `name` | text | Its name |
| `neutered` | `0` \| `1` | 1 neutered or spayed, 0 not |
| `colors` | text | Color numbers for the 6 regions: `55,76,,64`. An empty place keeps what is there |
| `pts` | text | Wild points: `HEALTH:40,MELEE_DAMAGE:35`. See [Stats](#stats) |
| `tpts` | text | Points it got since it was tamed, written the same way |
| `mpts` | text | Mutation points, written the same way |
| `imprint` | number<br>0 or more | Imprinting in percent |
| `imprinter` | text | Who imprinted it, as shown |
| `imprinter_id` | text | Account of who imprinted it (`account` in `players`). The bonus for the rider goes by this one<br>*(since 0.37)* |
| `mutm` | whole number<br>0 or more | Mutation counter of the father's side<br>*(since 0.25)* |
| `mutf` | whole number<br>0 or more | Mutation counter of the mother's side<br>*(since 0.25)* |
| `age` | number<br>0 to 1 | 0 newborn, 1 grown up |
| `cleartraits` | `0` \| `1` | 1 takes all gene traits off first, so only those in `traits` are left<br>*(since 0.31)* |
| `traits` | text | Gene traits to add: `Name[tier],Name[tier]`, tier from 0<br>*(since 0.7)* |

##### A structure

| Argument | Type | Meaning |
| --- | --- | --- |
| `kind` *(required)* | `structure` | Makes a structure |
| `bp` *(required)* | text | Path of the class |
| `x` *(required)* | number |  |
| `y` *(required)* | number |  |
| `z` *(required)* | number |  |
| `yaw` | number<br>default `0` | The way it faces, in degrees |
| `tag` | text | A name of your own to find it by, until the server restarts |
| `parent` | text | Id of the structure it stands on. It then falls with that one<br>*(since 0.17)* |
| `team` | whole number | The tribe it will belong to |
| `pid` | whole number | Number of the player it will belong to |
| `pname` | text | Name of that player |
| `tname` | text | Name of the tribe |

#### Answer for a dino

[Dino](#shape-dino)

#### Answer for a structure *(since 0.3)*

[Structure](#shape-structure)

#### Answer when the tag was used before *(since 0.30)*

With `keep=1`. Nothing was made.

| Name | Type | Meaning |
| --- | --- | --- |
| `tag` | text |  |
| `id` | text |  |
| `ts` | number | When it was made, in unix time |
| `removed` | number or null | When the bridge took it away. null: it didn't |
| `existed` | `true` |  |

**Errors:** [`bad_args`](#errors), [`bad_class`](#errors), [`not_found`](#errors), [`spawn_failed`](#errors), [`not_tamed`](#errors), [`limit`](#errors)

#### Examples

```
ScriptCommand AB k3f9.11 spawn kind=dino bp=/Game/PrimalEarth/Dinos/Raptor/Raptor_Character_BP.Raptor_Character_BP_C x=12000 y=-4500 z=320 pts=HEALTH:40,MELEE_DAMAGE:35 sex=f team=1300000001 tname=Pack name=Rusty
[AB] k3f9.11 ok {"id":"284719443_120945512","kind":"dino","bp":"/Game/PrimalEarth/Dinos/Raptor/Raptor_Character_BP.Raptor_Character_BP_C","class":"Raptor_Character_BP_C","pos":[12000,-4500,320],"level":76,"total_level":76,"base_points":{"HEALTH":40,"MELEE_DAMAGE":35},"tamed_points":{},"mutated_points":{},"health_pct":100,"female":true,"tamed":true,"team":1300000001,"name":"Rusty","tname":"Pack","pname":"","pid":0,"neutered":false,"imprint":0,"imprinter":"","colors":[55,76,0,64,0,0],"traits":[]}
```

```
ScriptCommand AB k3f9.12 spawn kind=structure bp=/Game/PrimalEarth/Structures/StorageBox_Small.StorageBox_Small_C x=12000 y=-4500 z=320 yaw=90 team=1300000001
[AB] k3f9.12 ok {"id":"s1823345","kind":"structure","class":"StorageBox_Small_C","pos":[12000,-4500,320],"yaw":90,"team":1300000001,"health":1000,"max_health":1000,"tname":"Pack","pid":1001,"pname":"Ann"}
```

### `dino`

Changes dinos

Send only what you want to change. `pts`, `tpts` and `mpts` change only the stats they name.

`tag` picks dinos here; it doesn't give them a tag.

#### Arguments

Needs `id` or `tag` or `r`.

| Argument | Type | Meaning |
| --- | --- | --- |
| `id` | text | One by its id |
| `tag` | text | All that were given this tag. Tags are gone after a server restart |
| `class` | text | Only this class: its exact name, like `Raptor_Character_BP_C` |
| `x` | number | Middle of a circle |
| `y` | number |  |
| `r` | number<br>0 or more | Radius of the circle. Height doesn't count |
| `z` | number | With `x`, `y` and `r`: only within 10,000 above or below. **Give it when you can:** the search is much faster then<br>*(since 0.26)* |
| `of_team` | whole number | Only this tribe's (`team` is the new tribe) |
| `team` | whole number | The tribe it will belong to |
| `pid` | whole number | Number of the player it will belong to |
| `pname` | text | Name of that player |
| `tname` | text | Name of the tribe |
| `name` | text | Its name |
| `neutered` | `0` \| `1` | 1 neutered or spayed, 0 not |
| `colors` | text | Color numbers for the 6 regions: `55,76,,64`. An empty place keeps what is there |
| `pts` | text | Wild points: `HEALTH:40,MELEE_DAMAGE:35`. See [Stats](#stats) |
| `tpts` | text | Points it got since it was tamed, written the same way |
| `mpts` | text | Mutation points, written the same way |
| `imprint` | number<br>0 or more | Imprinting in percent |
| `imprinter` | text | Who imprinted it, as shown |
| `imprinter_id` | text | Account of who imprinted it (`account` in `players`). The bonus for the rider goes by this one<br>*(since 0.37)* |
| `mutm` | whole number<br>0 or more | Mutation counter of the father's side<br>*(since 0.25)* |
| `mutf` | whole number<br>0 or more | Mutation counter of the mother's side<br>*(since 0.25)* |
| `age` | number<br>0 to 1 | 0 newborn, 1 grown up |
| `cleartraits` | `0` \| `1` | 1 takes all gene traits off first, so only those in `traits` are left<br>*(since 0.31)* |
| `traits` | text | Gene traits to add: `Name[tier],Name[tier]`, tier from 0<br>*(since 0.7)* |
| `lvl` | whole number<br>1 or more | New level. Spreads all wild points again |
| `sex` | `m` \| `f` | Answers `unsupported`: the sex can't be changed |
| `rmtraits` | text | Gene traits to take off, written as in `traits`<br>*(since 0.7)* |
| `to` | text | Moves it: `x:y:z` |
| `heal` | `0` \| `1` | 1 fills health, stamina and food |
| `wild` | `0` \| `1` | 1 makes a tame wild again |
| `damage` | number<br>0 or more | Takes exactly this much health<br>*(since 0.9)* |
| `scaled` | `0` \| `1` | 1, with `damage`: a normal hit, which its resistance makes smaller<br>*(since 0.9)* |
| `by` | whole number | With `damage`: the player who gets the blame, and the kill<br>*(since 0.10)* |
| `kill` | `0` \| `1` | 1 kills it |
| `destroy` | `0` \| `1` | 1 takes it away without a body |
| `keep` | text | With `id`: remembers the dino under this tag, as `spawn` does with `keep=1`. Does nothing else<br>*(since 0.30)* |

#### Answer with id

The dino as it is now.

[Dino](#shape-dino)

#### Answer with tag or place

Killed ones and those taken away aren't in the list. The same answer comes with `id` when the dino itself is gone after it.

| Name | Type | Meaning |
| --- | --- | --- |
| `dinos` | list of [Dino](#shape-dino) |  |

#### Answer with keep *(since 0.30)*

| Name | Type | Meaning |
| --- | --- | --- |
| `row` | object |  |
| `row.tag` | text |  |
| `row.id` | text |  |
| `row.ts` | number | When it was registered, in unix time |
| `row.removed` | number or null |  |

**Errors:** [`bad_args`](#errors), [`not_found`](#errors), [`unsupported`](#errors), [`exists`](#errors), [`limit`](#errors)

#### Example

```
ScriptCommand AB k3f9.13 dino id=284719443_120945512 heal=1 tpts=HEALTH:10
[AB] k3f9.13 ok {"id":"284719443_120945512","kind":"dino","bp":"/Game/PrimalEarth/Dinos/Raptor/Raptor_Character_BP.Raptor_Character_BP_C","class":"Raptor_Character_BP_C","pos":[12000,-4500,320],"level":76,"total_level":86,"base_points":{"HEALTH":40,"MELEE_DAMAGE":35},"tamed_points":{"HEALTH":10},"mutated_points":{},"health_pct":100,"female":true,"tamed":true,"team":1300000001,"name":"Rusty","tname":"Pack","pname":"","pid":0,"neutered":false,"imprint":0,"imprinter":"","colors":[55,76,0,64,0,0],"traits":[]}
```

<a id="order"></a>

### `order` *(since 0.29)*

Gives orders to tamed dinos

A wild dino to attack must be within 15,000 of the first of them. The game lets a dino follow only a player of its own tribe; it stops within seconds otherwise.

#### Arguments

Needs `id` or `tag` or `r`.

| Argument | Type | Meaning |
| --- | --- | --- |
| `id` | text | One by its id |
| `tag` | text | All that were given this tag. Tags are gone after a server restart |
| `class` | text | Only this class: its exact name, like `Raptor_Character_BP_C` |
| `x` | number | Middle of a circle |
| `y` | number |  |
| `r` | number<br>0 or more | Radius of the circle. Height doesn't count |
| `z` | number | With `x`, `y` and `r`: only within 10,000 above or below. **Give it when you can:** the search is much faster then<br>*(since 0.26)* |
| `of_team` | whole number | Only this tribe's (`team` is the new tribe) |
| `follow` | whole number | Number of the player to follow |
| `stay` | `0` \| `1` | 1: stop following |
| `stance` | `passive` \| `neutral` \| `aggressive` \| `flee` |  |
| `attack` | text | Id of a dino, or `p` and the number of a player |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `dinos` | list of object | How they are now |
| `dinos[].id` | text |  |
| `dinos[].follow` | anything | Who it follows. null: nobody |
| `dinos[].stance` | text or null | null is the game's "attack my target", which a new tame has too |
| `dinos[].attack` | anything | What it attacks. null: nothing |

**Errors:** [`bad_args`](#errors), [`not_found`](#errors), [`limit`](#errors)

#### Example

```
ScriptCommand AB k3f9.14 order tag=guards stance=aggressive stay=1
[AB] k3f9.14 ok {"dinos":[{"id":"284719443_120945512","follow":null,"stance":"aggressive","attack":null}]}
```

<a id="made"></a>

### `made` *(since 0.30)*

Tells whether a dino with this tag was ever made

For when an answer got lost and you don't know whether the dino is there. All times are unix time. The list is in the world save and holds the last 2,000.

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `tag` *(required)* | text | The tag from `spawn keep=1` or `dino keep=` |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `row` | object or null | null: there is none |
| `row.tag` | text |  |
| `row.id` | text |  |
| `row.ts` | number | When it was made |
| `row.removed` | number or null | When the bridge took it away. null: it didn't. It may still have died or be in a cryopod |
| `since` | number | From when on the list is complete |
| `now` | number | The server's clock |
| `pending` | true or false | True: a command that may still make one is waiting. Ask again |

**Errors:** [`bad_args`](#errors)

#### Example

```
ScriptCommand AB k3f9.15 made tag=order-5512
[AB] k3f9.15 ok {"row":{"tag":"order-5512","id":"284719443_120945512","ts":1798526889,"removed":null},"since":1798000000,"now":1798530000,"pending":false}
```

<a id="cryo"></a>

### `cryo` *(since 0.7)*

Puts a dino into a cryopod

The dino leaves the world. The pod works as one that a player filled. Only tamed dinos. Before 0.35 a wild one was deleted and the pod was empty.

#### Arguments

Needs `player` or `into`.

| Argument | Type | Meaning |
| --- | --- | --- |
| `id` *(required)* | text | The dino |
| `player` | whole number | The player who gets the pod |
| `into` | text | Or the structure it goes into, `s123` |
| `pod` | text | Path of another class of pod |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `id` | text |  |
| `target` | text | `p` and the player's number, or the structure |
| `pod` | anything | The pod that was made |

**Errors:** [`bad_args`](#errors), [`not_found`](#errors), [`no_inventory`](#errors), [`bad_class`](#errors), [`not_tamed`](#errors), [`empty_pod`](#errors)

#### Example

```
ScriptCommand AB k3f9.16 cryo id=284719443_120945512 player=1001
[AB] k3f9.16 ok {"id":"284719443_120945512","target":"p1001","pod":"PrimalItem_WeaponEmptyCryopod_C"}
```

### Structures

| Command | What it does |
| --- | --- |
| [`structure`](#structure) | Changes structures |
| [`link`](#link) | Links two structures |
| [`wall`](#wall) | Places many of one piece, in columns |
| [`destroy`](#destroy) | Takes dinos or structures away |
| [`clear`](#clear) | Clears trees, bushes and stones |

<a id="structure"></a>

### `structure` *(since 0.5)*

Changes structures

#### Arguments

Needs `id` or `tag` or `r`.

| Argument | Type | Meaning |
| --- | --- | --- |
| `id` | text | One by its id |
| `tag` | text | All that were given this tag. Tags are gone after a server restart |
| `class` | text | Only this class: its exact name, like `Raptor_Character_BP_C` |
| `x` | number | Middle of a circle |
| `y` | number |  |
| `r` | number<br>0 or more | Radius of the circle. Height doesn't count |
| `z` | number | With `x`, `y` and `r`: only within 10,000 above or below. **Give it when you can:** the search is much faster then<br>*(since 0.26)* |
| `of_team` | whole number | Only this tribe's (`team` is the new tribe) |
| `team` | whole number | The tribe it will belong to |
| `pid` | whole number | Number of the player it will belong to |
| `pname` | text | Name of that player |
| `tname` | text | Name of the tribe |
| `max_health` | number<br>above 0 |  |
| `health_pct` | number<br>0 to 100 | Health in percent |
| `heal` | `0` \| `1` | 1 fills the health |
| `damage` | number<br>0 or more | Takes exactly this much health |
| `scaled` | `0` \| `1` | 1, with `damage`: a normal hit, which its resistance makes smaller<br>*(since 0.9)* |
| `locked` | `0` \| `1` | 1 locks it, 0 unlocks it |
| `addtag` | text | Gives it a tag |
| `text` | text | Text of a sign<br>*(since 0.7)* |
| `on` | `0` \| `1` | 1 switches it on, 0 off. A torch needs fuel first<br>*(since 0.22)* |
| `range` | `0` \| `1` \| `2` | Turrets: low, medium, high<br>*(since 0.29)* |
| `targets` | `0` \| `1` \| `2` \| `3` \| `4` \| `5` | Turrets: place in the game's own list of targets<br>*(since 0.29)* |
| `pin` | whole number | Answers `unsupported`: PIN codes can't be set |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `structures` | list of [Structure](#shape-structure) and more | The structures as they are now |
| `structures[].range` *(not always)* | whole number | Turrets only<br>*(since 0.29)* |
| `structures[].targets` *(not always)* | whole number | Turrets only<br>*(since 0.29)* |

**Errors:** [`bad_args`](#errors), [`not_found`](#errors), [`unsupported`](#errors), [`limit`](#errors)

#### Example

```
ScriptCommand AB k3f9.17 structure id=s1823345 locked=1 heal=1
[AB] k3f9.17 ok {"structures":[{"id":"s1823345","kind":"structure","class":"StorageBox_Small_C","pos":[12000,-4500,320],"yaw":90,"team":1300000001,"health":1000,"max_health":1000,"tname":"Pack","pid":1001,"pname":"Ann"}]}
```

<a id="link"></a>

### `link` *(since 0.17)*

Links two structures

The game's own link: for power, pipes and wireless.

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `a` *(required)* | text | Id of the first |
| `b` *(required)* | text | Id of the second |
| `both` | `0` \| `1` | 1 links them both ways |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `a` | text |  |
| `b` | text |  |

**Errors:** [`not_found`](#errors)

#### Example

```
ScriptCommand AB k3f9.18 link a=s1823345 b=s1823399 both=1
[AB] k3f9.18 ok {"a":"s1823345","b":"s1823399"}
```

<a id="wall"></a>

### `wall` *(since 0.22)*

Places many of one piece, in columns

The pieces aren't linked to each other.

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `bp` *(required)* | text | Path of the class |
| `at` *(required)* | text | The lowest piece of each column: `x:y:z:yaw;x:y:z:yaw` |
| `rows` | whole number<br>1 or more, default `1` | Pieces on top of each other |
| `step` | number<br>default `0` | Height from one to the next |
| `team` | whole number | The tribe they belong to |
| `tname` | text | Name of the tribe |
| `tag` | text | A name of your own to find them by, until the server restarts |
| `health` | number<br>above 0 | Their most health, and their health |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `placed` | whole number |  |

**Errors:** [`bad_args`](#errors), [`bad_class`](#errors)

#### Example

```
ScriptCommand AB k3f9.19 wall bp=/Game/PrimalEarth/Structures/Stone/StoneWall.StoneWall_C at=12000:-4500:320:0;12300:-4500:320:0 rows=3 step=300 team=1300000001
[AB] k3f9.19 ok {"placed":6}
```

### `destroy`

Takes dinos or structures away

They are gone at once, without a body or a bag. **There is no way back.** To look things up, use `query`, not `dryrun`.

#### Arguments

Needs `id` or `tag` or `r`.

| Argument | Type | Meaning |
| --- | --- | --- |
| `id` | text | One by its id |
| `tag` | text | All that were given this tag. Tags are gone after a server restart |
| `class` | text | Only this class: its exact name, like `Raptor_Character_BP_C` |
| `x` | number | Middle of a circle |
| `y` | number |  |
| `r` | number<br>0 or more | Radius of the circle. Height doesn't count |
| `z` | number | With `x`, `y` and `r`: only within 10,000 above or below. **Give it when you can:** the search is much faster then<br>*(since 0.26)* |
| `team` | whole number | Only this tribe's |
| `kind` | `dino` \| `structure`<br>default `dino` |  |
| `dryrun` | `0` \| `1` | 1 only tells what would go |
| `quiet` | `0` \| `1` | 1 answers with a number, not with every id<br>*(since 0.22)* |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `ids` | list of text |  |

#### Answer with quiet=1 *(since 0.22)*

| Name | Type | Meaning |
| --- | --- | --- |
| `n` | whole number |  |

**Errors:** [`bad_args`](#errors), [`limit`](#errors)

#### Example

```
ScriptCommand AB k3f9.20 destroy kind=structure tag=arena dryrun=1
[AB] k3f9.20 ok {"ids":["s1823345","s1823399"]}
```

<a id="clear"></a>

### `clear` *(since 0.6)*

Clears trees, bushes and stones

Harvests them as a dino would, so they grow back like any others. About 1,000 go with one command. Use small circles.

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `x` *(required)* | number |  |
| `y` *(required)* | number |  |
| `z` *(required)* | number | Height of the ground |
| `r` *(required)* | number<br>above 0 | Radius |
| `dryrun` | `0` \| `1` | 1 only counts |
| `regrow` | `0` \| `1` | 1 brings them back |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `found` | whole number |  |
| `removed` | whole number |  |
| `remaining` | whole number | Send it again until this is 0 |

#### Answer with dryrun=1

| Name | Type | Meaning |
| --- | --- | --- |
| `found` | whole number |  |

#### Answer with regrow=1

| Name | Type | Meaning |
| --- | --- | --- |
| `regrown` | whole number |  |
| `visible` | whole number |  |

**Errors:** [`bad_args`](#errors), [`bad_class`](#errors), [`limit`](#errors)

#### Example

```
ScriptCommand AB k3f9.21 clear x=12000 y=-4500 z=320 r=1500
[AB] k3f9.21 ok {"found":303,"removed":303,"remaining":0}
```

### Items

| Command | What it does |
| --- | --- |
| [`fill`](#fill) | Puts items into dinos, structures or a player |
| [`give`](#give) | Gives items to a player |
| [`inv`](#inv) | Lists an inventory |
| [`take`](#take) | Takes an exact number of an item away |
| [`gear`](#gear) | Lists and repairs worn-down gear |
| [`scanner`](#scanner) | Gives a gene scanner with traits in it |
| [`bag`](#bag) | Lists a player's bodies and death bags, or brings one back |
| [`safe`](#safe) | Keeps items out of the game for a while |
| [`chibi`](#chibi) | Works with a player's chibis |

<a id="fill"></a>

### `fill` *(since 0.4)*

Puts items into dinos, structures or a player

One item in `items` is `path,qty,quality,bp,equip,stats,tier,rating`. Only the path is needed; leave out what you don't need from the end.

| Place | Meaning |
| --- | --- |
| `path` | Path of the class |
| `qty` | How many. 1 without it |
| `quality` | Upper end of a random roll, not a tier. 0 is a plain item |
| `bp` | 1 for a blueprint |
| `equip` | 1 to put it on |
| `stats` | Raw stat values, `index:value/index:value`. 1 is armor, 2 durability, 3 weapon damage |
| `tier` | 0 primitive to 5 ascendant (0.15) |
| `rating` | The number behind the tier (0.15) |

A dino has an inventory only once it is tame.

#### Arguments

Needs `player` or `id` or `tag`.

| Argument | Type | Meaning |
| --- | --- | --- |
| `id` | text | One by its id |
| `tag` | text | All that were given this tag. Tags are gone after a server restart |
| `class` | text | Only this class: its exact name, like `Raptor_Character_BP_C` |
| `x` | number | Middle of a circle |
| `y` | number |  |
| `r` | number<br>0 or more | Radius of the circle. Height doesn't count |
| `z` | number | With `x`, `y` and `r`: only within 10,000 above or below. **Give it when you can:** the search is much faster then<br>*(since 0.26)* |
| `team` | whole number | Only this tribe's |
| `player` | whole number | Number of a player who is online |
| `kind` | `dino` \| `structure`<br>default `dino` | What `id` or `tag` is about |
| `items` | text | The items, with `;` between them. See above how one is written |
| `clear` | `0` \| `1` | 1 empties the inventory first |
| `list` | `0` \| `1` | 1 adds the whole inventory to the answer |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `targets` | list of object | One for each inventory |
| `targets[].id` | text | `p` and the player's number, or the dino or structure |
| `targets[].error` *(not always)* | `no_inventory` \| `disabled` | Nothing was given. `disabled`: the bridge was switched off meanwhile |
| `targets[].added` *(not always)* | whole number | How many entries of `items` it got |
| `targets[].failed` *(not always)* | text | Paths that couldn't be given, with commas between them |
| `targets[].unequipped` *(not always)* | text | Items that should be worn but aren't, like a saddle for another dino. They are in the inventory |
| `targets[].short` *(not always)* | text | What didn't fit: `path:number,path:number`<br>*(since 0.26)* |
| `targets[].items` *(not always)* | list of [Item](#shape-item) | With `list=1`, and always for `inv` |

**Errors:** [`bad_args`](#errors), [`not_found`](#errors)

#### Example

```
ScriptCommand AB k3f9.22 fill kind=structure id=s1823345 items=/Game/PrimalEarth/CoreBlueprints/Resources/PrimalItemResource_MetalIngot.PrimalItemResource_MetalIngot_C,500
[AB] k3f9.22 ok {"targets":[{"id":"s1823345","added":1,"failed":"","unequipped":""}]}
```

<a id="give"></a>

### `give` *(since 0.4)*

Gives items to a player

The same command as `fill` under another name. Items are written as there.

#### Arguments

Needs `player` or `id` or `tag`.

| Argument | Type | Meaning |
| --- | --- | --- |
| `id` | text | One by its id |
| `tag` | text | All that were given this tag. Tags are gone after a server restart |
| `class` | text | Only this class: its exact name, like `Raptor_Character_BP_C` |
| `x` | number | Middle of a circle |
| `y` | number |  |
| `r` | number<br>0 or more | Radius of the circle. Height doesn't count |
| `z` | number | With `x`, `y` and `r`: only within 10,000 above or below. **Give it when you can:** the search is much faster then<br>*(since 0.26)* |
| `team` | whole number | Only this tribe's |
| `player` | whole number | Number of a player who is online |
| `kind` | `dino` \| `structure`<br>default `dino` | What `id` or `tag` is about |
| `items` | text | The items, with `;` between them. See above how one is written |
| `clear` | `0` \| `1` | 1 empties the inventory first |
| `list` | `0` \| `1` | 1 adds the whole inventory to the answer |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `targets` | list of object | One for each inventory |
| `targets[].id` | text | `p` and the player's number, or the dino or structure |
| `targets[].error` *(not always)* | `no_inventory` \| `disabled` | Nothing was given. `disabled`: the bridge was switched off meanwhile |
| `targets[].added` *(not always)* | whole number | How many entries of `items` it got |
| `targets[].failed` *(not always)* | text | Paths that couldn't be given, with commas between them |
| `targets[].unequipped` *(not always)* | text | Items that should be worn but aren't, like a saddle for another dino. They are in the inventory |
| `targets[].short` *(not always)* | text | What didn't fit: `path:number,path:number`<br>*(since 0.26)* |
| `targets[].items` *(not always)* | list of [Item](#shape-item) | With `list=1`, and always for `inv` |

**Errors:** [`bad_args`](#errors), [`not_found`](#errors)

#### Example

```
ScriptCommand AB k3f9.23 give player=1001 items=/Game/PrimalEarth/CoreBlueprints/Resources/PrimalItemResource_MetalIngot.PrimalItemResource_MetalIngot_C,200
[AB] k3f9.23 ok {"targets":[{"id":"p1001","added":1,"failed":"","unequipped":""}]}
```

<a id="inv"></a>

### `inv` *(since 0.4)*

Lists an inventory

The same command as `fill`, with the list switched on. **`items` and `clear` work here too.** Leave them out to only look.

A player's inventory also holds engrams and the account's skins, often hundreds of log lines. Use `goods=1`, and don't ask it in a loop.

#### Arguments

Needs `player` or `id` or `tag`.

| Argument | Type | Meaning |
| --- | --- | --- |
| `id` | text | One by its id |
| `tag` | text | All that were given this tag. Tags are gone after a server restart |
| `class` | text | Only this class: its exact name, like `Raptor_Character_BP_C` |
| `x` | number | Middle of a circle |
| `y` | number |  |
| `r` | number<br>0 or more | Radius of the circle. Height doesn't count |
| `z` | number | With `x`, `y` and `r`: only within 10,000 above or below. **Give it when you can:** the search is much faster then<br>*(since 0.26)* |
| `team` | whole number | Only this tribe's |
| `player` | whole number | Number of a player who is online |
| `kind` | `dino` \| `structure`<br>default `dino` | What `id` or `tag` is about |
| `goods` | `0` \| `1` | 1 lists only what a player can part with: no engrams, implant, skins of the account or worn items<br>*(since 0.32)* |
| `items` | text | The items, with `;` between them. See above how one is written |
| `clear` | `0` \| `1` | 1 empties the inventory first |
| `list` | `0` \| `1` | 1 adds the whole inventory to the answer |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `targets` | list of object | One for each inventory |
| `targets[].id` | text | `p` and the player's number, or the dino or structure |
| `targets[].error` *(not always)* | `no_inventory` \| `disabled` | Nothing was given. `disabled`: the bridge was switched off meanwhile |
| `targets[].added` *(not always)* | whole number | How many entries of `items` it got |
| `targets[].failed` *(not always)* | text | Paths that couldn't be given, with commas between them |
| `targets[].unequipped` *(not always)* | text | Items that should be worn but aren't, like a saddle for another dino. They are in the inventory |
| `targets[].short` *(not always)* | text | What didn't fit: `path:number,path:number`<br>*(since 0.26)* |
| `targets[].items` *(not always)* | list of [Item](#shape-item) | With `list=1`, and always for `inv` |

**Errors:** [`bad_args`](#errors), [`not_found`](#errors)

#### Example

```
ScriptCommand AB k3f9.24 inv player=1001 goods=1
[AB] k3f9.24 ok {"targets":[{"id":"p1001","added":0,"failed":"","unequipped":"","items":[{"id":"219034412_-88120345","name":"","crafter":"","crafter_tribe":"","durability":0,"class":"PrimalItemResource_MetalIngot_C","qty":200,"bp":false,"quality":0,"rating":0,"stats":[0,0,0,0,0,0,0,0],"equipped":false}]}]}
```

<a id="take"></a>

### `take` *(since 0.29)*

Takes an exact number of an item away

All or nothing: with too few there, nothing is taken and the error is `short`, with the number that is there as its message.

#### Arguments

Needs `player` and `item` or `player` and `iid` or `id` and `item` or `id` and `iid`.

| Argument | Type | Meaning |
| --- | --- | --- |
| `player` | whole number | From this player |
| `id` | text | Or from this dino or structure |
| `kind` | `dino` \| `structure`<br>default `dino` | What `id` is |
| `item` | text | Path of the class. Counts only plain items: no blueprints, nothing worn, no gear with stats |
| `iid` | text | Or the id of one item, from `inv` |
| `n` *(required)* | whole number<br>1 or more | How many |
| `part` | `0` \| `1` | 1 takes what is there when there is less |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `taken` | whole number |  |
| `left` | whole number | How many are still there |

**Errors:** [`bad_args`](#errors), [`bad_class`](#errors), [`not_found`](#errors), [`no_inventory`](#errors), [`short`](#errors)

#### Example

```
ScriptCommand AB k3f9.25 take player=1001 item=/Game/PrimalEarth/CoreBlueprints/Resources/PrimalItemResource_MetalIngot.PrimalItemResource_MetalIngot_C n=50
[AB] k3f9.25 ok {"taken":50,"left":150}
```

<a id="gear"></a>

### `gear` *(since 0.32)*

Lists and repairs worn-down gear

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `player` *(required)* | whole number |  |
| `repair` | text | `worn` (what they wear and have on the hotbar), `all`, or item ids with commas between them. Without it the command only lists |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number |  |
| `repaired` | whole number |  |
| `items` *(not always)* | list of object | What is worn down. Only when listing |
| `items[].id` | text |  |
| `items[].class` | text |  |
| `items[].q` | whole number | Tier, 0 to 5 |
| `items[].dur` | number | Durability now |
| `items[].max` | number | Durability when whole |
| `items[].worn` | true or false |  |

**Errors:** [`bad_args`](#errors), [`not_found`](#errors)

#### Example

```
ScriptCommand AB k3f9.26 gear player=1001 repair=worn
[AB] k3f9.26 ok {"player":1001,"repaired":3}
```

<a id="scanner"></a>

### `scanner` *(since 0.20)*

Gives a gene scanner with traits in it

Only players with the Bob's Tall Tales pack can use the scanner.

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `player` *(required)* | whole number |  |
| `class` *(required)* | text | Path of the dino class the traits come from |
| `traits` *(required)* | text | 1 to 10 traits: `Name[tier],Name[tier]`, tier from 0 |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number |  |
| `traits` | whole number |  |

**Errors:** [`bad_args`](#errors), [`bad_class`](#errors), [`not_found`](#errors), [`no_inventory`](#errors)

#### Example

```
ScriptCommand AB k3f9.27 scanner player=1001 class=/Game/PrimalEarth/Dinos/Raptor/Raptor_Character_BP.Raptor_Character_BP_C traits=Fast[1]
[AB] k3f9.27 ok {"player":1001,"traits":1}
```

<a id="bag"></a>

### `bag` *(since 0.26)*

Lists a player's bodies and death bags, or brings one back

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `player` *(required)* | whole number |  |
| `bring` | text | Id of the bag to bring into their inventory. Without it the command only lists |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number |  |
| `bags` | list of object | Those that still have something in them |
| `bags[].id` | text |  |
| `bags[].kind` | `body` \| `cache` |  |
| `bags[].items` | whole number | How many items. The account's own skins don't count (0.31) |
| `bags[].free` | whole number | How many of them are other skins or chibis<br>*(since 0.31)* |
| `bags[].fit` | whole number | How many the player can carry now. -1: they are dead or not online<br>*(since 0.30)* |
| `bags[].left` | number | Seconds until it goes away. -1: not known |
| `bags[].pos` | list of 3 numbers |  |

#### Answer with bring

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number |  |
| `bag` | text |  |
| `moved` | whole number |  |
| `left` | whole number | What didn't fit and is still there |
| `free` | whole number | How many of the moved are skins or chibis<br>*(since 0.31)* |

**Errors:** [`bad_args`](#errors), [`not_found`](#errors), [`no_bag`](#errors)

#### Examples

```
ScriptCommand AB k3f9.28 bag player=1001
[AB] k3f9.28 ok {"player":1001,"bags":[{"id":"s1830021","kind":"cache","items":42,"free":0,"fit":42,"left":1200,"pos":[11800,-4700,300]}]}
```

```
ScriptCommand AB k3f9.29 bag player=1001 bring=s1830021
[AB] k3f9.29 ok {"player":1001,"bag":"s1830021","moved":42,"left":0,"free":0}
```

<a id="safe"></a>

### `safe` *(since 0.26)*

Keeps items out of the game for a while

The safe is a list in the world save, for example for a market. An item is either with the player or in the safe, also after a crash. Worn items, implants and what spoils aren't taken.

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `player` | whole number | Needed with `put` and `give` |
| `put` | text | Id of an item to take from the player into the safe |
| `n` | whole number<br>1 or more | With `put`: how many of the stack |
| `give` | whole number | Key of something in the safe to hand to the player. It need not be the player it came from |
| `from` | whole number<br>0 or more, default `0` | Listing: where the page begins |
| `limit` | whole number<br>1 or more, default `50` | Listing: how many |
| `gone` | `0` \| `1` | 1, listing: adds what was handed out |

#### Answer with put

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number |  |
| `key` | whole number | Its key in the safe |
| `n` | whole number | How many |
| `item` | [Item](#shape-item) |  |

#### Answer with give

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number |  |
| `key` | whole number |  |

#### Answer without either

| Name | Type | Meaning |
| --- | --- | --- |
| `n` | whole number | How much is in the safe |
| `rows` | list of object |  |
| `rows[].key` | whole number |  |
| `rows[].who` | anything | The player who put it in |
| `rows[].n` | whole number |  |
| `rows[].at` | number | When, in unix time |
| `rows[].item` | [Item](#shape-item) |  |
| `gone` *(not always)* | list of text | The last 1,000 that were handed out, as `key:player` |

**Errors:** [`bad_args`](#errors), [`not_found`](#errors), [`no_item`](#errors), [`bad_amount`](#errors), [`spoils`](#errors), [`kept`](#errors), [`taken`](#errors), [`no_key`](#errors), [`full`](#errors), [`refused`](#errors)

#### Examples

```
ScriptCommand AB k3f9.30 safe player=1001 give=48121
[AB] k3f9.30 ok {"player":1001,"key":48121}
```

```
ScriptCommand AB k3f9.31 safe
[AB] k3f9.31 ok {"n":0,"rows":[]}
```

<a id="chibi"></a>

### `chibi` *(since 0.32)*

Works with a player's chibis

Without more than `player` it only lists. A chibi holds 2,025,000 XP at most.

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `player` *(required)* | whole number |  |
| `from` | text | With `to`: moves all XP from this chibi |
| `to` | text | to this one. What is over the most a chibi can have stays with the first |
| `id` | text | With `xp`: this chibi |
| `xp` | number<br>0 or more | gets exactly this much XP, and the level that goes with it |
| `mine` | text | Marks this chibi as the player's own |
| `back` | `0` \| `1` | 1 brings the player's own chibi back, as it was last seen. The old one goes away |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number |  |
| `mine` | object or null | The player's own chibi as it was last seen |
| `mine.class` | text |  |
| `mine.level` | whole number |  |
| `mine.xp` | number |  |
| `mine.at` | number | When, in unix time |
| `chibis` | list of [Chibi](#shape-chibi) | What they carry or wear now |

**Errors:** [`bad_args`](#errors), [`not_found`](#errors), [`no_item`](#errors), [`taken`](#errors), [`none_marked`](#errors), [`with_you`](#errors), [`full`](#errors), [`refused`](#errors)

#### Example

```
ScriptCommand AB k3f9.32 chibi player=1001 mine=219034412_-88120345
[AB] k3f9.32 ok {"player":1001,"mine":{"class":"PrimalItemCostume_Chibi_Rex_C","level":2,"xp":140000,"at":1798526889},"chibis":[{"id":"219034412_-88120345","class":"PrimalItemCostume_Chibi_Rex_C","level":2,"xp":140000,"worn":false,"mine":true}]}
```

### Players

| Command | What it does |
| --- | --- |
| [`players`](#players) | Lists the players who are online |
| [`notify`](#notify) | Shows a message on the screen |
| [`tp`](#tp) | Moves a player |
| [`hurt`](#hurt) | Takes health from a player |
| [`buff`](#buff) | Adds or removes a buff |
| [`cheat`](#cheat) | Runs a console command as an admin who is online |
| [`engram`](#engram) | Tells which engrams a player has, unlocks more or takes them away, and hides engrams for everybody |
| [`char`](#char) | Tells and changes a player's level, points, experience and what they have of each stat |
| [`statpoints`](#statpoints) | Moves a player's level points into crafting, and back |

<a id="players"></a>

### `players` *(since 0.9)*

Lists the players who are online

Every line in the game log costs the server time. Ask only for the groups you need when many are online. Counters that are 0 are left out (0.29).

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `fields` | text | Only these groups: any of `body,stats,live`, or `basic` for none of them. Without it, all<br>*(since 0.25)* |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `day` | whole number | Day in the game |
| `time` | text | Time in the game |
| `ev` | whole number | Number of the last stored event. See `events`<br>*(since 0.24)* |
| `boot` | whole number | Different after each start of the server<br>*(since 0.24)* |
| `players` | list of [Player](#shape-player) |  |

#### Example

```
ScriptCommand AB k3f9.33 players fields=basic
[AB] k3f9.33 ok {"day":163,"time":"Day 163, 17:03:37","ev":5120,"boot":461507122,"players":[{"id":1001,"name":"Ann","tribe":"Pack","team":1300000001,"pos":[12100,-4400,330],"level":88,"health":320,"health_max":340,"riding":null,"dead":false,"admin":false,"account":"0002a1b2c3"}]}
```

<a id="notify"></a>

### `notify` *(since 0.5)*

Shows a message on the screen

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `text` *(required)* | text |  |
| `player` | text | Number of a player, or `all` |
| `x` | number | Or everybody within `r` of this place<br>*(since 0.27)* |
| `y` | number | *(since 0.27)* |
| `r` | number<br>0 or more | Radius. Needs `x` and `y`<br>*(since 0.27)* |
| `z` | number | With a place: only within `h` above or below<br>*(since 0.27)* |
| `h` | number<br>0 or more, default `1500` | *(since 0.27)* |
| `secs` | number<br>0 or more, default `5` | How long it stays |
| `color` | text | `r:g:b`, each 0 to 1 |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `sent` | whole number | How many got it. 0 is no error |

**Errors:** [`bad_args`](#errors)

#### Example

```
ScriptCommand AB k3f9.34 notify player=all text=Restart%20in%205%20minutes secs=10 color=1:0.6:0
[AB] k3f9.34 ok {"sent":12}
```

<a id="tp"></a>

### `tp` *(since 0.5)*

Moves a player

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `player` *(required)* | whole number |  |
| `to` *(required)* | text | `x:y:z` |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number |  |
| `moved` | true or false | False: the game refused the place |

**Errors:** [`bad_args`](#errors), [`not_found`](#errors)

#### Example

```
ScriptCommand AB k3f9.35 tp player=1001 to=12000:-4500:400
[AB] k3f9.35 ok {"player":1001,"moved":true}
```

<a id="hurt"></a>

### `hurt` *(since 0.21)*

Takes health from a player

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `player` *(required)* | whole number |  |
| `damage` *(required)* | number<br>above 0 | Exactly this much. Armor doesn't count |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number |  |
| `health` | number | What is left |
| `killed` | true or false |  |

**Errors:** [`bad_args`](#errors), [`not_found`](#errors), [`dead`](#errors)

#### Example

```
ScriptCommand AB k3f9.36 hurt player=1001 damage=20
[AB] k3f9.36 ok {"player":1001,"health":300,"killed":false}
```

<a id="buff"></a>

### `buff` *(since 0.5)*

Adds or removes a buff

#### Arguments

Needs `add` or `remove`.

| Argument | Type | Meaning |
| --- | --- | --- |
| `player` *(required)* | whole number |  |
| `add` | text | Path of the buff class to add |
| `remove` | text | Path of the buff class to remove |

#### Answer with add

| Name | Type | Meaning |
| --- | --- | --- |
| `added` | anything |  |

#### Answer with remove

| Name | Type | Meaning |
| --- | --- | --- |
| `removed` | anything |  |

**Errors:** [`bad_args`](#errors), [`not_found`](#errors), [`bad_class`](#errors)

#### Example

```
ScriptCommand AB k3f9.37 buff player=1001 remove=/Game/Extinction/CoreBlueprints/Buffs/Buff_CryoCooldown.Buff_CryoCooldown_C
[AB] k3f9.37 ok {"removed":true}
```

<a id="cheat"></a>

### `cheat` *(since 0.5)*

Runs a console command as an admin who is online

A new server refuses this command (0.23). Allow it with `config deny=none`. Commands about "me" are about that player.

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `as` *(required)* | whole number | Number of the player. They must be an admin |
| `cmd` *(required)* | text | The command as they would type it |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `sent` | `true` |  |

**Errors:** [`bad_args`](#errors), [`not_found`](#errors), [`denied`](#errors)

#### Example

```
ScriptCommand AB k3f9.38 cheat as=1001 cmd=cheat%20SetTimeOfDay%2012:00
[AB] k3f9.38 ok {"sent":true}
```

<a id="engram"></a>

### `engram` *(since 0.36)*

Tells which engrams a player has, unlocks more or takes them away, and hides engrams for everybody

Without `give` it only tells. The game saves the player at each engram it unlocks, so send a few at a time.

`drop` takes engrams away, and the list leaves them out at once, but the player can use them until they have a new body, after a death. Whether a new login does it too hasn't been seen yet. Their points don't come back.

`hide` and `show` are about the whole server, at once and until it restarts. Who has a hidden engram keeps it and can still make it. The first of them replaces the lines `OverrideNamedEngramEntries` of Game.ini until the restart, so send what is hidden there as well. The engrams of other mods aren't known. A list that changes nothing, or has only unknown names, isn't told to the players.

A long list goes in several lines: `show=all set=a1 more=1 hide=..`, `set=a1 more=1 hide=..`, `set=a1 hide=..`. It counts with the last one.

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `player` | whole number | Number of a player who is online. Needed, except with `hide`, `show` and `hidden` |
| `from` | whole number<br>0 or more, default `0` | Where in the list to start |
| `give` | text | Classes of items to unlock, with commas between them |
| `force` | `0` \| `1`<br>default `0` | 1 with `give`: whatever the level, the points and the engrams before it. The points are taken all the same, below zero too |
| `quiet` | `0` \| `1`<br>default `0` | 1 with `give`: no message on the player's screen |
| `drop` | text | Classes of items whose engrams the player loses, with commas between them. They can use them until they have a new body<br>*(since 0.38)* |
| `hide` | text | Engrams nobody can learn any more, with commas between them: `Campfire` for `EngramEntry_Campfire_C`. With over 700 hidden, players who are online see a change at their next login only<br>*(since 0.37)* |
| `show` | text | Engrams to show again, or `all`. Done before `hide`<br>*(since 0.37)* |
| `more` | `0` \| `1`<br>default `0` | 1 with `hide` or `show`: more lines follow, and nothing changes before the last one. Needs `set`<br>*(since 0.37)* |
| `set` | text | A word of your own that all lines of one list share; the first of them has `show=all`. A line whose beginning the mod doesn't have is refused<br>*(since 0.37)* |
| `hidden` | `1` | Tells which ones were hidden this way<br>*(since 0.37)* |
| `item` | text | With `hidden`: class path of what an engram makes, to ask whether the game hides that one now<br>*(since 0.37)* |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number |  |
| `all` | whole number | How many engrams the player has |
| `from` | whole number | Where this part of the list starts |
| `has` | list of text | Class names of items, 200 at most. Ask again with `from` for the rest |

#### Answer with give

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number |  |
| `done` | list of text | Class names that are new to the player |
| `had` | list of text | Class names the player had already |
| `refused` | list of text | Class names the game refused, and what isn't an item class, as it was sent |

#### Answer with drop *(since 0.38)*

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number |  |
| `taken` | list of text | Class names taken away |
| `without` | list of text | Class names the player didn't have |
| `refused` | list of text | What isn't an item class, as it was sent |
| `left` | whole number | How many engrams the player keeps |

#### Answer with hide or show *(since 0.37)*

| Name | Type | Meaning |
| --- | --- | --- |
| `hidden` | whole number | How many are hidden now |
| `unknown` | list of text | Names the mod doesn't know |

#### Answer with hidden *(since 0.37)*

| Name | Type | Meaning |
| --- | --- | --- |
| `hidden` | list of text |  |
| `used` | true or false | The list of Game.ini was replaced since the server started. Without it that one still counts |
| `item` *(not always)* | true or false | With `item`: the game hides this one now, whoever asked for it |

**Errors:** [`bad_args`](#errors), [`not_found`](#errors), [`no_data`](#errors), [`no_set`](#errors), [`bad_class`](#errors)

#### Examples

```
ScriptCommand AB k3f9.75 engram player=1001
[AB] k3f9.75 ok {"player":1001,"all":1,"from":0,"has":["PrimalItemStructure_Campfire_C"]}
```

```
ScriptCommand AB k3f9.76 engram player=1001 give=/Game/PrimalEarth/CoreBlueprints/Items/Structures/Misc/PrimalItemStructure_Campfire.PrimalItemStructure_Campfire_C
[AB] k3f9.76 ok {"player":1001,"done":["PrimalItemStructure_Campfire_C"],"had":[],"refused":[]}
```

```
ScriptCommand AB k3f9.78 engram hide=Campfire,StandingTorch
[AB] k3f9.78 ok {"hidden":2,"unknown":[]}
```

```
ScriptCommand AB k3f9.80 engram player=1001 drop=/Game/PrimalEarth/CoreBlueprints/Items/Structures/Misc/PrimalItemStructure_Campfire.PrimalItemStructure_Campfire_C
[AB] k3f9.80 ok {"player":1001,"taken":["PrimalItemStructure_Campfire_C"],"without":[],"refused":[],"left":41}
```

#### Example answers

```
[AB] k3f9.79 ok {"hidden":["Campfire","StandingTorch"],"used":true}
```

<a id="char"></a>

### `char` *(since 0.37)*

Tells and changes a player's level, points, experience and what they have of each stat

Without a value it only tells. Every value is the one it shall be, so sending it again changes nothing more. The player has to be online and alive.

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `player` *(required)* | whole number |  |
| `extra` | whole number<br>0 or more | Levels above 1 |
| `points` | text | Points of all 12 stats, with commas between them, in the order of [Stats](#stats). Health and the like keep their number. They stay after a death, but a stat put on 0 comes back with its old points, and with fewer `extra` levels than stats that have points only the living body has them |
| `xp` | number<br>0 or more | Experience |
| `epoints` | whole number | Free engram points |
| `hexagons` | whole number<br>0 or more | Their hexagons |
| `now` | text | What they have now, at most the maximum: `<stat>:<number>` with commas between them, `0:200,4:90` for 200 health and 90 food |

#### Answer *(since 0.37)*

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number |  |
| `level` | whole number |  |
| `extra` | whole number | Levels above 1 |
| `spend` | whole number | Levels they can still give to a stat |
| `xp` | number | Experience |
| `hexagons` | whole number | Their hexagons |
| `craft` | true or false | True: `statpoints` holds their points in crafting, and `points` is refused |
| `points` | list of 12 numbers | Points per stat, in the order of [Stats](#stats) |
| `now` | list of 12 numbers | What they have now |
| `max` | list of 12 numbers | The most of each stat |
| `per` | list of 12 numbers | What one more point adds |

**Errors:** [`bad_args`](#errors), [`not_found`](#errors)

#### Examples

```
ScriptCommand AB k3f9.79 char player=1001
```

```
ScriptCommand AB k3f9.80 char player=1001 extra=60 points=30,10,0,0,0,0,0,20,0,0,0,0 now=0:400
[AB] k3f9.80 ok {"player":1001,"level":61,"extra":60,"spend":0,"xp":51200,"hexagons":1500,"craft":false,"points":[30,10,0,0,0,0,0,20,0,0,0,0],"now":[400,200,0,100,100,100,0,100,0,0,0,0],"max":[400,200,200,100,100,100,0,300,0,0,0,0],"per":[10,10,0,20,10,10,0,10,0.05,0.015,2,0.1]}
```

<a id="statpoints"></a>

### `statpoints` *(since 0.32)*

Moves a player's level points into crafting, and back

Without `to` and `back` it only tells. Health keeps its number, so it heals nobody. A death undoes it. The world save remembers where the points were.

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `player` *(required)* | whole number |  |
| `to` | `craft` | Moves all points into crafting skill |
| `back` | `0` \| `1` | 1 brings them back to where they were |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number |  |
| `on` | true or false | True: they are in crafting now |
| `moved` | whole number | How many |
| `points` | list of 12 numbers | Points per stat, in the order of [Stats](#stats) |
| `max` | list of 12 numbers | The most of each stat |
| `per` | list of 12 numbers | What one more point adds |

**Errors:** [`bad_args`](#errors), [`not_found`](#errors), [`too_many`](#errors)

#### Example

```
ScriptCommand AB k3f9.39 statpoints player=1001
[AB] k3f9.39 ok {"player":1001,"on":false,"moved":0,"points":[20,5,0,0,0,0,0,30,10,0,0,0],"max":[300,150,200,100,100,100,0,400,0.5,0,0,0],"per":[10,10,0,20,10,10,0,10,0.05,0.015,2,0.1]}
```

### Follow what happens

| Command | What it does |
| --- | --- |
| [`track`](#track) | Follows what players do |
| [`watch`](#watch) | Follows dinos or structures |
| [`unwatch`](#unwatch) | Ends a watch |
| [`zone`](#zone) | Watches who enters and leaves an area |

<a id="track"></a>

### `track` *(since 0.10)*

Follows what players do

There is one at a time; a new one replaces it. Many events go to the log without it: see `log` in the answer. The settings and `log` are kept in the world save; `on` is gone after a restart.

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `on` | text | Events to follow, with commas between them, or `all`: `death` `kill` `ko` `hit` `pvp_hit` `respawn` `combat_start` `combat_end` `enemy_near` `enemy_base` `suspect` `session` `afk` `tame_death` (0.29) `tame_owner` (0.31). `death,kill` without it |
| `off` | `0` \| `1` | 1 ends it |
| `set` | `0` \| `1` | 1 only changes the settings below<br>*(since 0.11)* |
| `log` | text | Events that always go to the log, as `ev *`, followed or not. `none` for none<br>*(since 0.11)* |
| `save` | `0` \| `1` | 1 saves the counters now. The mod does so every minute<br>*(since 0.11)* |
| `afk` | number<br>default `180` | Seconds without doing anything until a player is away<br>*(since 0.11)* |
| `radius` | number<br>default `12000` | How far `enemy_near` and `enemy_base` look<br>*(since 0.11)* |
| `hist_every` | number<br>default `10` | Seconds between two rows of `history`<br>*(since 0.11)* |
| `combat` | number<br>default `60` | Seconds without a hit that end a fight<br>*(since 0.11)* |
| `tp_dist` | number<br>default `20000` | Distance in one look (3 s) that counts as a teleport<br>*(since 0.11)* |
| `foot_speed` | number<br>default `2000` | Speed on foot that is too fast<br>*(since 0.11)* |
| `near_every` | number<br>default `15` | Seconds between two counts of structures<br>*(since 0.11)* |
| `near_cap` | number<br>default `500` | Most structures to count<br>*(since 0.12)* |
| `records` | `0` \| `1`<br>default `1` | 0 keeps nothing about players: no counters, no `history`, no names, no places of death, and the rows of `events` stay empty while their numbers go on. What was kept before stays until `forget`<br>*(since 0.34)* |
| `forget` | `0` \| `1` | 1 takes away for good what was kept about all players. The numbers of the events go on<br>*(since 0.34)* |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `sub` | text | These events carry it: `[AB] ev <sub> ...` |
| `on` | text |  |
| `log` | text | The events that always go to the log |
| `cfg` | object: name to number | All settings |

#### Answer with off=1

| Name | Type | Meaning |
| --- | --- | --- |
| `tracking` | true or false |  |

#### Examples

```
ScriptCommand AB k3f9.40 track on=death,kill,session
[AB] k3f9.40 ok {"sub":"k3f9.40","on":"death,kill,session","log":"death,kill,ko,pvp_hit,combat_start,combat_end,enemy_near,enemy_base,suspect,session,tame_owner","cfg":{"afk":180,"radius":12000,"hist_every":10,"combat":60,"tp_dist":20000,"foot_speed":2000,"near_every":15,"near_cap":500,"records":1}}
```

```
ScriptCommand AB k3f9.41 track off=1
[AB] k3f9.41 ok {"tracking":false}
```

<a id="watch"></a>

### `watch` *(since 0.8)*

Follows dinos or structures

Without a place it is for structures only, with `damaged` and `broken`. What is watched again moves to the new watch. All are gone after a server restart: when `boot` comes, send yours again.

#### Arguments

Needs `id` or `tag` or `r` or `team` or `all`.

| Argument | Type | Meaning |
| --- | --- | --- |
| `id` | text | One by its id |
| `tag` | text | All that were given this tag. Tags are gone after a server restart |
| `class` | text | Only this class: its exact name, like `Raptor_Character_BP_C` |
| `x` | number | Middle of a circle |
| `y` | number |  |
| `r` | number<br>0 or more | Radius of the circle. Height doesn't count |
| `z` | number | With `x`, `y` and `r`: only within 10,000 above or below. **Give it when you can:** the search is much faster then<br>*(since 0.26)* |
| `team` | whole number | Only this tribe's. Without `id`, `tag` or place: everything it owns (0.29) |
| `all` | `0` \| `1` | 1: everything of everybody<br>*(since 0.29)* |
| `kind` | `dino` \| `structure`<br>default `dino` |  |
| `on` | text<br>default `death,destroyed` | Events to follow, with commas between them: `death` `damage` `destroyed`, and for structures `broken` (0.27) and `damaged` (0.29) |
| `every` | number<br>1 to 60, default `5` | For `damaged`: hits within this many seconds come as one event<br>*(since 0.29)* |
| `renew` | number<br>60 or more, default `300` | With `team` or `all`: seconds between two looks for new structures<br>*(since 0.29)* |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `sub` | text | These events carry it: `[AB] ev <sub> ...` |
| `on` | text |  |
| `ids` | list of text | What is being watched |

#### Answer without a place *(since 0.29)*

| Name | Type | Meaning |
| --- | --- | --- |
| `sub` | text |  |
| `on` | text |  |
| `ids` | list of text | Empty |
| `pending` | `true` | The event `watching` comes when all are found |
| `replaced` *(not always)* | text | The one it takes the place of |

**Errors:** [`bad_args`](#errors)

#### Examples

```
ScriptCommand AB k3f9.42 watch id=284719443_120945512 on=death
[AB] k3f9.42 ok {"sub":"k3f9.42","on":"death","ids":["284719443_120945512"]}
```

```
ScriptCommand AB k3f9.43 watch kind=structure team=1300000001 on=damaged,broken
[AB] k3f9.43 ok {"sub":"k3f9.43","on":"damaged,broken","ids":[],"pending":true}
```

<a id="unwatch"></a>

### `unwatch` *(since 0.8)*

Ends a watch

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `sub` *(required)* | text | `sub` from the answer of `watch` |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `sub` | text |  |
| `removed` | whole number | How much it still watched |

**Errors:** [`bad_args`](#errors)

#### Example

```
ScriptCommand AB k3f9.44 unwatch sub=k3f9.42
[AB] k3f9.44 ok {"sub":"k3f9.42","removed":1}
```

<a id="zone"></a>

### `zone` *(since 0.29)*

Watches who enters and leaves an area

There can be 20 zones. The rules work a few seconds late: a wall can stand for about 2 to 4 seconds. Building materials aren't given back. Zones are gone after a server restart.

#### Arguments

Needs `name` or `list` or `off`.

| Argument | Type | Meaning |
| --- | --- | --- |
| `name` | text | Name of the zone. The same name replaces it |
| `x` | number | Middle of a circle |
| `y` | number |  |
| `r` | number<br>above 0 | Its radius |
| `poly` | text | Or 3 to 32 corners: `x:y;x:y;x:y` |
| `z` | number | With `h`: only between `h` below and above this height |
| `h` | number<br>above 0 |  |
| `every` | number<br>0.2 to 60, default `0.5` | Seconds between two looks |
| `rules` | text | `nobuild` takes away what players build inside, `nowild` all wild dinos. With a comma between them for both |
| `free` | text | Tribes that may build, with commas between them |
| `list` | `0` \| `1` | 1 lists all zones |
| `off` | text | Ends this zone. `*` for all |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `sub` | text | The zone's events carry it |
| `name` | text |  |
| `inside` | list of whole number | Players who are in it now |

#### Answer with list=1

| Name | Type | Meaning |
| --- | --- | --- |
| `zones` | list of object |  |
| `zones[].name` | text |  |
| `zones[].sub` | text |  |
| `zones[].inside` | list of whole number |  |
| `zones[].rules` | list of text |  |
| `zones[].built` | whole number | Structures taken away |
| `zones[].wild` | whole number | Dinos taken away |

#### Answer with off

| Name | Type | Meaning |
| --- | --- | --- |
| `off` | whole number | How many ended |

**Errors:** [`bad_args`](#errors), [`limit`](#errors)

#### Examples

```
ScriptCommand AB k3f9.45 zone name=arena x=12000 y=-4500 r=3000 rules=nobuild
[AB] k3f9.45 ok {"sub":"k3f9.45","name":"arena","inside":[1001]}
```

```
ScriptCommand AB k3f9.46 zone off=arena
[AB] k3f9.46 ok {"off":1}
```

### Records

| Command | What it does |
| --- | --- |
| [`events`](#events) | Reads the events kept in the world save |
| [`stats`](#stats) | Reads or clears the counters, also of players who are offline |
| [`history`](#history) | Reads where players have been |
| [`deathcache`](#deathcache) | Tells what is left where a player died |

<a id="events"></a>

### `events` *(since 0.24)*

Reads the events kept in the world save

Logins, kills, deaths and more since the world began, also from when your program wasn't running. The oldest go when the list is full.

A row is `number,time,who,tribe,info,pos,amount,extra`. `who` and `tribe` are rows of the table `who`. `info`, `pos` and `extra` hold several numbers each; `evstore.py` in arkparse unpacks them. The lowest part of `info` is the kind: 1 boot, 2 login, 3 logout, 4 kill, 5 death, 6 knock-out, 7 damage.

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `since` | whole number<br>0 or more, default `0` | Only those after this number. `next` of the answer before |
| `limit` | whole number<br>1 to 1000, default `200` |  |
| `who` | whole number<br>0 or more | Rows of the table `who` you have already |
| `names` | whole number<br>0 or more | Rows of the table `names` you have already |
| `cap` | whole number<br>1000 to 200000 | How many to keep. Works only while the list isn't full |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `seq` | whole number | Number of the last event |
| `oldest` | whole number | Number of the oldest that is still there |
| `next` | whole number | Send it as `since` for the next page |
| `cap` | whole number |  |
| `boots` | text | Starts of the server: `seq@boot;seq@boot;` |
| `meta` *(not always)* | whole number | Goes up when the players were forgotten or `records` was set. Another number than before: read `who` again from 0<br>*(since 0.34)* |
| `who_n` | whole number | Rows in the table `who` |
| `names_n` | whole number | Rows in the table `names` |
| `rows` | list of text | The events, packed. See below |
| `who` | list of anything | New rows: number, key, name, account, tribe (a row of the same table) |
| `names` | list of anything | New rows: number and name of a class |

**Errors:** [`bad_args`](#errors)

#### Example

```
ScriptCommand AB k3f9.47 events since=5118
[AB] k3f9.47 ok {"seq":5120,"oldest":1,"next":5120,"cap":50000,"boots":"1@461507122;","who_n":3,"names_n":1,"rows":["5120,1798526889,1,2,2050,536887296,0,1073741824"],"who":[],"names":[]}
```

<a id="stats"></a>

### `stats` *(since 0.11)*

Reads or clears the counters, also of players who are offline

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `who` | text | Only this one: `p` and a player's number, or `t` and a tribe's |
| `reset` | `0` \| `1` | 1 clears them: of `who`, or **all** |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `stats` | object: name to number | `p1001\|kills` and its number. See [Counters](#counters) |
| `names` | object: name to anything | Per key: `name`, `tribe` and `team` |

#### Answer with reset=1

| Name | Type | Meaning |
| --- | --- | --- |
| `reset` | whole number | How many counters went |

#### Example

```
ScriptCommand AB k3f9.48 stats who=p1001
[AB] k3f9.48 ok {"stats":{"p1001|kills":3,"p1001|deaths":1},"names":{"p1001":{"name":"Ann","tribe":"Pack","team":1300000001}}}
```

<a id="history"></a>

### `history` *(since 0.11)*

Reads where players have been

One row every 10 seconds per player, unless `track hist_every=` says otherwise. The last 20,000 are kept.

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `player` | whole number | Only this player |
| `since` | whole number<br>0 or more, default `0` | Only rows after this number |
| `limit` | whole number<br>1 to 1000, default `300` |  |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `seq` | whole number | Number of the last row |
| `oldest` | whole number | Number of the oldest that is still there |
| `next` | whole number | Send it as `since` for the next page |
| `rows` | list of text | `number,player,time,x,y,z,flags`. Flags: `r` riding, `a` away, `c` in a fight, `s` first one of a new body |

#### Example

```
ScriptCommand AB k3f9.49 history player=1001 since=880
[AB] k3f9.49 ok {"seq":882,"oldest":1,"next":882,"rows":["881,1001,1798526879,12050,-4420,331,","882,1001,1798526889,12100,-4400,330,r"]}
```

<a id="deathcache"></a>

### `deathcache` *(since 0.14)*

Tells what is left where a player died

To give the items back, use `bag`.

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `player` *(required)* | whole number |  |
| `r` | number<br>0 or more, default `1500` | How far to look around each place |
| `last` | whole number<br>1 to 10, default `5` | How many deaths |

#### Answer

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number |  |
| `deaths` | list of object | The newest first |
| `deaths[].ts` | number | In unix time |
| `deaths[].pos` | list of 3 numbers |  |
| `deaths[].bodies` | list of object |  |
| `deaths[].bodies[].name` | text |  |
| `deaths[].bodies[].team` | whole number |  |
| `deaths[].bodies[].items` | whole number |  |
| `deaths[].bodies[].pos` | list of 3 numbers |  |
| `deaths[].caches` | list of object |  |
| `deaths[].caches[].kind` | `dropped` \| `cache` |  |
| `deaths[].caches[].class` | text |  |
| `deaths[].caches[].pos` | list of 3 numbers |  |
| `deaths[].caches[].id` *(not always)* | text | Only of a `cache`, like the next two |
| `deaths[].caches[].team` *(not always)* | whole number |  |
| `deaths[].caches[].items` *(not always)* | whole number |  |
| `deaths[].structures` | whole number | Structures around it |
| `deaths[].structures_capped` | true or false | True when it stopped counting |
| `deaths[].tribes` | list of whole number | The tribes they belong to |

**Errors:** [`bad_args`](#errors)

#### Example

```
ScriptCommand AB k3f9.50 deathcache player=1001 last=1
[AB] k3f9.50 ok {"player":1001,"deaths":[{"ts":1798526000,"pos":[11800,-4700,300],"bodies":[{"name":"Ann","team":1300000001,"items":42,"pos":[11800,-4700,300]}],"caches":[],"structures":0,"structures_capped":false,"tribes":[]}]}
```

### Loot

| Command | What it does |
| --- | --- |
| [`loot`](#loot) | Changes loot without a restart |

<a id="loot"></a>

### `loot` *(since 0.33)*

Changes loot without a restart

What a dino drops, what new supply crates hold, and how often a dino leaves a bag. After a server restart all is the game's own again. Crates that stand there keep what they have.

From 0.38 also what is in the loot crates that hexagons buy. `begin` then names their shared sets, such as `/Game/Genesis/CoreBlueprints/LootSets/LootItemSets_LootCrate_lvl1`. How many sets come out stands in the crate itself, so `sets` does nothing there. It counts for every crate opened from then on.

A table takes several lines: `begin`, `items` and `add` as often as needed, then `commit`. Nothing changes before `commit`, and only when its numbers are right; else the error is `incomplete`.

**Items:** `folder/:Name,Name;folder/:Name`. `~` stands for `/Game/PrimalEarth/CoreBlueprints`. They are counted from 1 in the order you send them.

**Sets and entries**, with `;` between them. A set comes before its entries.

| Piece | Written as |
| --- | --- |
| Set | `S` and `weight:fewest:most:power:norepeat` |
| Entry | `weight:fewest:most:worst:best:power:blueprint:chance:items` |
| Entry with more | `weight:fewest:most:worst:best:power:blueprint:chance:quantitypower:lowest:least:flags:items` |
| Rest of a long entry | `+` and more items of the entry before it |

In an entry, `fewest` and `most` are quantities, `worst` and `best` qualities, `blueprint` is 0 or 1, `chance` is 0 to 1. `items` are numbers, `3` or `3-7`, each with its weight if it isn't 1: `3*0.5`. `lowest` is the lowest random quality and `least` the quality it must reach. `flags` are any of `s` (the quantity goes into one item), `g` (can't be ground down) and `i` (the server's quantity setting doesn't count).

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `begin` | text | Starts a table: path of the supply crate, of a dino's drop inventory or, from 0.38, of the shared sets of a hexagon crate (`LootItemSets_...`), without `_C` |
| `sets` | text | With `begin`: `fewest:most:power:norepeat`, how many sets a crate gets |
| `items` | text | The table's items. See above |
| `add` | text | Its sets and entries. See above |
| `commit` | text | Ends the table and puts it to work: the same path as `begin` |
| `n` | text | With `commit`: `items:sets:entries`, how many of each you sent |
| `mark` | text | With `commit`: a text of your own to know the table by |
| `chance` | text | Path of a dino class |
| `value` | number<br>0 to 1 | With `chance`: how often it leaves a bag |
| `reset` | text | Path of a table or a dino class, or `all`: the game's own again |

#### Answer without anything

| Name | Type | Meaning |
| --- | --- | --- |
| `tables` | list of object | The tables that are changed now |
| `tables[].class` | text |  |
| `tables[].mark` | text |  |
| `tables[].crate` | true or false | True for a supply crate, false for a dino's drops |
| `chances` | list of object |  |
| `chances[].class` | text |  |
| `chances[].value` | number |  |
| `chances[].was` | number | The game's own |
| `filled` | whole number | Crates that got one of these tables since the start |

#### Answer with begin

| Name | Type | Meaning |
| --- | --- | --- |
| `crate` | true or false | True for a supply crate |
| `way` *(not always)* | `1` \| `2` | How the class was found: 1 by the game's own search, 2 loaded by its path<br>*(since 0.39)* |

#### Answer with items

| Name | Type | Meaning |
| --- | --- | --- |
| `items` | whole number | Items so far |
| `late` *(not always)* | whole number | How many of this line were only found by loading them by their path<br>*(since 0.39)* |

#### Answer with add

| Name | Type | Meaning |
| --- | --- | --- |
| `pieces` | whole number | Sets and entries so far |

#### Answer with commit

| Name | Type | Meaning |
| --- | --- | --- |
| `class` | text |  |
| `mark` | text |  |

#### Answer with chance

| Name | Type | Meaning |
| --- | --- | --- |
| `class` | text |  |
| `value` | number |  |
| `was` | number | The game's own |

#### Answer with reset

| Name | Type | Meaning |
| --- | --- | --- |
| `reset` | whole number | How many |

**Errors:** [`bad_args`](#errors), [`bad_class`](#errors), [`no_table`](#errors), [`incomplete`](#errors)

#### Examples

```
ScriptCommand AB k3f9.51 loot begin=/Game/PrimalEarth/CoreBlueprints/Inventories/DinoDropInventoryComponent_Raptor sets=1:1:1:0
[AB] k3f9.51 ok {"crate":false}
```

```
ScriptCommand AB k3f9.52 loot items=~/Resources/:PrimalItemResource_MetalIngot,PrimalItemResource_Wood
[AB] k3f9.52 ok {"items":2}
```

```
ScriptCommand AB k3f9.53 loot add=S1:1:1:1:0;1:10:50:0:0:1:0:1:1,2*0.5
[AB] k3f9.53 ok {"pieces":2}
```

```
ScriptCommand AB k3f9.54 loot commit=/Game/PrimalEarth/CoreBlueprints/Inventories/DinoDropInventoryComponent_Raptor n=2:1:1 mark=v1
[AB] k3f9.54 ok {"class":"DinoDropInventoryComponent_Raptor_C","mark":"v1"}
```

```
ScriptCommand AB k3f9.55 loot chance=/Game/PrimalEarth/Dinos/Raptor/Raptor_Character_BP value=0.5
[AB] k3f9.55 ok {"class":"Raptor_Character_BP_C","value":0.5,"was":1}
```

```
ScriptCommand AB k3f9.56 loot reset=all
[AB] k3f9.56 ok {"reset":2}
```

```
ScriptCommand AB k3f9.57 loot
[AB] k3f9.57 ok {"tables":[],"chances":[],"filled":0}
```

## Events

### From track, or always in the log

| Event | When it comes |
| --- | --- |
| [`session`](#event-ev-session) | A player logs in or out |
| [`death`](#event-ev-death) | A player died |
| [`kill`](#event-ev-kill) | A player, or a tribe's tame, killed something |
| [`ko`](#event-ev-ko) | A player was knocked out |
| [`hit`](#event-ev-hit) | A player took damage from anything |
| [`pvp_hit`](#event-ev-pvp-hit) | A player hit another player |
| [`combat_start`](#event-ev-combat-start) | A player is in a fight with another tribe |
| [`combat_end`](#event-ev-combat-end) | The fight is over |
| [`enemy_near`](#event-ev-enemy-near) | Players of another tribe came near a player |
| [`enemy_base`](#event-ev-enemy-base) | A player came near structures of another tribe |
| [`suspect`](#event-ev-suspect) | A player did something that looks like cheating |
| [`respawn`](#event-ev-respawn) | A player has a new body |
| [`afk`](#event-ev-afk) | A player went away from the keyboard, or is back |
| [`tame_death`](#event-ev-tame-death) | A tamed dino died |
| [`tame_owner`](#event-ev-tame-owner) | A tamed dino belongs to another tribe now |

<a id="event-ev-session"></a>

### `session` *(since 0.11)*

A player logs in or out

| Name | Type | Meaning |
| --- | --- | --- |
| `ts` | whole number | When, in unix time |
| `n` | whole number | Its number in `events` |
| `player` | whole number |  |
| `event` | `login` \| `logout` |  |
| `name` *(not always)* | text | With `login` |
| `secs` *(not always)* | number | With `logout`: how long they were on |

```
[AB] ev * session {"ts":1798526889,"n":5118,"player":1001,"event":"login","name":"Ann"}
```

<a id="event-ev-death"></a>

### `death` *(since 0.10)*

A player died

Whoever hit the player last gets the kill for 30 seconds, also when the player then falls or drowns (0.31).

| Name | Type | Meaning |
| --- | --- | --- |
| `ts` | whole number | When, in unix time |
| `n` | whole number | Its number in `events` |
| `player` | whole number |  |
| `name` | text |  |
| `pos` | list of 3 numbers |  |
| `day` | whole number | Day in the game |
| `time` | text | Time in the game |
| `cause` | `player` \| `self` \| `tame` \| `wild` \| `structure` \| `env` | As `kind` of `killer` |
| `friendly` | true or false | By their own tribe |
| `life` | number | Seconds they had lived |
| `killer` | [Source](#shape-source) |  |
| `how` *(not always)* | text | `fall`, `drown`, `starve`, `thirst`, `cold` or `heat`, when it was one of them<br>*(since 0.31)* |
| `after` *(not always)* | number | Seconds since the last hit, when the attacker gets it for a hit before the fall, the cold and so on<br>*(since 0.31)* |
| `rider` *(not always)* | whole number | Player on the tame that did it |

```
[AB] ev * death {"ts":1798526889,"n":5119,"player":1001,"name":"Ann","pos":[11800,-4700,300],"day":163,"time":"Day 163, 17:03:37","cause":"wild","friendly":false,"life":5400,"killer":{"kind":"wild","dino":"120334_99812","class":"Rex_Character_BP_C","tribe":0}}
```

<a id="event-ev-kill"></a>

### `kill` *(since 0.10)*

A player, or a tribe's tame, killed something

| Name | Type | Meaning |
| --- | --- | --- |
| `ts` | whole number | When, in unix time |
| `n` | whole number | Its number in `events` |
| `player` *(not always)* | whole number | The player who did it |
| `tribe` *(not always)* | whole number | Or the tribe whose tame did it |
| `by` *(not always)* | [Source](#shape-source) | With `tribe`: the tame |
| `rider` *(not always)* | whole number | With `tribe`: the player on it |
| `victim` | [Victim](#shape-victim) |  |
| `friendly` | true or false | Of their own tribe |
| `day` | whole number |  |
| `time` | text |  |

```
[AB] ev * kill {"ts":1798526889,"n":5120,"player":1001,"victim":{"id":"120334_99812","class":"Rex_Character_BP_C","team":0,"level":95,"pos":[11900,-4600,310]},"friendly":false,"day":163,"time":"Day 163, 17:03:37"}
```

<a id="event-ev-ko"></a>

### `ko` *(since 0.11)*

A player was knocked out

| Name | Type | Meaning |
| --- | --- | --- |
| `ts` | whole number | When, in unix time |
| `n` | whole number | Its number in `events` |
| `player` | whole number |  |
| `pos` | list of 3 numbers |  |
| `day` | whole number |  |
| `time` | text |  |
| `by` | [Source](#shape-source) |  |
| `how` *(not always)* | text | `fall`, `drown`, `starve`, `thirst`, `cold` or `heat`, when it was one of them<br>*(since 0.31)* |
| `after` *(not always)* | number | Seconds since the last hit, when the attacker gets it for a hit before the fall, the cold and so on<br>*(since 0.31)* |

```
[AB] ev * ko {"ts":1798526889,"n":5121,"player":1001,"pos":[11800,-4700,300],"day":163,"time":"Day 163, 17:03:37","by":{"kind":"player","player":1002,"tribe":1300000002}}
```

<a id="event-ev-hit"></a>

### `hit` *(since 0.11)*

A player took damage from anything

This can be a lot of lines.

| Name | Type | Meaning |
| --- | --- | --- |
| `ts` | whole number | When, in unix time |
| `player` | whole number |  |
| `amount` | number |  |
| `dtype` | text | Class of the damage type |
| `cause` | `player` \| `self` \| `tame` \| `wild` \| `structure` \| `env` |  |
| `friendly` | true or false |  |
| `by` | [Source](#shape-source) |  |

```
[AB] ev k3f9.40 hit {"ts":1798526889,"player":1001,"amount":34.5,"dtype":"DmgType_Melee_Dino_C","cause":"wild","friendly":false,"by":{"kind":"wild","dino":"120334_99812","class":"Rex_Character_BP_C","tribe":0}}
```

<a id="event-ev-pvp-hit"></a>

### `pvp_hit` *(since 0.13)*

A player hit another player

Hits by a dino aren't among them.

| Name | Type | Meaning |
| --- | --- | --- |
| `ts` | whole number | When, in unix time |
| `n` | whole number | Number of the fight in `events` |
| `hits` | whole number | Hits in this fight so far |
| `sum` | whole number | Damage in this fight so far |
| `attacker` | whole number |  |
| `attacker_tribe` | whole number |  |
| `victim` | whole number |  |
| `victim_tribe` | whole number |  |
| `amount` | number |  |
| `health_left` | number |  |
| `weapon` | text | Item in the attacker's hand, or the class of what hit |
| `dtype` | text | Class of the damage type |
| `friendly` | true or false | Of the same tribe |
| `dist` | number or null | Distance between them |
| `pos` | list of 3 numbers |  |

```
[AB] ev * pvp_hit {"ts":1798526889,"n":5122,"hits":2,"sum":71,"attacker":1002,"attacker_tribe":1300000002,"victim":1001,"victim_tribe":1300000001,"amount":35.5,"health_left":214,"weapon":"PrimalItem_WeaponBow_C","dtype":"DmgType_Projectile_C","friendly":false,"dist":1450,"pos":[11800,-4700,300]}
```

<a id="event-ev-combat-start"></a>

### `combat_start` *(since 0.11)*

A player is in a fight with another tribe

| Name | Type | Meaning |
| --- | --- | --- |
| `ts` | whole number | When, in unix time |
| `player` | whole number |  |
| `vs` | text | Who against |

```
[AB] ev * combat_start {"ts":1798526889,"player":1001,"vs":"p1002"}
```

<a id="event-ev-combat-end"></a>

### `combat_end` *(since 0.11)*

The fight is over

It ends after 60 seconds without a hit (`track combat=`).

| Name | Type | Meaning |
| --- | --- | --- |
| `ts` | whole number | When, in unix time |
| `player` | whole number |  |
| `secs` | number | How long it was |
| `dealt` | number |  |
| `taken` | number |  |
| `vs` | text | Who against |

```
[AB] ev * combat_end {"ts":1798526989,"player":1001,"secs":40,"dealt":120,"taken":71,"vs":"p1002"}
```

<a id="event-ev-enemy-near"></a>

### `enemy_near` *(since 0.11)*

Players of another tribe came near a player

Comes when the first is near, and again only after all were gone.

| Name | Type | Meaning |
| --- | --- | --- |
| `ts` | whole number | When, in unix time |
| `player` | whole number |  |
| `enemies` | whole number | How many |
| `who` | list of text | `p` and their number |
| `pos` | list of 3 numbers |  |

```
[AB] ev * enemy_near {"ts":1798526889,"player":1001,"enemies":1,"who":["p1002"],"pos":[12100,-4400,330]}
```

<a id="event-ev-enemy-base"></a>

### `enemy_base` *(since 0.11)*

A player came near structures of another tribe

| Name | Type | Meaning |
| --- | --- | --- |
| `ts` | whole number | When, in unix time |
| `player` | whole number |  |
| `structures` | whole number |  |
| `capped` | true or false | True when it stopped counting |
| `tribes` | list of whole number |  |
| `pos` | list of 3 numbers |  |

```
[AB] ev * enemy_base {"ts":1798526889,"player":1001,"structures":212,"capped":false,"tribes":[1300000002],"pos":[30100,8800,900]}
```

<a id="event-ev-suspect"></a>

### `suspect` *(since 0.11)*

A player did something that looks like cheating

Not a proof. A lift, a glider or a moved player can look the same.

| Name | Type | Meaning |
| --- | --- | --- |
| `ts` | whole number | When, in unix time |
| `player` | whole number |  |
| `reason` | `teleport` \| `speed` \| `fly` \| `noclip` \| `god` |  |
| `admin` | true or false | Admins may |
| `dist` *(not always)* | number | With `teleport` |
| `from` *(not always)* | list of 3 numbers | With `teleport` |
| `to` *(not always)* | list of 3 numbers | With `teleport` |
| `speed` *(not always)* | number | With `speed` |
| `pos` *(not always)* | list of 3 numbers |  |

```
[AB] ev * suspect {"ts":1798526889,"player":1001,"reason":"speed","admin":false,"speed":3100,"pos":[12100,-4400,330]}
```

<a id="event-ev-respawn"></a>

### `respawn` *(since 0.14)*

A player has a new body

Not at login.

| Name | Type | Meaning |
| --- | --- | --- |
| `ts` | whole number | When, in unix time |
| `player` | whole number |  |
| `pos` | list of 3 numbers |  |

```
[AB] ev k3f9.40 respawn {"ts":1798526950,"player":1001,"pos":[40100,9900,1200]}
```

<a id="event-ev-afk"></a>

### `afk` *(since 0.11)*

A player went away from the keyboard, or is back

| Name | Type | Meaning |
| --- | --- | --- |
| `ts` | whole number | When, in unix time |
| `player` | whole number |  |
| `afk` | true or false |  |

```
[AB] ev k3f9.40 afk {"ts":1798527069,"player":1001,"afk":true}
```

<a id="event-ev-tame-death"></a>

### `tame_death` *(since 0.29)*

A tamed dino died

Whatever killed it.

Everything of [Cause](#shape-cause), and:

| Name | Type | Meaning |
| --- | --- | --- |
| `ts` | whole number | When, in unix time |
| `id` | text |  |
| `class` | text |  |
| `name` | text |  |
| `level` | whole number |  |
| `pos` | list of 3 numbers |  |
| `team` | whole number |  |
| `tname` | text |  |

```
[AB] ev k3f9.40 tame_death {"ts":1798526889,"id":"284719443_120945512","class":"Raptor_Character_BP_C","name":"Rusty","level":86,"pos":[12000,-4500,320],"team":1300000001,"tname":"Pack","cause":"structure","player":null,"tribe":1300000002,"dino":false,"mount":"","weapon":"","causer":"StructureTurretBaseBP_C","dtype":"DmgType_Projectile_C"}
```

<a id="event-ev-tame-owner"></a>

### `tame_owner` *(since 0.31)*

A tamed dino belongs to another tribe now

2000000000 stands for unclaimed.

| Name | Type | Meaning |
| --- | --- | --- |
| `ts` | whole number | When, in unix time |
| `id` | text |  |
| `class` | text |  |
| `from` | whole number | Tribe before |
| `to` | whole number | Tribe now |

```
[AB] ev * tame_owner {"ts":1798526889,"id":"284719443_120945512","class":"Raptor_Character_BP_C","from":1300000001,"to":1300000002}
```

### From watch

| Event | When it comes |
| --- | --- |
| [`death`](#event-ev-death-watched) | A watched dino died |
| [`damage`](#event-ev-damage) | Something watched took damage |
| [`destroyed`](#event-ev-destroyed) | Something watched is gone, whatever the reason |
| [`broken`](#event-ev-broken) | Damage broke a watched structure |
| [`damaged`](#event-ev-damaged) | Watched structures were hit |
| [`watching`](#event-ev-watching) | All structures of a watch without a place are found |

<a id="event-ev-death-watched"></a>

### `death` *(since 0.8)*

A watched dino died

| Name | Type | Meaning |
| --- | --- | --- |
| `id` | text |  |

```
[AB] ev k3f9.42 death {"id":"284719443_120945512"}
```

<a id="event-ev-damage"></a>

### `damage` *(since 0.8)*

Something watched took damage

| Name | Type | Meaning |
| --- | --- | --- |
| `id` | text |  |
| `amount` | number | After armor and resistance |

```
[AB] ev k3f9.42 damage {"id":"284719443_120945512","amount":34.5}
```

<a id="event-ev-destroyed"></a>

### `destroyed` *(since 0.8)*

Something watched is gone, whatever the reason

| Name | Type | Meaning |
| --- | --- | --- |
| `id` | text |  |

```
[AB] ev k3f9.42 destroyed {"id":"s1823345"}
```

<a id="event-ev-broken"></a>

### `broken` *(since 0.27)*

Damage broke a watched structure

Not when it was taken away, picked up or demolished, or fell because its floor went.

Everything of [Cause](#shape-cause), and:

| Name | Type | Meaning |
| --- | --- | --- |
| `id` | text |  |
| `ts` | whole number | When, in unix time |
| `class` | text |  |
| `pos` | list of 3 numbers |  |
| `team` | whole number | Whose it was |

```
[AB] ev k3f9.43 broken {"id":"s1823345","ts":1798526889,"class":"StorageBox_Small_C","pos":[12000,-4500,320],"team":1300000001,"cause":"player","player":1002,"tribe":1300000002,"dino":false,"mount":"","weapon":"PrimalItem_WeaponRocketLauncher_C","causer":"ShooterProj_Rocket_C","dtype":"DmgType_Explosive_C"}
```

<a id="event-ev-damaged"></a>

### `damaged` *(since 0.29)*

Watched structures were hit

One event per attacker and structure for all hits within `every` seconds.

Everything of [Cause](#shape-cause), and:

| Name | Type | Meaning |
| --- | --- | --- |
| `id` | text |  |
| `ts` | whole number | When, in unix time |
| `class` | text |  |
| `pos` | list of 3 numbers |  |
| `team` | whole number | Whose it was |
| `first` | whole number | When the first hit came |
| `hits` | whole number |  |
| `amount` | number | Damage of all hits |
| `health` | number | What is left |
| `max_health` | number |  |

```
[AB] ev k3f9.43 damaged {"id":"s1823345","ts":1798526889,"class":"StorageBox_Small_C","pos":[12000,-4500,320],"team":1300000001,"cause":"player","player":1002,"tribe":1300000002,"dino":false,"mount":"","weapon":"PrimalItem_WeaponRocketLauncher_C","causer":"ShooterProj_Rocket_C","dtype":"DmgType_Explosive_C","first":1798526885,"hits":3,"amount":600,"health":400,"max_health":1000}
```

<a id="event-ev-watching"></a>

### `watching` *(since 0.29)*

All structures of a watch without a place are found

It comes again when the number changes.

| Name | Type | Meaning |
| --- | --- | --- |
| `n` | whole number | How many |

```
[AB] ev k3f9.43 watching {"n":4210}
```

### From zone

| Event | When it comes |
| --- | --- |
| [`enter`](#event-ev-enter) | A player came into a zone |
| [`leave`](#event-ev-leave) | A player left a zone |
| [`built`](#event-ev-built) | The rule `nobuild` took a structure away |

<a id="event-ev-enter"></a>

### `enter` *(since 0.29)*

A player came into a zone

| Name | Type | Meaning |
| --- | --- | --- |
| `ts` | whole number | When, in unix time |
| `zone` | text |  |
| `player` | whole number |  |
| `pos` | list of 3 numbers |  |

```
[AB] ev k3f9.45 enter {"ts":1798526889,"zone":"arena","player":1001,"pos":[12100,-4400,330]}
```

<a id="event-ev-leave"></a>

### `leave` *(since 0.29)*

A player left a zone

| Name | Type | Meaning |
| --- | --- | --- |
| `ts` | whole number | When, in unix time |
| `zone` | text |  |
| `player` | whole number |  |
| `pos` | list of 3 numbers |  |
| `why` | `moved` \| `died` \| `logout` |  |

```
[AB] ev k3f9.45 leave {"ts":1798526930,"zone":"arena","player":1001,"pos":[15800,-4400,330],"why":"moved"}
```

<a id="event-ev-built"></a>

### `built` *(since 0.29)*

The rule `nobuild` took a structure away

| Name | Type | Meaning |
| --- | --- | --- |
| `ts` | whole number | When, in unix time |
| `zone` | text |  |
| `id` | text |  |
| `class` | text |  |
| `team` | whole number |  |
| `player` | whole number or null | Who placed it |
| `pos` | list of 3 numbers |  |

```
[AB] ev k3f9.45 built {"ts":1798526930,"zone":"arena","id":"s1823400","class":"StoneWall_C","team":1300000001,"player":1001,"pos":[12200,-4300,330]}
```

### From the bridge itself

| Event | When it comes |
| --- | --- |
| [`boot`](#event-ev-boot) | The mod started, so the server did |
| [`store`](#event-ev-store) | The records were read from the world save |
| [`events`](#event-ev-events) | The list for the command `events` is ready |
| [`audit`](#event-ev-audit) | A command changed something, or tried to |
| [`working`](#event-ev-working) | Answers a long command that was sent again while it runs |
| [`unfinished`](#event-ev-unfinished) | A restart cut off a long command |

<a id="event-ev-boot"></a>

### `boot`

The mod started, so the server did

Watches, zones, `track` and tags are gone. Send them again.

| Name | Type | Meaning |
| --- | --- | --- |
| `proto` | whole number |  |
| `mod` | text | Version of the mod |

```
[AB] ev * boot {"proto":1,"mod":"0.35.0"}
```

<a id="event-ev-store"></a>

### `store` *(since 0.11)*

The records were read from the world save

| Name | Type | Meaning |
| --- | --- | --- |
| `loaded` | `true` |  |
| `stats` | whole number | How many counters |
| `history` | whole number | Number of the last row of `history` |

```
[AB] ev * store {"loaded":true,"stats":812,"history":20412}
```

<a id="event-ev-events"></a>

### `events` *(since 0.24)*

The list for the command `events` is ready

| Name | Type | Meaning |
| --- | --- | --- |
| `seq` | whole number | Number of the last event |
| `who` | whole number | Rows of the table `who` |
| `new` | true or false | True: the list began anew |

```
[AB] ev * events {"seq":5117,"who":3,"new":false}
```

<a id="event-ev-audit"></a>

### `audit` *(since 0.18)*

A command changed something, or tried to

Commands that only read don't give one.

| Name | Type | Meaning |
| --- | --- | --- |
| `id` | text | Id of the command |
| `verb` | text |  |
| `n` | whole number | How many arguments it had |

```
[AB] ev * audit {"id":"k3f9.12","verb":"destroy","n":2}
```

<a id="event-ev-working"></a>

### `working` *(since 0.28)*

Answers a long command that was sent again while it runs

| Name | Type | Meaning |
| --- | --- | --- |
| `id` | text |  |
| `verb` | text |  |
| `done` | whole number |  |
| `of` | whole number |  |
| `all` | whole number | Goes up as long as the mod gets on with its work |

```
[AB] ev * working {"id":"k3f9.12","verb":"wall","done":40,"of":200,"all":1312}
```

<a id="event-ev-unfinished"></a>

### `unfinished` *(since 0.28)*

A restart cut off a long command

Comes after `boot`. The mod doesn't go on with it.

| Name | Type | Meaning |
| --- | --- | --- |
| `id` | text |  |
| `verb` | text |  |
| `done` | whole number |  |
| `of` | whole number |  |

```
[AB] ev * unfinished {"id":"k3f9.12","verb":"wall","done":40,"of":200}
```

<a id="shapes"></a>

## Shared parts

<a id="shape-dino"></a>

### Dino

A dino as the bridge tells it.

| Name | Type | Meaning |
| --- | --- | --- |
| `id` | text | The game's id: two numbers with `_` between them. Stays the same as long as the dino lives, also over a restart |
| `kind` | `dino` |  |
| `bp` | text | Path of its class<br>*(since 0.16)* |
| `class` | text | Name of its class |
| `pos` | list of 3 numbers | x, y, z |
| `level` | whole number | Its level without the points it got since it was tamed |
| `total_level` | whole number | The level the game shows |
| `base_points` | object: name to whole number | Points per stat from the wild. See [Stats](#stats) |
| `tamed_points` | object: name to whole number | Points per stat it got since it was tamed |
| `mutated_points` | object: name to whole number | Points per stat from mutations |
| `health_pct` | number | Health in percent |
| `female` | true or false |  |
| `tamed` | true or false |  |
| `team` | whole number | The tribe it belongs to |
| `name` | text | The name its owner gave it |
| `tname` | text | Name of the tribe |
| `pname` | text | Name of the owner |
| `pid` | whole number | Number of the owner |
| `neutered` | true or false |  |
| `imprint` | number | Imprinting in percent |
| `imprinter` | text | Who imprinted it |
| `colors` | list of whole number | Color numbers of the 6 regions |
| `traits` | list of text | Gene traits, as `Name[tier]`<br>*(since 0.7)* |

<a id="shape-structure"></a>

### Structure

A structure as the bridge tells it.

| Name | Type | Meaning |
| --- | --- | --- |
| `id` | text | `s` and a number |
| `kind` | `structure` |  |
| `class` | text | Name of its class |
| `pos` | list of 3 numbers | x, y, z |
| `yaw` | number | The way it faces, in degrees |
| `team` | whole number | The tribe it belongs to |
| `health` | number |  |
| `max_health` | number |  |
| `tname` | text | Name of the tribe |
| `pid` | whole number | Number of the player who placed it |
| `pname` | text | Name of the player who placed it |

<a id="shape-shortrow"></a>

### Short row

A dino or structure in the answer to `query ids=1`.

| Name | Type | Meaning |
| --- | --- | --- |
| `id` | text |  |
| `kind` | `dino` \| `structure` |  |
| `class` | text | Name of its class |
| `pos` | list of 3 numbers | x, y, z |
| `tamed` *(not always)* | true or false | Only of a dino |
| `team` | whole number |  |

<a id="shape-item"></a>

### Item

An item in an inventory.

| Name | Type | Meaning |
| --- | --- | --- |
| `id` | text | The game's id: two numbers with `_` between them. Either can be negative |
| `name` | text | The name a player gave it |
| `crafter` | text |  |
| `crafter_tribe` | text |  |
| `durability` | number | Of a cryopod: seconds of charge left |
| `class` | text | Name of its class |
| `qty` | whole number | How many are in the stack |
| `bp` | true or false | True for a blueprint |
| `quality` | whole number | Tier: 0 primitive to 5 ascendant |
| `rating` | number | The number behind the tier |
| `stats` | list of 8 numbers | The 8 raw stat values as the save has them |
| `equipped` | true or false | Worn, or on the hotbar |

<a id="shape-player"></a>

### Player

A player who is online.

| Name | Type | Meaning |
| --- | --- | --- |
| `id` | whole number | The player's number. Commands take it as `player=` |
| `name` | text | Name of the survivor |
| `tribe` | text |  |
| `team` | whole number | The tribe's number. Give it to a dino or structure to make it theirs |
| `pos` | list of 3 numbers | x, y, z |
| `level` | whole number |  |
| `health` | number |  |
| `health_max` | number |  |
| `riding` | object or null | The dino they ride |
| `riding.id` | text |  |
| `riding.class` | text |  |
| `dead` | true or false |  |
| `admin` | true or false |  |
| `account` | text | The platform account. The same for every survivor of this player; empty when there is none<br>*(since 0.23)* |
| `xp` *(not always)* | number | Group `body`, like the next five |
| `weight` *(not always)* | number |  |
| `weight_max` *(not always)* | number |  |
| `items` *(not always)* | whole number | How many items they carry |
| `equipped` *(not always)* | whole number | How many of them they wear |
| `last_death` *(not always)* | list of 3 numbers or null | Where they last died |
| `deaths` *(not always)* | whole number | Group `stats`, like the next four |
| `kills` *(not always)* | whole number |  |
| `tame_kills` *(not always)* | whole number | Kills by their tribe's tames |
| `stats` *(not always)* | object: name to number | Their [counters](#counters) |
| `tribe_stats` *(not always)* | object: name to number | The tribe's counters |
| `live` *(not always)* | object | Group `live` |
| `live.afk` | true or false |  |
| `live.idle` | number | Seconds since they last did something |
| `live.pvp_since` | number or null | Seconds since they were in a fight with another tribe |
| `live.in_combat` | true or false |  |
| `live.alive_for` | number | Seconds |
| `live.session` | number | Seconds since login |
| `live.xp_per_hour` | number |  |
| `live.near_allies` | number | Players of their tribe within `radius` (see `track`) |
| `live.near_enemies` | number | Other players within `radius` |
| `live.enemy_structures` | number | Structures of other tribes within `radius` |
| `live.enemy_structures_capped` | true or false | True when it stopped counting, at `near_cap` |
| `live.flags` | text | Any of `fly,` `noclip,` `god,` |

<a id="shape-cause"></a>

### Cause

Who or what did it.

| Name | Type | Meaning |
| --- | --- | --- |
| `cause` | text | What kind: `player`, `tame`, `wild`, `structure`, `env` (nobody: a fall, hunger, the world) |
| `player` | whole number or null | The player. Of a tame: its rider. Of placed explosives: who placed them |
| `tribe` | whole number | The tribe behind it. 0 for none |
| `dino` | true or false | True when a dino did it, ridden or not |
| `mount` | text | Class of the dino the player rode. Empty for none |
| `weapon` | text | Item in the player's hand |
| `causer` | text | Class of what did the damage: a projectile, an explosive, a dino |
| `dtype` | text | Class of the damage type |

<a id="shape-source"></a>

### Source

Who or what is behind a death, kill or hit. What it holds goes by its `kind`:

| `kind` | Other keys |
| --- | --- |
| `player`, `self` | `player`, `tribe` |
| `tame`, `wild` | `dino`, `class`, `tribe` |
| `structure` | `class`, `tribe` |
| `env` | `causer`: class of what did it, or empty |

| Name | Type | Meaning |
| --- | --- | --- |
| `kind` | `player` \| `self` \| `tame` \| `wild` \| `structure` \| `env` |  |
| `player` *(not always)* | whole number |  |
| `tribe` *(not always)* | whole number |  |
| `dino` *(not always)* | text | Id of the dino |
| `class` *(not always)* | text |  |
| `causer` *(not always)* | text |  |

<a id="shape-victim"></a>

### Victim

Who was killed: a player (`player`, `name`) or a dino (all the others).

| Name | Type | Meaning |
| --- | --- | --- |
| `player` *(not always)* | whole number |  |
| `name` *(not always)* | text |  |
| `id` *(not always)* | text |  |
| `class` *(not always)* | text |  |
| `team` *(not always)* | whole number |  |
| `level` *(not always)* | whole number |  |
| `pos` *(not always)* | list of 3 numbers |  |
| `owners` *(not always)* | text | Tribes that owned it, when there was more than one since the server started: `team:since;team:since`<br>*(since 0.31)* |

<a id="shape-chibi"></a>

### Chibi

| Name | Type | Meaning |
| --- | --- | --- |
| `id` | text | Item id |
| `class` | text |  |
| `level` | whole number |  |
| `xp` | number |  |
| `worn` | true or false |  |
| `mine` | true or false | The one the player marked as their own |

## Errors

| Code | Meaning |
| --- | --- |
| `unknown_verb` | The mod doesn't know this command. Its version may be older |
| `bad_args` | An argument is missing or wrong. The message says which |
| `bad_class` | The path can't be loaded as a class |
| `not_found` | No such dino, structure, item or player who is online |
| `unsupported` | Can't be done on a live server |
| `disabled` | Any command: the bridge is switched off. `config enabled=1` switches it on |
| `denied` | Any command: this server refuses it. See `deny` in `config` |
| `limit` | Over a limit of `config`, or one zone too many |
| `dead` | The player has no living body |
| `no_inventory` | It can't hold items, or the item didn't go in |
| `spawn_failed` | The game didn't make it |
| `exists` | The tag belongs to another dino |
| `expired` | The search is over. Start it again |
| `short` | There are fewer. The message is how many. Nothing was taken |
| `no_bag` | The bag is gone or empty |
| `no_item` | The player doesn't carry the item, or wears it |
| `bad_amount` | There are fewer in the stack. The message says how many |
| `spoils` | The item spoils or is an implant, so the safe doesn't take it |
| `kept` | The game didn't let go of the item. The player still has it |
| `taken` | The chibi is another player's own |
| `no_key` | Not in the safe |
| `full` | No room in the inventory |
| `refused` | The inventory didn't take the item |
| `too_many` | Over 254 points |
| `none_marked` | The player has marked no chibi |
| `with_you` | The player has the chibi with them |
| `no_table` | No table was begun. Send `begin` first |
| `incomplete` | The numbers in `n` don't fit what arrived. A line got lost: begin again |
| `not_tamed` | The dino is wild. After `spawn` it is taken away again; with `cryo` it stays where it is |
| `empty_pod` | The game gave no data for this dino. It stays where it is |
| `no_data` | The game hasn't loaded the player's data yet |
| `no_set` | The first line of this list isn't there any more, or another list came in between. Send all of it again |
