# ArkparseShop

Version 0.14.0

**Contents:** [How it works](#how-it-works) · [Lines](#lines) · [Values](#values) · [Limits](#limits) · [After a server restart](#after-a-server-restart) · [Game log](#game-log) · [Commands](#commands) · [Events](#events) · [Shared parts](#shapes) · [Errors](#errors)

ArkparseShop is a server mod for ARK: Survival Ascended with a points shop in the game: tabs with goods, a player market, leaderboards, last deaths and more. **The mod only shows and passes on.** Points, prices and orders live in your own program, the *service*. This page says what that program sends and what comes back.

The MIT licence is that of this description, not of the mod.

## How it works

1. The service sends the catalogue and each player's points with `state`. The mod keeps them in memory.
2. A player types `/shop` and clicks. Each click becomes a line `ev * order` in the game log.
3. The service reads that line, takes the points in its own books, delivers the goods by its own means (our workbench uses the mod ArkparseBridge) and tells the player how it ended with a new `state` that has a `msg`. `done` and `reject` note the end with the order.
4. All the while the service sends `alive`. Without it the shop closes.

The mod gives no goods and takes no points.

## Lines

A command is one RCON command, and every answer is a line in the game log, which you read with the RCON command `GetGameLog`:

```
ScriptCommand SH <id> <command> name=value name=value
[SH] <id> ok {json}
[SH] <id> err <code> <text>
[SH] <id> part 1/3 <text>
[SH] ev * <event> {json}
```

- `<id>` is yours to choose, without spaces, and new for every command. The answer has the same one. `panel` is taken: the mod uses it for clicks.
- `GetGameLog` gives every line once, to whoever asks first. Let one program read the log.
- The log puts its own time before a line. A tag further on in a line is chat that a player typed: only trust `[SH]` at the start or right behind the time.
- The names of commands and arguments are in small letters.

## Values

- A space separates arguments, so percent-encode (UTF-8) in values: space, `=`, `%`, `"`, `'`, `|`, control characters and everything outside ASCII.
- The mod decodes space, `=`, `%`, quotes, `|`, tabs (to a space), line breaks, accented Latin, Greek and Cyrillic letters, and `€ ‘ ’ “ ” – — … •`. Other characters (emoji, Chinese) show as their code or as `?`: replace them yourself.
- Everything is text. The mod keeps and returns numbers as text too: `points=1250` comes back as `"1250"`.
- An argument without `=` counts as `name=1`. The same name twice: the last one counts.

## Limits

| What | Limit |
| --- | --- |
| Length of a command | 480 characters with `ScriptCommand ` in front. At about 496 a Nitrado server drops the RCON connection without an answer |
| Rows in one `state` | our workbench stays below 300 characters, and 380 as encoded |
| Answer in one line | 800 characters. A longer one comes in parts of 700 (message `part`) |
| Sign of life | 75 seconds without `alive` close the shop |
| Clicks of one player | 12 at once, then one a second. The rest is dropped without a line |
| Ends of orders kept | the last 300 |

`hello` says `"line":466`: a command without `ScriptCommand ` in front. Until mod 0.12.0 it said 900, which was wrong.

## After a server restart

The mod saves nothing. When the line `boot` comes, or `cache player=cat` has no `ver` or another one than you sent, send everything again: catalogue, points, statements. Until the first `alive` the shop is closed.

## Game log

### Error

Not JSON but `err <code> <text>`. The two parts are named here.

| Name | Type | Meaning |
| --- | --- | --- |
| `code` | `unknown_verb` \| `bad_args` |  |
| `message` | text |  |

```
[SH] a1b2.19 err bad_args need player
```

```
[SH] a1b2.20 err unknown_verb balance
```

### Part of a long answer

An answer of more than 800 characters (with `ok ` in front) comes in lines of 700. Put the texts together in their order: that gives `ok {json}`. Events never come in parts.

| Name | Type | Meaning |
| --- | --- | --- |
| `part` | whole number<br>1 or more |  |
| `parts` | whole number<br>2 or more |  |
| `text` | text |  |

```
[SH] a1b2.21 part 1/2 ok {"state":{"rows":"0~Metal
```

## Commands

### Connection

| Command | What it does |
| --- | --- |
| [`hello`](#hello) | Version, map and commands of the mod. |
| [`alive`](#alive) | Keeps the shop open. The mod doesn't answer. |

### `hello`

Version, map and commands of the mod.

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `proto` | whole number | The version of the line format you speak. The mod ignores it; our client sends 1. |

#### Answer to hello

| Name | Type | Meaning |
| --- | --- | --- |
| `proto` | `1` | Version of the line format |
| `mod` | text | Version of the mod |
| `map` | text | Name of the map's level |
| `verbs` | list of text | The commands this version has |
| `reply` | `log` | Answers come in the game log |
| `limits` | object |  |
| `limits.line` *(not always)* | whole number | Longest command without `ScriptCommand ` in front |
| `limits.chunk` *(not always)* | whole number | Characters in one part of a long answer |

#### Example

```
ScriptCommand SH a1b2.1 hello proto=1
[SH] a1b2.1 ok {"proto":1,"mod":"0.14.0","map":"TheIsland_WP","verbs":["hello","order","state","done","reject","cache","log","open","alive"],"reply":"log","limits":{"line":466,"chunk":700}}
```

<a id="alive"></a>

### `alive` *(since 0.6)*

Keeps the shop open. The mod doesn't answer.

Send it every 15 seconds. After 75 seconds without one the panel says "The shop is closed right now", Buy is gone and clicks are dropped. With the next `alive` it opens again by itself. Send it between other commands too when those take long.

No arguments.

#### Example

```
ScriptCommand SH a1b2.2 alive
```

### What the panel shows

| Command | What it does |
| --- | --- |
| [`state`](#state) | The catalogue, a player's points and the pages of the windows. |
| [`cache`](#cache) | Reads back what `state`, `done` and `reject` sent. |
| [`open`](#open) | Opens the shop on a player's screen, within about a second. |

<a id="state"></a>

### `state` *(since 0.3)*

The catalogue, a player's points and the pages of the windows.

The mod keeps a text for each `player`. That is a player's number, or the name of a page (`cat_kit_1`). **A new one replaces the whole old one**, so always send all fields. The panels look once a second, and only when something changed.

Order counts:

- Catalogue: all pages first, the index `cat` last. The panel takes the pages when the index changes, so give it a new `ver` each time.
- Window: page 1 last, with a new `ver`. The panel reads the pages again when page 1 has another `ver`.

The mod reads no value but `rows`, `ver`, `of` and `gone` itself. A field nobody knows is kept and shown nowhere.

`gone=1` *(0.13)* makes the mod forget the page `player`, for one that nobody needs any more. An older mod keeps it as a page with a field `gone`.

#### state: a player

Points, status line and numbers on the tabs of one player.

| Argument | Type | Meaning |
| --- | --- | --- |
| `player` *(required)* | whole number<br>0 or more | The survivor's number on the server (LinkedPlayerID), not the platform account |
| `points` *(required)* | whole number | What the player has |
| `msg` | text | The status line at the bottom of the panel, such as "Waiting for 750 x Metal Ingot..." or "Received 750 x Metal Ingot" |
| `mseq` | whole number | Number of `msg`. The panel shows `msg` only when this number is another one than at the last click, so count up with every new text, also over a restart of your program |
| `admin` | `1` | Shows the tab Admin. Leave it out for everybody else. It only shows the tab: check each order yourself |
| `offers` | whole number<br>1 or more | The player's offers on the market that stand or wait. Leave it out for none<br>*(since 0.9)* |
| `bodies` | whole number<br>1 or more | Deaths with something left to fetch: the number on the tabs Me and Last deaths. Leave it out for none<br>*(since 0.9)* |
| `cseq` | whole number<br>1 or more | How many orders of this player the program has seen. The card shows an order as waiting until this number changes, so send it with the first state after an order came in<br>*(since 0.14)* |
| `card` | text | What is busy for the player and how it ended, on a small card at the top right of the screen. It shows with the shop closed; with the shop open the status line tells. Rows with `;` between them, the newest first, at most 3, `_` for a space, `~` between the cells:<br>• `b~2~<picture>~<name>~<step>~~`: busy<br>• `t~2~<picture>~<name>~~~<seconds>`: here in so many seconds, the card counts down<br>• `o~3~<picture>~<name>~Done~~<seconds since>`: done, shown for 6 seconds<br>• `n~3~<picture>~<name>~<step>~<why>~<seconds since>`: refused or paid back, shown for 15 seconds; `u` the same for what isn't confirmed<br>• `m~<number>`: so many more<br>The picture is written as in the statement (`*buy`) or is the number of a row of the catalogue.<br>*(since 0.14)* |

#### state: the index of the catalogue

Which tabs there are, their names and the numbers the panel counts with. `player=cat`. Send it last.

| Argument | Type | Meaning |
| --- | --- | --- |
| `player` *(required)* | `cat` |  |
| `secs` *(required)* | text | `<tab>:<pages>` with commas between. A tab that is not in it has 1 page, so those can be left out to keep the line short |
| `labs` *(required)* | text | The names on the tabs, `\|` between, **in this order**; empty: the tab is hidden. When the whole field is missing, the panel shows every tab with its own name.<br>`resource` `weapon` `armor` `saddle` `kit` `dino` `wild` `locate` `service` `bounty` `me` `admin` `scanner` `market` `board` `bag` `trait` `repair` `extras` `heads`<br>A mod before 0.14 knows the first 19, one before 0.10 the first 16, one before 0.9 the first 13. |
| `qmul` *(required)* | text | What the price of gear is multiplied by for each of the six qualities, commas between |
| `bpmul` *(required)* | text | What the price of gear is multiplied by for a blueprint |
| `ver` *(required)* | text | Your mark for this catalogue. Another one makes the panels read all pages again |
| `presets` | text | Names of the choices "Extra stats" of a tamed dino, commas between. Default: `No extra stats,Fighter (HP + melee),Carrier (weight + stamina),Runner (stamina + speed)` |
| `psplit` | text | The stats of each of those, `\|` between, as they come back in an order; `N` becomes the points. The first is empty. Default: `\|HEALTH:N,MELEE_DAMAGE:N\|WEIGHT:N,STAMINA:N\|STAMINA:N,MOVEMENT_SPEED:N` |
| `pcurve` | text | `<a>:<b>`: n extra points in one stat cost a × n^b. Default 25:1.6 |
| `pstep` | text | Step of the extra points. Default 10 |
| `pmax` | text | Most extra points in one stat. Default 60 |
| `maxq` | text | Most stacks in one order. Default 50 |
| `want` | `1` | The market has its page Wanted<br>*(since 0.11)* |
| `dinos` | `1` | The market has its pages for dinos<br>*(since 0.11)* |

#### state: a page of the catalogue

The goods of one tab. `player=cat_<tab>_<page>`, pages from 1.

| Argument | Type | Meaning |
| --- | --- | --- |
| `player` *(required)* | text |  |
| `rows` *(required)* | [Rows of the catalogue](#shape-cataloguerows) | *(see below the table)* |

**`rows`:**

##### Row

One thing for sale

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `number` | Your number for this row: it comes back in the order. Empty: only to read, no Buy | `\d*` |
| `name` | What it is called | `.+` |
| `price` | Points for one | `\d+` |
| `amount` | A number: "750 per stack" (nothing for 1). Any other text is shown as it is, `-` for nothing | `.*` |
| `detail` | A tier (`starter_only` `starter` `medium` `raider` `explorer` `advanced` `endgame` `alpha` `untameable`): shown as its name and one to five stars. Any other text is shown as it is, `-` for nothing | `.*` |
| `prompt` | The label of the text field. Only rows with one have the field | `.*` |
| `variants` | From 0.10, for dinos: up to six to choose from, `\|` between: `<label>:<number>:<price>:<level>`. The number ordered is that of the chosen one | `([^:\|]+:\d+:\d+:[^:\|]*(\\|[^:\|]+:\d+:\d+:[^:\|]*)*)?` |
| `words` | More words for the search | `.*` |

```
0~Metal Ingot~260~750~medium
```

#### state: pictures of the catalogue *(since 0.5)*

Which picture belongs to which row. `player=cat_pic_<page>`. They aren't in the index.

| Argument | Type | Meaning |
| --- | --- | --- |
| `player` *(required)* | text |  |
| `rows` *(required)* | [Rows of pictures](#shape-picturerows) | *(see below the table)* |

**`rows`:**

##### Row

The picture of a row

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `row` | `p` and the number of the row | `p\d+` |
| `picture` | A class of an item: its own picture. `!` + a texture. `!!` + a dark line drawing: it gets a light disc. `=` + another row's number: the same picture as that row. `@P/` stands for `/Game/PrimalEarth/CoreBlueprints/`, `@U/` for `/Game/PrimalEarth/UI/`, `@G/` for `/Game/`. Without a dot in it, the panel adds `.<name>_C` to a class and `.<name>` to a texture | `(=\d+\|!{0,2}(@[PUG]/\|/)[^,"\s]+)` |

```
p0~@P/Resources/PrimalItemResource_MetalIngot
```

#### state: a page of My points *(since 0.7)*

A player's statement. `player=cat_me_<page>_<player>`, pages 1 to 4.

The panel reads four pages and no more. Send `;` for a page that became empty.

| Argument | Type | Meaning |
| --- | --- | --- |
| `player` *(required)* | text |  |
| `rows` *(required)* | [Rows of My points](#shape-statementrows) | *(see below the table)* |

**`rows`:**

##### \#

A day

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `#` | `#` |
| `day` | Its name | `.+` |
|  | Empty |  |
| `spent` | Points spent that day, with `-`; empty for none | `(-\d+)?` |
| `added` | Points added that day, with `+`; empty for none | `(\+\d+)?` |
|  | Empty |  |

```
#~Tue 29 Dec~~-260~+500~
```

##### Row

An entry

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `icon` | The number of a row of the catalogue (its picture), or `*` + an icon | `(\*[a-z]+\|\d+)` |
| `title` | What it was | `.+` |
| `detail` | More about it | `.*` |
| `change` | Points, always with `+` or `-` | `[+-]\d+` |
| `time` | Time of day | `\d\d:\d\d` |
| `balance` | Points afterwards | `-?\d+` |

```
*kill~Killed Bo~~+500~13:58~1250
```

#### state: a page of a window *(since 0.9)*

What a window shows. Send it only to who looks.

A window has two books, and the panel shows both together:

- for everybody: `player=g_<view>_<page>`
- the player's own: `player=<view>_<player>_<page>`

| Tab | view | for everybody | own |
| --- | --- | --- | --- |
| Market, Buy | `buy` | yes |  |
| Market, Sell | `sell` |  | yes |
| Market, Wanted | `wanted` | yes | yes |
| Market, asking for something | `ask:<typed>` from 0.13, `ask` before | yes | yes, as `ask_<player>` |
| Market, dinos: Buy | `dbuy` | yes |  |
| Market, dinos: Sell | `dsell` |  | yes |
| Leaderboards | `week`, `wipe` | yes | yes |
| Last deaths | `deaths` |  | yes |
| Traits | `traits` | yes |  |
| Repair | `repair` |  | yes |
| Extras | `extras` |  | yes |
| Recolor, opened from Dino services, from 0.14 | `recolor` |  | yes |
| Active Bounties, from 0.14 | `heads` | yes | yes |

Page 1 has `of` and `ver` and goes last. An empty page is `;`. The mod gives a player only their own book, whatever the panel asks for. Times left are in seconds: the panel counts down itself.

| Argument | Type | Meaning |
| --- | --- | --- |
| `player` *(required)* | text |  |
| `rows` *(required)* | [buy: the market](#shape-bookbuy) or [sell: what a player can sell, and their offers](#shape-booksell) or [wanted: what players ask for](#shape-bookwanted) or [ask: what can be asked for](#shape-bookask) or [dbuy: dinos on the market](#shape-bookdinosbuy) or [dsell: the dinos a player can sell](#shape-bookdinossell) or [week, wipe: leaderboards](#shape-bookboard) or [deaths: last deaths](#shape-bookdeaths) or [traits: gene scanners with a trait of your choice](#shape-booktraits) or [repair: worn gear](#shape-bookrepair) or [extras: crafting switch and chibi](#shape-bookextras) or [recolor: the dino beside them](#shape-bookrecolor) or [heads: active bounties](#shape-bookheads) | Depends on the view |
| `of` | whole number<br>1 or more | Page 1 only: how many pages there are now |
| `ver` | whole number | Page 1 only: a new number every time |

#### state: forget a page *(since 0.13)*

The mod throws the page away.

| Argument | Type | Meaning |
| --- | --- | --- |
| `player` *(required)* | text | The name of the page |
| `gone` *(required)* | `1` |  |

#### Answer to state

| Name | Type | Meaning |
| --- | --- | --- |
| `player` *(not always)* | text | The `player` you sent, as text |
| `gone` *(not always)* | text | After `gone=1`, and then alone: the page that was thrown away |
| `cached` *(not always)* | object: name to text | All other fields, as text |

**Errors:** [`bad_args`](#errors)

#### Examples

```
ScriptCommand SH a1b2.3 state player=123456789 points=1250
[SH] a1b2.3 ok {"player":"123456789","cached":{"points":"1250"}}
```

```
ScriptCommand SH a1b2.4 state player=123456789 points=990 msg=Received%20750%20x%20Metal%20Ingot mseq=1798000012 bodies=1
```

```
ScriptCommand SH a1b2.5 state player=cat secs=resource:1,kit:1,me:1,market:1 labs=Resources%7C%7C%7C%7CKits%7C%7C%7C%7C%7C%7CPoints%7C%7C%7CMarket%7C%7C%7C%7C%7C qmul=1,1.5,2.5,4,7,12 bpmul=2.5 ver=3fa1b20c9d
```

```
ScriptCommand SH a1b2.6 state player=cat_resource_1 rows=0~Metal%20Ingot~260~750~medium;1~Polymer~900~100~advanced
```

```
ScriptCommand SH a1b2.7 state player=cat_service_1 rows=41~Rename~50~On%20the%20dino%20you%20ride%20-%20or%20your%20nearest%20one~-~New%20name%20for%20your%20dino
```

```
ScriptCommand SH a1b2.8 state player=cat_pic_1 rows=;p0~@P/Resources/PrimalItemResource_MetalIngot;p41~!@U/Inventory/Textures/IconRename;p42~%3D41;
```

```
ScriptCommand SH a1b2.9 state player=cat_me_1_123456789 rows=#~Tue%2029%20Dec~~-260~+500~;0~Metal%20Ingot~750%20x~-260~14:05~990;*kill~Killed%20Bo~~+500~13:58~1250
```

```
ScriptCommand SH a1b2.10 state player=g_buy_1 rows=b~m12~0~Metal%20Ingot%20x80~~Resource~~+8%25~30~28~7%20days~~0; of=1 ver=1798000100
```

```
ScriptCommand SH a1b2.11 state player=g_ask:rex_1 gone=1
```

### `cache`

Reads back what `state`, `done` and `reject` sent.

With `order`: how that order ended. Without it: the text of `player`. Nothing there gives `{"state":{}}` or `{"outcome":null}`, not an error. Ask for `player=cat` and compare `ver` to know whether the mod still has your catalogue.

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `player` | text or whole number | A player's number or the name of a page |
| `order` | text | The number of an order. When it is there, `player` doesn't count |

#### Answer to cache

##### Form 1

| Name | Type | Meaning |
| --- | --- | --- |
| `state` | object: name to text | What `state` sent, as text; `{}`: nothing |

##### Form 2

| Name | Type | Meaning |
| --- | --- | --- |
| `outcome` | null or object |  |

#### Examples

```
ScriptCommand SH a1b2.11 cache player=cat
[SH] a1b2.11 ok {"state":{"points":"1250"}}
```

```
ScriptCommand SH a1b2.12 cache order=o1798000010-4
[SH] a1b2.12 ok {"outcome":{"order":"o1798000010-4","done":true,"reason":"","msg":"Received 750 x Metal Ingot"}}
```

#### Example answers

```
[SH] a1b2.13 ok {"outcome":null}
```

<a id="open"></a>

### `open` *(since 0.4)*

Opens the shop on a player's screen, within about a second.

`/shop` in the chat does the same without your help. The mod doesn't check that the player is online: it answers with a count, and nothing opens when nobody is there.

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `player` *(required)* | whole number<br>0 or more | The survivor's number on the server (LinkedPlayerID), not the platform account |

#### Answer to open

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number<br>0 or more | The survivor's number on the server (LinkedPlayerID), not the platform account |
| `open` | whole number<br>1 or more | How often it was opened this way since the server started |

**Errors:** [`bad_args`](#errors)

#### Example

```
ScriptCommand SH a1b2.14 open player=123456789
[SH] a1b2.14 ok {"player":123456789,"open":1}
```

### Orders

| Command | What it does |
| --- | --- |
| [`done`](#done) | Notes that an order was delivered. |
| [`reject`](#reject) | Notes that an order was refused or paid back. |
| [`order`](#order) | Does what a click in the panel does. For tests and admin tools. |

### `done`

Notes that an order was delivered.

The mod keeps it with the order (`cache order=`) and writes the event `order_result`. **The player doesn't see it in the panel**: for that, send a `state` with `msg` and `mseq`. The mod doesn't check that the order exists.

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `order` *(required)* | text | Number of the order: `o<time>-<count>`. The count starts again with the server |
| `msg` | text | What to say about it |

#### Answer to done and reject

| Name | Type | Meaning |
| --- | --- | --- |
| `order` | text |  |
| `shown` | `true` | It was kept. It doesn't say that the player saw it |

**Errors:** [`bad_args`](#errors)

#### Example

```
ScriptCommand SH a1b2.15 done order=o1798000010-4 msg=Received%20750%20x%20Metal%20Ingot
[SH] a1b2.15 ok {"order":"o1798000010-4","shown":true}
```

### `reject`

Notes that an order was refused or paid back.

The same as `done`, with `"done":false` and a reason.

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `order` *(required)* | text | Number of the order: `o<time>-<count>`. The count starts again with the server |
| `reason` | text | A short code. The mod only keeps it, so you can use your own. Those of our workbench:<br>*(see below the table)* |
| `msg` | text | What to say about it |

**`reason`:**

| Code | Meaning |
| --- | --- |
| `insufficient`, `points` | not enough points |
| `not_for_sale`, `section_closed`, `off` | it isn't sold, or not now |
| `bad_order`, `unknown_order`, `bad_price`, `bad_choice`, `impossible`, `unknown` | the order makes no sense |
| `price_changed` | dearer than what the panel showed |
| `confirm` | not refused: "Press Buy again to go ahead" |
| `combat`, `combat_locked` | the player is in a fight |
| `delivery_failed`, `refunded` | paid, not delivered, points back |
| `delivery_unknown` | paid, and the server didn't say whether it arrived |
| `rejected` | refused earlier; the player hears it now |
| `error`, `no_answer`, `not_now`, `wait`, `too_soon`, `once` | try again later |
| `not_admin` | for admins only |
| `not_found`, `no_dino`, `not_yours`, `carries`, `unsupported` | the player or dino isn't there, or it can't be done to it |
| `kit_refused`, `bounty_refused` | the text says why |
| `nothing_worn`, `no_points` | nothing to repair, no level points to move |
| `none_marked`, `with_you`, `full`, `taken`, `no_item`, `too_many`, `refused` | from the server: chibis and level points |
| `gone`, `own`, `pair`, `no_fit`, `too_few`, `too_new`, `copy`, `empty`, `low_charge`, `other_dino`, `unreadable`, `worn` | from the market |
| `no_bag`, `nothing`, `enemies` | from last deaths |

#### Answer to done and reject

| Name | Type | Meaning |
| --- | --- | --- |
| `order` | text |  |
| `shown` | `true` | It was kept. It doesn't say that the player saw it |

**Errors:** [`bad_args`](#errors)

#### Example

```
ScriptCommand SH a1b2.16 reject order=o1798000010-5 reason=insufficient msg=costs%20900,%20you%20have%20120
```

#### Example answers

```
[SH] a1b2.15 ok {"order":"o1798000010-4","shown":true}
```

### `order`

Does what a click in the panel does. For tests and admin tools.

The mod gives the order a number and writes the event `order` with all the arguments. It checks only that `player` and `what` are there: what an order means is up to the service. An `order` argument of your own is ignored. **Not safe to send twice**: each time is a new order. The limit on clicks and the closed shop don't count here.

The kinds of orders are the same as in the event `order`.

#### Arguments

One of these:

- [what=panel: Buy on a tab of the catalogue](#shape-orderpanel)
- [what=look: a window is open](#shape-orderlook)
- [what=market: the player market](#shape-ordermarket)
- [what=bag: last deaths](#shape-orderbag)
- [what=trait: a gene scanner with one trait](#shape-ordertrait)
- [what=repair: repair gear](#shape-orderrepair)
- [what=extras: crafting switch and chibi](#shape-orderextras)
- [what=recolor: new colours for a dino](#shape-orderrecolor)
- [what=item: an item (not from the panel)](#shape-orderitem)
- [what=kit: a kit (not from the panel)](#shape-orderkit)
- [what=dino: a dino (not from the panel)](#shape-orderdino)
- [what=service: something done to a dino (not from the panel)](#shape-orderservice)
- [what=locate: find a wild dino (not from the panel)](#shape-orderlocate)
- [what=locate_tame: find a dino of the player's tribe (not from the panel)](#shape-orderlocatetame)
- [what=bounty: put a bounty on a player (not from the panel)](#shape-orderbounty)

#### Answer to order

A click in the panel writes this line too, with `panel` in the place of your id, right behind its event. Ignore it.

| Name | Type | Meaning |
| --- | --- | --- |
| `order` | text | Number of the order: `o<time>-<count>`. The count starts again with the server |

**Errors:** [`bad_args`](#errors)

#### Example

```
ScriptCommand SH a1b2.17 order player=123456789 what=panel id=0 stacks=2
[SH] a1b2.17 ok {"order":"o1798000010-4"}
```

#### Example answers

```
[SH] panel ok {"order":"o1798000011-5"}
```

### Log

| Command | What it does |
| --- | --- |
| [`log`](#log) | Writes `ev * <name> <json>`, so that other programs that read the log hear it too. |

<a id="log"></a>

### `log`

Writes `ev * <name> <json>`, so that other programs that read the log hear it too.

The text goes into the log as it is. The mod doesn't check that it is JSON, and adds no time (`ts`).

#### Arguments

| Argument | Type | Meaning |
| --- | --- | --- |
| `name` *(required)* | text | Name of the event, without spaces |
| `json` *(required)* | text | The JSON object, as text |

#### Answer to log

| Name | Type | Meaning |
| --- | --- | --- |
| `logged` | `true` |  |

#### Example

```
ScriptCommand SH a1b2.18 log name=bounty json={%22id%22:3,%22placer%22:123456789,%22target%22:987654321,%22amount%22:500}
[SH] a1b2.18 ok {"logged":true}
```

## Events

### Events

| Event | When it comes |
| --- | --- |
| [`boot`](#event-onboot) | The server started and the mod remembers nothing. |
| [`opened`](#event-onopened) | Send this player's points first when they aren't sent yet. |
| [`order`](#event-onorder) | An order, or a window that wants its pages. |
| [`order_result`](#event-onorderresult) | Written after every `done` and `reject`. |
| [`<name>`](#event-onmirrored) | What the service wrote with `log`. |
| [`panel unknown command`](#event-onunknowncommand) | The panel of a player and the mod on the server don't fit together, or the game was changed. |

<a id="event-onboot"></a>

### `boot`

The server started and the mod remembers nothing.

| Name | Type | Meaning |
| --- | --- | --- |
| `proto` | `1` |  |
| `mod` | text | Version of the mod |

```
[SH] ev * boot {"proto":1,"mod":"0.14.0"}
```

<a id="event-onopened"></a>

### `opened` *(since 0.11)*

Send this player's points first when they aren't sent yet.

At most one line in 5 seconds for a player, and none while the shop is closed.

| Name | Type | Meaning |
| --- | --- | --- |
| `ts` | whole number | The server's time, in seconds since 1970 (UTC) |
| `player` | whole number<br>0 or more | The survivor's number on the server (LinkedPlayerID), not the platform account |

```
[SH] ev * opened {"ts":1798000009,"player":123456789}
```

<a id="event-onorder"></a>

### `order`

An order, or a window that wants its pages.

Every click is this event; `what` says which kind. The player's number comes from the server, so nobody can order for somebody else. All other fields come from the player's game, and a changed game can send anything: **check every one**, also prices.

- Note `order` before you do anything, and handle each number once: you may read a line twice.
- The number is `o<time>-<count>`. The mod makes it.
- `what=look` is no order. The player looks at a window and wants its pages; it comes again every 60 seconds while the window is open, and with `view=none` when it closes.

One of these:

- [what=panel: Buy on a tab of the catalogue](#shape-orderpanel)
- [what=look: a window is open](#shape-orderlook)
- [what=market: the player market](#shape-ordermarket)
- [what=bag: last deaths](#shape-orderbag)
- [what=trait: a gene scanner with one trait](#shape-ordertrait)
- [what=repair: repair gear](#shape-orderrepair)
- [what=extras: crafting switch and chibi](#shape-orderextras)
- [what=recolor: new colours for a dino](#shape-orderrecolor)
- [what=item: an item (not from the panel)](#shape-orderitem)
- [what=kit: a kit (not from the panel)](#shape-orderkit)
- [what=dino: a dino (not from the panel)](#shape-orderdino)
- [what=service: something done to a dino (not from the panel)](#shape-orderservice)
- [what=locate: find a wild dino (not from the panel)](#shape-orderlocate)
- [what=locate_tame: find a dino of the player's tribe (not from the panel)](#shape-orderlocatetame)
- [what=bounty: put a bounty on a player (not from the panel)](#shape-orderbounty)

| Name | Type | Meaning |
| --- | --- | --- |
| `ts` | whole number | The server's time, in seconds since 1970 (UTC) |
| `order` | text | Number of the order: `o<time>-<count>`. The count starts again with the server |

```
[SH] ev * order {"ts":1798000010,"order":"o1798000010-4","player":123456789,"what":"panel","id":"0","stacks":"1","quality":"0","bp":"0"}
```

```
[SH] ev * order {"ts":1798000020,"order":"o1798000020-5","player":123456789,"what":"market","do":"sell","id":"k3f9x2","n":"80","price":"300"}
```

```
[SH] ev * order {"ts":1798000030,"order":"o1798000030-6","player":123456789,"what":"look","view":"deaths"}
```

<a id="event-onorderresult"></a>

### `order_result`

Written after every `done` and `reject`.

| Name | Type | Meaning |
| --- | --- | --- |
| `order` | text |  |
| `done` | true or false |  |
| `reason` | text | Empty with `done` |
| `msg` | text |  |
| `ts` | whole number | The server's time, in seconds since 1970 (UTC) |

```
[SH] ev * order_result {"ts":1798000012,"order":"o1798000010-5","done":false,"reason":"insufficient","msg":"costs 900, you have 120"}
```

<a id="event-onmirrored"></a>

### `<name>`

What the service wrote with `log`.

`ev * <name> {json}`, with the name and JSON of the command `log`. These are the names our workbench uses; your program can have others. They have no `ts`.

| Name | When |
| --- | --- |
| `ledger` | a player's points changed |
| `admin` | an admin did something in the tab Admin |
| `bounty` | a player put a bounty on somebody |
| `bounty_claimed` | somebody got a bounty |
| `points_denied` | a kill or hit that paid nothing, and why |
| `suspect` | players who may be trading kills |
| `regender` | a dino was replaced by a copy of the other sex |

One of these:

- [ledger](#shape-logledger)
- [admin](#shape-logadmin)
- [bounty](#shape-logbounty)
- [bounty_claimed](#shape-logbountyclaimed)
- [points_denied](#shape-logpointsdenied)
- [suspect](#shape-logsuspect)
- [regender](#shape-logregender)

```
[SH] ev * ledger {"seq":41,"player":123456789,"delta":-260,"balance":990,"source":"buy","ref":"o1798000010-4","note":"750 x Metal Ingot","hash":"0f3c9a7be1d24458"}
```

<a id="event-onunknowncommand"></a>

### `panel unknown command`

The panel of a player and the mod on the server don't fit together, or the game was changed.

A plain line, no event and no JSON.

text: The name of what was sent

```
[SH] panel unknown command SomethingElse
```

<a id="shapes"></a>

## Shared parts

<a id="shape-cataloguerows"></a>

### Rows of the catalogue

Rows with `;` between them, cells with `~` between them. A cell never holds `;` or `~`; leave out commas too, and keep to ASCII. Cells at the end may be left out. The panel searches in the name, the detail and the last cell.

Which kind of goods a tab has is up to the service: an order only brings back the number of the row. The tabs differ in what the panel lets the player choose:

| Tabs | The player chooses |
| --- | --- |
| `weapon` `armor` `saddle` | stacks, quality, blueprint. Price × `qmul` × `bpmul` × stacks |
| `resource` `bounty` `admin` | stacks |
| `dino` | sex, extra stats |
| `service` `bounty` `admin` | the text field goes along as `name` |

text

##### Row

One thing for sale

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `number` | Your number for this row: it comes back in the order. Empty: only to read, no Buy | `\d*` |
| `name` | What it is called | `.+` |
| `price` | Points for one | `\d+` |
| `amount` | A number: "750 per stack" (nothing for 1). Any other text is shown as it is, `-` for nothing | `.*` |
| `detail` | A tier (`starter_only` `starter` `medium` `raider` `explorer` `advanced` `endgame` `alpha` `untameable`): shown as its name and one to five stars. Any other text is shown as it is, `-` for nothing | `.*` |
| `prompt` | The label of the text field. Only rows with one have the field | `.*` |
| `variants` | From 0.10, for dinos: up to six to choose from, `\|` between: `<label>:<number>:<price>:<level>`. The number ordered is that of the chosen one | `([^:\|]+:\d+:\d+:[^:\|]*(\\|[^:\|]+:\d+:\d+:[^:\|]*)*)?` |
| `words` | More words for the search | `.*` |

```
0~Metal Ingot~260~750~medium
```

<a id="shape-picturerows"></a>

### Rows of pictures

Rows with `;` between them **and one before the first and behind the last**: the panel looks for `;p<number>~`.

text

##### Row

The picture of a row

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `row` | `p` and the number of the row | `p\d+` |
| `picture` | A class of an item: its own picture. `!` + a texture. `!!` + a dark line drawing: it gets a light disc. `=` + another row's number: the same picture as that row. `@P/` stands for `/Game/PrimalEarth/CoreBlueprints/`, `@U/` for `/Game/PrimalEarth/UI/`, `@G/` for `/Game/`. Without a dot in it, the panel adds `.<name>_C` to a class and `.<name>` to a texture | `(=\d+\|!{0,2}(@[PUG]/\|/)[^,"\s]+)` |

```
p0~@P/Resources/PrimalItemResource_MetalIngot
```

<a id="shape-statementrows"></a>

### Rows of My points

Newest first, `;` between. Under a line for each day come its entries.

text

##### \#

A day

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `#` | `#` |
| `day` | Its name | `.+` |
|  | Empty |  |
| `spent` | Points spent that day, with `-`; empty for none | `(-\d+)?` |
| `added` | Points added that day, with `+`; empty for none | `(\+\d+)?` |
|  | Empty |  |

```
#~Tue 29 Dec~~-260~+500~
```

##### Row

An entry

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `icon` | The number of a row of the catalogue (its picture), or `*` + an icon | `(\*[a-z]+\|\d+)` |
| `title` | What it was | `.+` |
| `detail` | More about it | `.*` |
| `change` | Points, always with `+` or `-` | `[+-]\d+` |
| `time` | Time of day | `\d\d:\d\d` |
| `balance` | Points afterwards | `-?\d+` |

```
*kill~Killed Bo~~+500~13:58~1250
```

<a id="shape-icons"></a>

### Icons

The mod has these pictures of its own; write `*` in front where a cell asks for a picture or icon.

`kill` \| `hurt` \| `died` \| `tame` \| `boss` \| `win` \| `bounty` \| `time` \| `login` \| `gift` \| `back` \| `aim` \| `find` \| `buy` \| `fire` \| `ratio` \| `earned` \| `drop` \| `hammer` \| `bolt` \| `shield` \| `wind` \| `heart` \| `cold` \| `heat` \| `food` \| `weight` \| `egg` \| `dna` \| `ok` \| `shop`

<a id="shape-bookbuy"></a>

### buy: the market

In all windows every row **ends** in `;`, cells have `~` between them, and the first cell is the kind of row. A *picture* is the number of a row of the catalogue, a class as in the pictures of the catalogue, `*` + an icon, or empty. A *quality* is 0 (Primitive) to 5 (Ascendant), or empty for what has none.

For everybody. The oldest offer first.

text

##### x

Nothing here. Alone in the book

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `x` | `x` |
| `why` | What the window says | `.+` |

```
x~The market is closed right now.
```

##### b

An offer

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `b` | `b` |
| `offer` | Its number | `\S+` |
| `picture` | A picture | `[^\s,"]*` |
| `name` | What it is, with the amount: "Metal Ingot x80" | `.+` |
| `quality` | 0 to 5 or empty | `[0-5]?` |
| `stat` | "Damage 168%", "Armour 98.4" | `.*` |
| `durability` | "84 of 120" | `.*` |
| `against` | Against the shop's price: "+8%", "-20%" | `([+-]?\d+%)?` |
| `price` | Points for all of it | `\d+` |
| `shop price` | What the shop asks for as many | `\d*` |
| `ends` | "7 days" | `.*` |
| `blueprint` | 1 or empty | `1?` |
| `best` | A number to sort by "Best" | `-?\d+` |

```
b~m12~0~Metal Ingot x80~~Resource~~+8%~30~28~7 days~~0
```

<a id="shape-booksell"></a>

### sell: what a player can sell, and their offers

Own. A long list may come in turns: each time page 1 says how many pages are there by now.

text

##### h

Head, always first

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `h` | `h` |
| `days` | How long an offer stands | `[\d.]+` |
| `why not` | Why nothing can be sold; empty when it can | `.*` |
| `used` | Offers they have | `\d+` |
| `most` | Offers they may have; empty for no limit | `\d*` |

```
h~7~~2~10
```

##### c

Something they carry

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `c` | `c` |
| `item` | Your number for it; it comes back in the order | `\S+` |
| `picture` | A picture | `[^\s,"]*` |
| `name` | What it is | `.+` |
| `quality` | 0 to 5 or empty | `[0-5]?` |
| `stat` | As with an offer | `.*` |
| `durability` | As with an offer | `.*` |
| `amount` | How many | `\d+` |
| `shop price` | The shop's price of one; empty when it isn't sold there | `[\d.e+-]*` |
| `sold as` | The quality that price is for | `[A-Za-z]*` |
| `like it` | How many like it are on the market | `\d*` |
| `from` | The cheapest of those for each piece | `[\d.e+-]*` |
| `to` | The dearest | `[\d.e+-]*` |
| `blueprint` | 1 or empty | `1?` |

```
c~k3f9x2~0~Metal Ingot~~Resource~~80~0.346667~~2~0.3~0.5
```

##### o

An offer of theirs, or something bought that waits for room

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `o` | `o` |
| `offer` | Its number | `\S+` |
| `picture` | A picture | `[^\s,"]*` |
| `name` | What it is | `.+` |
| `quality` | 0 to 5 or empty | `[0-5]?` |
| `about` | "5 days left" | `.*` |
| `state` | `s` For sale, `w` On its way, `p` Paid, `c` To collect, `n` Waiting for you, `m` One moment | `[swpcnm]` |
| `price` | Points | `\d*` |
| `button` | `b` Take back, `c` Collect, or none | `[bc]?` |

```
o~m12~0~Metal Ingot x80~~5 days left~s~30~b
```

<a id="shape-bookwanted"></a>

### wanted: what players ask for

`x` and `w` for everybody; `h`, `b` and `m` own.

text

##### x

Nothing here. Alone in the book

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `x` | `x` |
| `why` | What the window says | `.+` |

```
x~The market is closed right now.
```

##### w

Something wanted

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `w` | `w` |
| `wanted` | Its number | `\S+` |
| `picture` | A picture | `[^\s,"]*` |
| `name` | What is wanted | `.+` |
| `quality` | At least this quality | `[0-5]?` |
| `what else` | What it must have, `\|` between: "Female\|Level 200" | `.*` |
| `open` | How many are still wanted | `\d+` |
| `of` | Of how many | `\d+` |
| `points` | For all that are still wanted | `\d+` |
| `ends` | "6 days" | `.*` |
| `blueprint` | 1 or empty | `1?` |
| `dino` | 1 or empty | `1?` |
| `against` | Against the shop's price: "+8%", "-20%" | `([+-]?\d+%)?` |

```
w~w7~0~Metal Ingot~~~500~500~1000~6 days~~~+45%
```

##### h

Head of their own

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `h` | `h` |
| `used` | How many they ask for now | `\d+` |
| `most` | How many they may ask for; empty for no limit | `\d*` |
| `days` | How long that stands | `[\d.]*` |
| `dinos` | 1 when dinos can be asked for | `1?` |
| `together` | The points for everything they can bring now | `\d*` |

```
h~0~5~7~~360
```

##### b

Something wanted that they carry: the cells of `w`, and three more

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `b` | `b` |
| `wanted` | Its number | `\S+` |
| `picture` | A picture | `[^\s,"]*` |
| `name` | What is wanted | `.+` |
| `quality` | At least this quality | `[0-5]?` |
| `what else` | As with `w`. For a dino: what the one in this cryopod is, "Level 41\|Female" | `.*` |
| `open` | How many are still wanted | `\d+` |
| `of` | Of how many | `\d+` |
| `points` | For all that are still wanted | `\d+` |
| `ends` | "6 days" | `.*` |
| `blueprint` | 1 or empty | `1?` |
| `dino` | 1 or empty | `1?` |
| `against` | Against the shop's price: "+8%", "-20%" | `([+-]?\d+%)?` |
| `have` | How many they can bring | `\d+` |
| `points for all` | The points for all of what was asked | `\d+` |
| `cryopod` | Only for a dino: your number of the cryopod, for the order | `\S+` |

```
b~w7~0~Metal Ingot~~~500~500~1000~6 days~~~+45%~180~1000
```

##### m

What they asked for themselves

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `m` | `m` |
| `wanted` | Its number | `\S+` |
| `picture` | A picture | `[^\s,"]*` |
| `name` | What is wanted | `.+` |
| `quality` | 0 to 5 or empty | `[0-5]?` |
| `what else` | As with `w` | `.*` |
| `came` | How many came | `\d+` |
| `way` | How many are on their way | `\d+` |
| `of` | Of how many | `\d+` |
| `points` | Points still set aside | `\d+` |
| `left` | "6 days" | `.*` |
| `state` | `o` stands, `e` ended | `[oe]` |

```
m~w7~0~Metal Ingot~~~180~0~500~640~6 days~o
```

<a id="shape-bookask"></a>

### ask: what can be asked for

Own: the rows `h` and `m` of `wanted`.

**From 0.13 the player searches.** The panel looks at `ask:<typed>`: what is in the search field, in small letters, with `_` for a space and without what means something in a line. `ask:` means less than 3 letters: only the own rows count then. For everybody goes `g_ask:<typed>_<page>`: a row `q`, then the rows `i` of what was found. The panel shows them in your order, 24 a page. Many searches make many pages: throw old ones away with `gone=1`.

Before 0.13 the panel looks at `ask` and searches itself: send `x` and `i` of everything, sorted by name, items first.

text

##### x

Nothing here. Alone in the book

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `x` | `x` |
| `why` | What the window says | `.+` |

```
x~The market is closed right now.
```

##### q

What was searched for, from 0.13

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `q` | `q` |
| `typed` | The part of the view after `ask:` | `[^~;]*` |

```
q~rex
```

##### i

Something that can be asked for

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `i` | `i` |
| `id` | What comes back in the order | `\S+` |
| `picture` | A picture | `[^\s,"]*` |
| `name` | What it is called | `.+` |
|  | Empty |  |
|  | Empty |  |
| `price` | The shop's price of one | `[\d.e+-]*` |
| `sort` | `g` has a quality, `d` a dino, or empty | `[gd]?` |
| `price in short` | The same price to show, when it is below 10 and not whole | `[\d.]*` |

```
i~0~0~Metal Ingot~~~0.3467~~0.35
```

##### h

Head of their own

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `h` | `h` |
| `used` | How many they ask for now | `\d+` |
| `most` | How many they may ask for; empty for no limit | `\d*` |
| `days` | How long that stands | `[\d.]*` |
| `dinos` | 1 when dinos can be asked for | `1?` |
| `together` | The points for everything they can bring now | `\d*` |

```
h~0~5~7~~360
```

##### m

What they asked for themselves

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `m` | `m` |
| `wanted` | Its number | `\S+` |
| `picture` | A picture | `[^\s,"]*` |
| `name` | What is wanted | `.+` |
| `quality` | 0 to 5 or empty | `[0-5]?` |
| `what else` | As with `w` | `.*` |
| `came` | How many came | `\d+` |
| `way` | How many are on their way | `\d+` |
| `of` | Of how many | `\d+` |
| `points` | Points still set aside | `\d+` |
| `left` | "6 days" | `.*` |
| `state` | `o` stands, `e` ended | `[oe]` |

```
m~w7~0~Metal Ingot~~~180~0~500~640~6 days~o
```

<a id="shape-bookdinosbuy"></a>

### dbuy: dinos on the market

For everybody. `h`, then a row `s` for each species, the cheapest first, then the offers. Nobody sees who sells a dino or what it is called.

text

##### x

Nothing here. Alone in the book

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `x` | `x` |
| `why` | What the window says | `.+` |

```
x~The market is closed right now.
```

##### h

Head

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `h` | `h` |
| `dinos` | How many | `\d+` |
| `species` | How many | `\d+` |

```
h~2~1
```

##### s

A species

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `s` | `s` |
| `species` | Its key | `\S+` |
| `picture` | A picture | `[^\s,"]*` |
| `name` | What it is called | `.+` |
|  | Empty |  |
| `offers` | How many | `\d+` |
| `from` | The lowest price | `\d+` |
| `shop price` | Empty when the shop doesn't sell it | `\d*` |

```
s~Raptor_Character_BP~31~Raptor~~2~250~800
```

##### e

An offer

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `e` | `e` |
| `species` | Key of its species | `\S+` |
| `offer` | Its number | `\S+` |
| `level` | Its level | `\d+` |
|  | Empty |  |
| `sex` | "Female", "Male\|Baby 40%" | `(Female\|Male)(\\|Baby \d+%)?` |
| `stats` | Health, stamina, oxygen, food, weight, melee, `\|` between: `<points>:<of these from mutations>:<length of the bar, 0-1>:<part of it that it was born with, 0-1>` | `(\d+:\d+:[\d.e-]+:[\d.e-]+)(\\|\d+:\d+:[\d.e-]+:[\d.e-]+){5}` |
| `about` | Mutations (mother + father), imprint, traits, mating, saddle, ends, `\|` between; `-` for nothing | `[^\|]+(\\|[^\|]+){5}` |
| `price` | Points | `\d+` |
| `against` | Against the shop's price: "+8%", "-20%" | `([+-]?\d+%)?` |
| `health` | Points in health, to sort by | `\d+` |
| `melee` | Points in melee | `\d+` |
| `weight` | Points in weight | `\d+` |
| `colours` | Up to six, `\|` between: `<red>:<green>:<blue>`, 0 to 1, linear | `([\d.]+:[\d.]+:[\d.]+(\\|[\d.]+:[\d.]+:[\d.]+)*)?` |

```
e~Raptor_Character_BP~m31~17~~Female~16:6:0.267:0.625|0:0:0:0|0:0:0:0|0:0:0:0|0:0:0:0|0:0:0:0~0|0%|Vampiric 3|Ready|-|in 5 days~250~-69%~16~0~0~1:0.2:0.2
```

<a id="shape-bookdinossell"></a>

### dsell: the dinos a player can sell

Own: the dinos in cryopods they carry, and their offers.

text

##### h

Head

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `h` | `h` |
| `days` | How long an offer stands | `[\d.]+` |
| `why not` | Why nothing can be sold | `.*` |
| `used` | Offers they have | `\d+` |
| `most` | Offers they may have | `\d*` |
| `reading` | 1 while more cryopods are still being read | `1?` |

```
h~5~~0~5~
```

##### c

A dino in a cryopod

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `c` | `c` |
| `item` | Your number of the cryopod | `\S+` |
| `picture` | A picture | `[^\s,"]*` |
| `species` | What it is | `.+` |
|  | Empty |  |
| `line` | "Lvl 41\|Female\|2 mutations" | `.+` |
|  | Empty |  |
| `amount` | Always 1 | `1` |
| `shop price` | Empty when the shop doesn't sell it | `\d*` |
|  | Empty |  |
| `like it` | How many of its species are on the market | `\d*` |
| `from` | The cheapest of those | `\d*` |
| `to` | The dearest | `\d*` |
|  | Empty |  |
| `its name` | The name its owner gave it. Buyers don't see it | `.*` |
| `stats` | "HP 40\|Stam 0\|..." | `.+` |
| `extra` | Imprint, traits, saddle, `\|` between | `.*` |
| `colours` | As in `dbuy` | `.*` |

```
c~a81kq0~31~Raptor~~Lvl 41|Female~~1~800~~1~250~250~~Rosie~HP 40|Stam 0|Oxy 0|Food 0|Weight 0|Melee 0~Imprint 0%~1:0.2:0.2
```

##### o

An offer of theirs, or something bought that waits for room

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `o` | `o` |
| `offer` | Its number | `\S+` |
| `picture` | A picture | `[^\s,"]*` |
| `name` | What it is | `.+` |
| `quality` | 0 to 5 or empty | `[0-5]?` |
| `about` | "5 days left" | `.*` |
| `state` | `s` For sale, `w` On its way, `p` Paid, `c` To collect, `n` Waiting for you, `m` One moment | `[swpcnm]` |
| `price` | Points | `\d*` |
| `button` | `b` Take back, `c` Collect, or none | `[bc]?` |

```
o~m12~0~Metal Ingot x80~~5 days left~s~30~b
```

<a id="shape-bookboard"></a>

### week, wipe: leaderboards

This week, and since the wipe. `p`, `t` and `l` for everybody; `m` own.

text

##### p

The prize of a board

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `p` | `p` |
| `board` | Key of the board | `\w+` |
| `prize` | What the window says | `.+` |

```
p~kills~First three on Monday: 1000 - 500 - 250 points
```

##### t

A board

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `t` | `t` |
| `board` | Its key | `\w+` |
| `name` | What it is called | `.+` |
| `counts` | What counts | `.*` |
| `icon` | `*` + an icon | `\*[a-z]+` |
| `title` | Its whole title | `.*` |

```
t~kills~Kills~kills of players~*died~Kills this week
```

##### l

A line of a board, ten at most

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `l` | `l` |
| `board` | Key of the board | `\w+` |
| `rank` | Place | `\d+` |
| `name` | The player | `.*` |
| `value` | As shown | `.+` |
| `share` | Part of the first one's value, 0 to 1: the length of the bar | `-?[\d.]+` |

```
l~kills~1~Ann~12~1.00
```

##### m

The player's own place

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `m` | `m` |
| `board` | Key of the board | `\w+` |
| `place` | Their rank | `\d+` |
| `value` | As shown | `.+` |
| `hint` | "3 more for place 2" | `.*` |
| `line` | Which line of the board is theirs, from 1; empty when they aren't among those shown | `\d*` |

```
m~kills~3~9~3 more for place 2~3
```

<a id="shape-bookdeaths"></a>

### deaths: last deaths

Own. What still has something comes first.

text

##### h

Head

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `h` | `h` |
| `stay` | Minutes things stay | `\d+` |
| `wait` | Minutes to wait after a kill by a player | `\d+` |
| `where price` | Points for "Where" | `\d+` |

```
h~30~5~10
```

##### d

A death. Before 0.10 all of them, from 0.10 those with something left

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `d` | `d` |
| `icon` | `*` + an icon | `\*[a-z]+` |
| `who` | Who or what did it | `.*` |
| `how` | How and when | `.*` |
| `items` | How many things are left; empty for a death with nothing left | `\d*` |
| `left` | Seconds until they are gone | `\d*` |
| `bag` | Your number of the body, for the order | `\S*` |
| `wait` | Seconds until it can be brought | `\d*` |
| `price` | Points for bringing it | `\d*` |
| `why not` | Why it can't be brought | `.*` |
| `place` | Where it is, once they paid to know | `.*` |
| `fit` | How many of the things they can carry now; empty for all | `\d*` |

```
d~*tame~A Raptor~wild level 40 - 5 min ago~12~1500~8841~~100~~~
```

##### e

A death with nothing left, from 0.10

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `e` | `e` |
| `icon` | `*` + an icon | `\*[a-z]+` |
| `who` | Who or what did it | `.*` |
| `how` | How | `.*` |
| `when` | "3 h ago" | `.*` |

```
e~*died~You fell~~yesterday
```

<a id="shape-booktraits"></a>

### traits: gene scanners with a trait of your choice

For everybody. The panel works the price out itself: *base* × *times*, half a point goes up, at least 1; then × 2 for level 2 and × 4 for level 3.

text

##### x

Nothing here. Alone in the book

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `x` | `x` |
| `why` | What the window says | `.+` |

```
x~The market is closed right now.
```

##### d

A dino

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `d` | `d` |
| `class` | Comes back in the order | `\S+` |
| `picture` | A picture | `[^\s,"]*` |
| `name` | What it is called | `.+` |
|  | Empty |  |
|  | Empty |  |
| `base` | Points before the kind of trait counts | `\d+` |

```
d~Rex_Character_BP_C~52~Rex~~~600
```

##### t

A trait

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `t` | `t` |
| `trait` | Comes back in the order | `\w+` |
| `icon` | `*` + an icon | `\*[a-z]+` |
| `name` | What it is called | `.+` |
|  | Empty |  |
| `does` | What it does | `.+` |
| `times` | What the base is multiplied by | `[\d.]+` |
| `level 1` | What level 1 gives | `.+` |
| `level 2` | What level 2 gives | `.+` |
| `level 3` | What level 3 gives | `.+` |
| `group` | The kind of trait | `[a-z]+` |

```
t~Vampiric~*drop~Vampiric~~Damage dealt comes back as health~1~up to 5%~up to 7.5%~up to 10%~fighting
```

<a id="shape-bookrepair"></a>

### repair: worn gear

Own. The worst first.

text

##### h

Head

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `h` | `h` |
| `wait` | Seconds until a repair is possible | `\d+` |
| `worn price` | Points for what is worn or on the hotbar | `\d+` |
| `all price` | Points for everything | `\d+` |
| `worn` | Pieces worn or on the hotbar | `\d+` |
| `all` | Pieces | `\d+` |

```
h~0~12~20~2~3
```

##### r

A piece

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `r` | `r` |
| `worn` | 1: worn or on the hotbar, 0: not | `[01]` |
| `picture` | A picture | `[^\s,"]*` |
| `name` | What it is | `.+` |
| `quality` | 0 to 5 or empty | `[0-5]?` |
| `has` | Durability | `\d+` |
| `of` | Durability when whole | `\d+` |

```
r~1~14~Flak Chestpiece~0~0~100
```

<a id="shape-bookextras"></a>

### extras: crafting switch and chibi

Own.

text

##### s

Head, always first

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `s` | `s` |
| `on` | 1: all level points are in crafting, 0: not, empty: there is no switch | `[01]?` |
| `skill` | Crafting skill in % | `\d*` |
| `skill then` | The same after the switch; empty when it is on | `\d*` |
| `weight` | Most weight | `\d*` |
| `weight then` | After the switch | `-?\d*` |
| `health` | Most health | `\d*` |
| `health then` | After the switch | `-?\d*` |
| `chibis` | 1: there is the part for chibis | `[01]` |

```
s~0~120~270~150~100~200~100~1
```

##### m

Their own chibi

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `m` | `m` |
| `picture` | A picture | `[^\s,"]*` |
| `name` | What it is | `.+` |
| `level` | Its level | `\d+` |
| `with you` | 1: they carry it, 0: not | `[01]` |
| `seen` | When it was last seen | `.*` |

```
m~@P/Items/Armor/Skin/ChibiDinos/PrimalItemSkin_ChibiDino_Rex~Chibi-Rex~3~0~12 min ago
```

##### c

A chibi they carry

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `c` | `c` |
| `id` | Your number for it, for the order | `\S+` |
| `picture` | A picture | `[^\s,"]*` |
| `name` | What it is | `.+` |
| `level` | Its level | `\d+` |
| `xp` | Its experience | `\d+` |
| `theirs` | 1: their own chibi, 0: not | `[01]` |

```
c~771~@P/Items/Armor/Skin/ChibiDinos/PrimalItemSkin_ChibiDino_Rex~Chibi-Rex~3~600000~1
```

<a id="shape-bookrecolor"></a>

### recolor: the dino beside them

Own. The panel opens it for a row of the tab `service` whose cell for the text field says `*recolor`.

text

##### d

The dino

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `d` | `d` |
| `dino` | Its number, for the order | `\S+` |
| `name` | Its name | `.*` |
| `species` | What it is | `.+` |
| `level` | Its level | `\d+` |
| `colours` | The colour numbers of its six parts, dots between; 0 is none | `\d+(\.\d+){5}` |
| `unused` | Parts this species shows no colour on, as digits 0 to 5 | `[0-5]*` |
| `price` | Points | `\d+` |

```
d~771~Fang~Direwolf~75~41.0.0.0.57.86~123~300
```

##### x

No dino

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `x` | `x` |
| `why` | What the window says | `.+` |

```
x~No dino near you
```

<a id="shape-bookheads"></a>

### heads: active bounties

For everybody: the head, the players and the bosses in any order; the panel sorts them by the last cell. Own: `m`, by which the panel knows the row about themselves. Who paid for a bounty is not in it.

text

##### c

Head, always first

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `c` | `c` |
| `where` | Number of the catalogue row that tells where a player is; empty: no button | `\d*` |
| `where price` | Its price | `\d*` |
| `least` | The least bounty; empty: no button to add one | `\d*` |
| `players` | How many rows `h` | `\d+` |
| `bosses` | How many rows `k` | `\d+` |

```
c~172~500~500~2~1
```

##### h

A player

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `h` | `h` |
| `player` | Their id | `\d+` |
| `online` | 1: online | `1?` |
| `name` | Their name | `.+` |
|  | Empty |  |
| `streak` | Kills or deaths in a row | `.*` |
| `left` | Until the first bounty on them ends | `.*` |
| `kill` | Points for the kill | `\d+` |
| `shop` | Points the shop adds | `\d+` |
| `players' bounties` | Points players put on them | `\d+` |
| `how many` | How many bounties those are | `\d+` |
|  | Empty |  |
| `sum` | All points, to sort by | `\d+` |

```
h~7~1~Nova~~11 kills in a row~5 h~300~700~2600~3~~3600
```

##### k

A boss

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `k` | `k` |
| `boss` | Your number for it | `\S+` |
|  | Empty |  |
| `name` | Its name | `.+` |
|  | Empty |  |
|  | Empty |  |
| `level` | Its level | `\d+` |
| `lat` | Where it was seen | `-?[\d.]*` |
| `lon` | Where it was seen | `-?[\d.]*` |
| `map` | The part of the map | `.*` |
| `seen` | When | `.*` |
|  | Empty |  |
| `points` | Points for killing it, to sort by | `\d+` |

```
k~1~~Old Scarface~~~480~44.1~61.8~~10 min ago~~8000
```

##### m

Who is looking

| Cell | Meaning | Looks like |
| --- | --- | --- |
| `kind` | `m` | `m` |
| `player` | Their id | `\d+` |

```
m~8
```

<a id="shape-orderpanel"></a>

### what=panel: Buy on a tab of the catalogue

The panel always sends `stacks`, `quality` and `bp`, also where they mean nothing.

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number<br>0 or more | The survivor's number on the server (LinkedPlayerID), not the platform account |
| `what` | `panel` |  |
| `id` | text | The number of the row, or of the chosen variant |
| `stacks` *(not always)* | text | How many stacks |
| `quality` *(not always)* | text | 0 (Primitive) to 5 (Ascendant) |
| `bp` *(not always)* | `0` \| `1` | A blueprint |
| `name` *(not always)* | text | What the player typed in the text field. Tabs `service`, `bounty` and `admin` |
| `t` *(not always)* | text | *(0.14)* The button Where of the tab Active Bounties: `player` of a row `h`, in place of a typed name |
| `female` *(not always)* | `0` \| `1` | Tab `dino`: the sex; missing for any |
| `stats` *(not always)* | text | Tab `dino`: extra stats from `psplit`, such as `HEALTH:10,MELEE_DAMAGE:10` |

<a id="shape-orderlook"></a>

### what=look: a window is open

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number<br>0 or more | The survivor's number on the server (LinkedPlayerID), not the platform account |
| `what` | `look` |  |
| `view` | `buy` \| `sell` \| `deaths` \| `week` \| `wipe` \| `traits` \| `repair` \| `extras` \| `wanted` \| `ask` \| `dbuy` \| `dsell` \| `recolor` \| `heads` \| `none` or text | The view, or `none` when the player stops looking. From 0.13 `ask:` with what was typed in the search field |

<a id="shape-ordermarket"></a>

### what=market: the player market

| do | Fields | What |
| --- | --- | --- |
| `buy` | id | buy this offer |
| `sell` | id, n, price | put up something they carry (`item` of a row `c`) |
| `back` | id | take an offer back, or collect it |
| `ask` | id, n, price, and q, bp, stat for gear, or dino, sex, lvl, pts, whole, grown for a dino | ask for something (`id` of a row `i`), from 0.11 |
| `unask` | id | end what they asked for, from 0.11 |
| `bring` | id, n, item | bring something wanted, from 0.11 |

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number<br>0 or more | The survivor's number on the server (LinkedPlayerID), not the platform account |
| `what` | `market` |  |
| `do` | `buy` \| `sell` \| `back` \| `ask` \| `unask` \| `bring` |  |
| `id` | text | The offer, item or wanted |
| `n` *(not always)* | text | How many |
| `price` *(not always)* | text | Points for all of it, as typed |
| `item` *(not always)* | text | `bring`: which cryopod |
| `q` *(not always)* | text | `ask`: at least this quality |
| `bp` *(not always)* | `1` | `ask`: a blueprint |
| `stat` *(not always)* | text | `ask`: at least so much damage in % or armour |
| `dino` *(not always)* | `1` | `ask`: a dino |
| `sex` *(not always)* | `f` \| `m` |  |
| `lvl` *(not always)* | text | At least this level |
| `pts` *(not always)* | text | At least so many points in these stats: `HEALTH:40,MELEE_DAMAGE:50,`. The panel leaves a comma at the end, and sends it empty for none |
| `whole` *(not always)* | `1` | Not neutered |
| `grown` *(not always)* | `1` | Grown up |

<a id="shape-orderbag"></a>

### what=bag: last deaths

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number<br>0 or more | The survivor's number on the server (LinkedPlayerID), not the platform account |
| `what` | `bag` |  |
| `do` | `where` \| `bring` | Say where it is, or bring the things |
| `id` | text | `bag` of a row `d` |

<a id="shape-ordertrait"></a>

### what=trait: a gene scanner with one trait

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number<br>0 or more | The survivor's number on the server (LinkedPlayerID), not the platform account |
| `what` | `trait` |  |
| `dino` | text | `class` of a row `d` |
| `t` | text | `trait` of a row `t` |
| `l` | `1` \| `2` \| `3` | Level |
| `p` *(not always)* | text | The price the panel showed. Refuse when yours is higher, never take it as the price |

<a id="shape-orderrepair"></a>

### what=repair: repair gear

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number<br>0 or more | The survivor's number on the server (LinkedPlayerID), not the platform account |
| `what` | `repair` |  |
| `all` | `0` \| `1` | 0: what is worn or on the hotbar, 1: everything |
| `p` *(not always)* | text | The price the panel showed. Refuse when yours is higher, never take it as the price |

<a id="shape-orderrecolor"></a>

### what=recolor: new colours for a dino

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number<br>0 or more | The survivor's number on the server (LinkedPlayerID), not the platform account |
| `what` | `recolor` |  |
| `dino` | text | `dino` of the row `d` |
| `c` | text | The colour numbers of all six parts, dots between |
| `p` *(not always)* | text | The price the panel showed. Refuse when yours is higher, never take it as the price |

<a id="shape-orderextras"></a>

### what=extras: crafting switch and chibi

One of `craft`, `mine`, `back`, or `from` and `to`.

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number<br>0 or more | The survivor's number on the server (LinkedPlayerID), not the platform account |
| `what` | `extras` |  |
| `craft` *(not always)* | `0` \| `1` | All level points in crafting or not |
| `mine` *(not always)* | text | This chibi is theirs from now on |
| `back` *(not always)* | `1` | Bring their chibi back |
| `from` *(not always)* | text | Move the experience of this chibi |
| `to` *(not always)* | text | ... to this one |

<a id="shape-orderitem"></a>

### what=item: an item (not from the panel)

This and the kinds below never come from the panel. Our workbench takes them from its own tools and tests; your service can leave them out.

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number<br>0 or more | The survivor's number on the server (LinkedPlayerID), not the platform account |
| `what` | `item` |  |
| `key` *(not always)* | text | Key in the catalogue: `<tab>\|<class path>` |
| `id` *(not always)* | text | Instead of `key`: the number of the row |
| `stacks` *(not always)* | text | How many stacks |
| `quality` *(not always)* | text |  |
| `bp` *(not always)* | `0` \| `1` |  |

<a id="shape-orderkit"></a>

### what=kit: a kit (not from the panel)

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number<br>0 or more | The survivor's number on the server (LinkedPlayerID), not the platform account |
| `what` | `kit` |  |
| `kit` | text | Key of the kit |

<a id="shape-orderdino"></a>

### what=dino: a dino (not from the panel)

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number<br>0 or more | The survivor's number on the server (LinkedPlayerID), not the platform account |
| `what` | `dino` |  |
| `key` | text | Class path, or `tier:<tier>` for a random one |
| `wild` *(not always)* | `0` \| `1` | Wild, next to the player |
| `female` *(not always)* | `0` \| `1` |  |
| `stats` *(not always)* | text | Extra points: `HEALTH:10,MELEE_DAMAGE:5` |

<a id="shape-orderservice"></a>

### what=service: something done to a dino (not from the panel)

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number<br>0 or more | The survivor's number on the server (LinkedPlayerID), not the platform account |
| `what` | `service` |  |
| `kind` | `recolor` \| `rename` \| `neuter` \| `traits` \| `imprint` \| `regender` |  |
| `dino` | text | Number of the dino |
| `colors` *(not always)* | text | `recolor`: a colour number for each region, commas between |
| `name` *(not always)* | text | `rename`: the new name |
| `traits` *(not always)* | text | `traits`: such as `Vampiric[0]`, commas between |

<a id="shape-orderlocate"></a>

### what=locate: find a wild dino (not from the panel)

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number<br>0 or more | The survivor's number on the server (LinkedPlayerID), not the platform account |
| `what` | `locate` |  |
| `cls` | text | Class |
| `min_level` *(not always)* | text | At least this level |

<a id="shape-orderlocatetame"></a>

### what=locate_tame: find a dino of the player's tribe (not from the panel)

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number<br>0 or more | The survivor's number on the server (LinkedPlayerID), not the platform account |
| `what` | `locate_tame` |  |
| `name` | text | Part of its name |

<a id="shape-orderbounty"></a>

### what=bounty: put a bounty on a player (not from the panel)

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number<br>0 or more | The survivor's number on the server (LinkedPlayerID), not the platform account |
| `what` | `bounty` |  |
| `target` | text | Number of that player |
| `amount` | text | Points |
| `note` *(not always)* | text |  |

<a id="shape-logledger"></a>

### ledger

| Name | Type | Meaning |
| --- | --- | --- |
| `seq` | whole number | Number of the entry |
| `player` | whole number |  |
| `delta` | whole number | The change |
| `balance` | whole number | Points afterwards |
| `source` | text | Why: `buy`, `refund`, `pvp_kill`, `admin` and so on |
| `ref` | text | What it belongs to, such as the order |
| `note` | text | Cut off when the line gets too long |
| `hash` | text | Start of the entry's checksum, which covers the entry before it too |

<a id="shape-logadmin"></a>

### admin

| Name | Type | Meaning |
| --- | --- | --- |
| `order` | text |  |
| `admin` | whole number |  |
| `what` | `grant` \| `take` \| `open` |  |
| `target` | whole number |  |
| `msg` | text |  |

<a id="shape-logbounty"></a>

### bounty

| Name | Type | Meaning |
| --- | --- | --- |
| `id` | whole number |  |
| `placer` | whole number |  |
| `target` | whole number |  |
| `amount` | whole number |  |

<a id="shape-logbountyclaimed"></a>

### bounty_claimed

| Name | Type | Meaning |
| --- | --- | --- |
| `id` | whole number |  |
| `killer` | whole number |  |
| `target` | whole number |  |
| `amount` | whole number |  |

<a id="shape-logpointsdenied"></a>

### points_denied

| Name | Type | Meaning |
| --- | --- | --- |
| `player` | whole number |  |
| `source` | text |  |
| `reason` | text |  |
| `ref` | text |  |

<a id="shape-logsuspect"></a>

### suspect

Either one `player` and a `detail`, or `players` and `kills` (reason `trade_pair`).

| Name | Type | Meaning |
| --- | --- | --- |
| `reason` | text |  |
| `player` *(not always)* | whole number |  |
| `detail` *(not always)* | text |  |
| `players` *(not always)* | list of whole number |  |
| `kills` *(not always)* | whole number |  |

<a id="shape-logregender"></a>

### regender

| Name | Type | Meaning |
| --- | --- | --- |
| `order` | text |  |
| `old` | text | The dino that went |
| `new` | text | The one that came |
| `player` | whole number |  |

## Errors

| Code | Meaning |
| --- | --- |
| `unknown_verb` | The mod doesn't know this command. The text is the command. |
| `bad_args` | An argument is missing, or the player of `open` or `order` is no number. The text says which. |
