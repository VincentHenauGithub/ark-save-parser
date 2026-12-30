# ArkparseShop

ArkparseShop is a points shop inside ARK: Survival Ascended. Players type `/shop` in the chat, look through your goods and click Buy. **The mod is only the window.** A program of your own runs the shop: it keeps the points, decides about each order and delivers. This page shows how to write that program in Python.

This page describes mod version **0.13.0**. Features that need a newer mod than the first ones say so, like *(0.9)*. Nothing here needs 0.12: what that version changes for you is under [Versions](#versions).

Not using Python? [asyncapi.md](asyncapi.md) describes every command, answer and event of the mod.

**Contents:** [Who does what](#who-does-what) · [Setup](#setup) · [The smallest shop](#the-smallest-shop) · [Examples](#examples) · [Sign of life](#sign-of-life) · [The catalogue](#the-catalogue) · [Points and messages](#points-and-messages) · [Orders](#orders) · [Delivering](#delivering) · [My points](#my-points) · [Windows](#windows) · [After a server restart](#after-a-server-restart) · [Methods](#methods) · [Limits](#limits) · [Testing without a server](#testing-without-a-server) · [Versions](#versions)

## Who does what

| The mod | Your program |
|---|---|
| Shows the shop, with search and pictures | Sends the catalogue: what is for sale, for how much |
| Shows each player their points | Keeps the points, and saves them |
| Writes each click into the game log as an order | Checks the order, takes the points, delivers |
| Shows your message to the player | Says how it ended |
| Closes the shop when your program is silent | Gives a sign of life |

The mod gives no goods, takes no points and saves nothing.

```mermaid
sequenceDiagram
    participant W as Player
    participant M as ArkparseShop mod
    participant P as Your program
    P->>M: catalogue, points, sign of life
    W->>M: /shop, then Buy
    M->>P: order o1798000010-4
    Note over P: check, take the points,<br/>deliver
    P->>M: new points and a message
    M->>W: "Received 200 x Metal Ingot"
    P->>M: done
```

## Setup

1. Add ArkparseShop to your server's mod list, [CurseForge](https://www.curseforge.com/) project `1872308`. To deliver with the client below, add ArkparseBridge too, project `1872293`. Restart the server.
2. Switch RCON on, with an admin password.
3. Connect. Both mods answer in the game log, and the server gives each line of it to one reader only. So use **one** `RconApi` for both, and let no other program read the log:

```python
from arkparse.api import RconApi
from arkparse.bridge import BridgeClient, RconTransport
from arkparse.shop import ShopClient

rcon = RconApi("your-host", 27020, "your-rcon-password")
shop = ShopClient(RconTransport(rcon))
bridge = BridgeClient(RconTransport(rcon))
print(shop.hello().mod)
```

## The smallest shop

It sells metal ingots, and runs against simulated servers, so you can try it right away. It is [ex_01_smallest_shop](../../../examples/shop/ex_01_smallest_shop.py):

```python
"""The smallest shop: sells one item, metal ingots, for points."""
import itertools
import time

from arkparse.bridge import BridgeClient, BridgeError, BridgeTimeout, ItemSpec
from arkparse.bridge.testing import FakeMod
from arkparse.classes import Classes
from arkparse.shop import ShopClient
from arkparse.shop.testing import FakeShop

PLAYER = 123456789  # the "id" from bridge.players()
PRICE, STACK = 260, 100

# Simulated servers, so this runs without a game.
server = FakeShop(players=[PLAYER])
shop = ShopClient(server)
bridge = BridgeClient(FakeMod(players=[PLAYER]))
# For a real server, use this instead, with one RconApi for both:
#   rcon = RconApi("your-host", 27020, "your-rcon-password")  # from arkparse.api
#   shop = ShopClient(RconTransport(rcon))                    # from arkparse.bridge
#   bridge = BridgeClient(RconTransport(rcon))

points = {PLAYER: 1000}  # a real shop keeps these in a file or database
handled = set()          # and these too
number = itertools.count(int(time.time()))  # goes on counting up after a restart

# The goods first, the list of tabs last. Row: number ~ name ~ price ~ amount in a stack
shop.push_state("cat_resource_1", rows=f"0~Metal Ingot~{PRICE}~{STACK}")
shop.push_state("cat", secs="resource:1", labs="Resources" + "|" * 18, qmul="1,1,1,1,1,1", bpmul="1", ver=next(number))
shop.push_state(PLAYER, points=points[PLAYER])


def buy(player, order):
    """Takes the points and gives the ingots. Returns whether it worked, a reason and a text."""
    stacks = order.get("stacks", "")
    if order["what"] != "panel" or order.get("id") != "0" or not stacks.isdecimal() or not 1 <= int(stacks) <= 50:
        return False, "bad_order", "That isn't for sale"
    cost, amount = PRICE * int(stacks), STACK * int(stacks)
    if points.get(player, 0) < cost:
        return False, "insufficient", f"That costs {cost}, you have {points.get(player, 0)}"
    points[player] -= cost
    try:
        failed = bridge.give(player, [ItemSpec(Classes.resources.Crafted.metal_ingot, quantity=amount)])["failed"]
    except BridgeTimeout:  # it may have arrived, so don't pay back blindly
        return False, "delivery_unknown", "The server didn't answer. An admin will look at it"
    except BridgeError:
        failed = True
    if failed:
        points[player] += cost
        return False, "refunded", "Not delivered, you have your points back"
    return True, "", f"Received {amount} x Metal Ingot"


def turn():
    shop.alive()  # at least every 75 seconds, or the shop closes
    for event in shop.events(timeout=1):
        if event.name != "order" or event.data["what"] == "look" or event.data["order"] in handled:
            continue
        order, player = event.data["order"], event.data["player"]
        handled.add(order)
        ok, reason, text = buy(player, event.data)
        shop.push_state(player, points=points.get(player, 0), msg=text, mseq=next(number))  # what the player sees
        if ok:
            shop.done(order, text)
        else:
            shop.reject(order, reason, text)
        print(order, text, "- points left:", points.get(player, 0))


server.place_order(PLAYER, "panel", id=0, stacks=2)  # on a real server the players click themselves
server.place_order(PLAYER, "panel", id=0, stacks=3)
turn()  # on a real server: while True: turn()
```

## Examples

| Example | Shows |
|---|---|
| [ex_01_smallest_shop](../../../examples/shop/ex_01_smallest_shop.py) | Selling one item for points |
| [ex_02_catalogue_and_points](../../../examples/shop/ex_02_catalogue_and_points.py) | A catalogue with several tabs and pictures, and the page My points |
| [ex_03_open_and_follow_orders](../../../examples/shop/ex_03_open_and_follow_orders.py) | Opening the shop for a player and following the orders |

## Sign of life

Call `alive()` every 15 seconds. After 75 seconds without one, the panel says "The shop is closed right now" and orders are dropped. The next `alive()` opens it again. If something takes long, such as sending a big catalogue, call it in between.

## The catalogue

You send texts with `push_state(name, ...)`. The mod keeps one text per name, and a new one replaces the whole old one, so always send all fields. Send them in this order:

1. The pages of each tab: `cat_<tab>_<page>`, with `rows`. Pages count from 1.
2. The pictures, if you want them: `cat_pic_<page>`, with `rows` *(0.5)*.
3. The list of tabs, `cat`, **last and with a new `ver`**. That makes the panels read everything again.

**A row** is `number~name~price~amount~detail`, with `;` between rows:

```
0~Metal Ingot~260~100~medium;1~Polymer~900~100~advanced
```

- `number` is yours to choose. It comes back in the order.
- `amount` is the size of a stack.
- `detail` is a tier, shown as stars (`starter`, `medium`, `advanced`, `endgame`, ...), or any text.
- Three more cells are possible: a text field, variants of a dino, words for the search. See [Rows of the catalogue](asyncapi.md#shape-cataloguerows).
- Keep `~`, `;` and commas out of names.

**A picture** is `p<number>~<class of an item>`. Here the text begins and ends with `;`. Textures and other rows' pictures work too, see [Rows of pictures](asyncapi.md#shape-picturerows).

**The list of tabs** has these fields. `maxq`, `want` and `dinos` are optional; there are [a few more](asyncapi.md#state):

| Field | Meaning |
|---|---|
| `secs` | `<tab>:<number of pages>`, with commas between |
| `labs` | The names on all tabs, with `\|` between, in the mod's fixed order. An empty name hides the tab |
| `qmul`, `bpmul` | What the price of weapons, armor and saddles is multiplied by, for each of the six qualities and for a blueprint |
| `ver` | Your mark for this catalogue |
| `maxq` | Most stacks in one order. Default 50 |
| `want`, `dinos` *(0.11)* | `1` shows the market's pages Wanted and dinos |

The order of the tabs: `resource`, `weapon`, `armor`, `saddle`, `kit`, `dino`, `wild`, `locate`, `service`, `bounty`, `me`, `admin`, `scanner`, `market`, `board`, `bag`, `trait`, `repair`, `extras`, `heads`. A mod before 0.14 knows the first 19, one before 0.10 the first 16, one before 0.9 the first 13. What you sell on a tab is up to you; the tab decides what the player can choose, such as quality on `weapon`.

## Points and messages

```python
shop.push_state(player, points=740, msg="Received 200 x Metal Ingot", mseq=1798000012)
```

- `player` is the `id` from `bridge.players()`. Each survivor has its own.
- `msg` is the line at the bottom of the panel. It shows only when `mseq` is another number than at the player's last click, so count up with each message, also after a restart of your program.
- `admin=1` shows the tab Admin to this player. It only shows it: check yourself who may do what.
- `offers` and `bodies` *(0.9)* are the numbers on the tabs of the market and of last deaths.

## Orders

Each click comes as an event `order`:

```python
for event in shop.events(timeout=1):
    if event.name == "order":
        print(event.data)
```

```
{'ts': 1798000010, 'order': 'o1798000010-4', 'player': 123456789, 'what': 'panel', 'id': '0', 'stacks': '2', 'quality': '0', 'bp': '0'}
```

| `what` | Meaning |
|---|---|
| `panel` | Buy on a tab of the catalogue. `id` is the number of the row |
| `look` | No order: the player has a window open and wants its pages. See [Windows](#windows) |
| `market`, `bag`, `trait`, `repair`, `extras` | A click in one of the windows |

What each one brings is in [asyncapi.md](asyncapi.md#event-onorder).

> [!WARNING]
> **Check everything in an order except `player`.** The player's number comes from the server. All the rest comes from the player's own game, and a changed game can send anything. So look up the price yourself, and check the number of the row, the stacks and the quality.

- Handle each order number once, and save it before you do anything. You may read a line twice.
- A player sees how it ended only through `push_state` with `msg` and `mseq`. `done(order, text)` and `reject(order, reason, text)` note it with the order, for `outcome(order)` and for other programs that read the log. `reason` is a short code of your own.
- A player can send 12 clicks at once, then one a second. The mod drops the rest.

## Delivering

The shop mod doesn't deliver. The smallest shop does it with ArkparseBridge: `bridge.give` for items; see the [bridge's README](../bridge/README.md) for dinos and more. Take the points first, then deliver:

| `bridge.give` | What to do |
|---|---|
| Returns, and `failed` is empty | Delivered. If the inventory got full, `short` says what is missing |
| `failed` isn't empty, or a `BridgeError` | Not delivered: give the points back |
| `BridgeTimeout` | **Unknown.** The items may have arrived. Look before you pay back or deliver again |

## My points

The tab `me` shows what a player earned and spent *(0.7)*. Send it as `cat_me_<page>_<player>`, pages 1 to 4, newest first:

```
#~Today~~-260~+500~;0~Metal Ingot~100 x~-260~14:05~740;*kill~Killed Bo~~+500~13:58~1000
```

- A day: `#~name~~spent~added~`.
- An entry: `picture~title~detail~change~time~points afterwards`. The picture is the number of a catalogue row, or `*` and one of the mod's [icons](asyncapi.md#icons).
- For a page that became empty, send `;`.
- The tab needs a name in `labs` and `me:1` in `secs`.

## Windows

The market, leaderboards, last deaths, traits, repair and extras are windows *(0.9 and later)*. Leave their tabs without a name in `labs` until your program can fill them.

While a window is open, an order with `what` `look` comes, again every 60 seconds, and one with `view` `none` when it closes. Send the pages of that `view` then. Their names and rows are under [a page of a window](asyncapi.md#state).

## After a server restart

The mod has forgotten everything, and the shop stays closed until the first `alive()`. The event `boot` tells you. Then send the catalogue, the points and the statements again. In case you missed it: `shop.cached_state("cat")` is empty, or has another `ver` than yours.

## Methods

`ShopClient` has:

| Method | Does |
|---|---|
| `hello()` | Version, map and commands of the mod |
| `alive()` *(0.6)* | Keeps the shop open. The mod doesn't answer |
| `push_state(name or player, ...)` | Sends a page, the list of tabs, or a player's points |
| `cached_state(name or player)` | Reads that back. All values are text |
| `open(player)` *(0.4)* | Opens the shop on a player's screen, within about a second. It doesn't check that they are online |
| `events(timeout=)` | What came in: `order`, `boot`, `opened` *(0.11)*, `order_result` |
| `done(order, msg)` | Notes that an order was delivered |
| `reject(order, reason, msg)` | Notes that it was refused or paid back |
| `outcome(order)` | How an order ended, for the last 300. `None` if it isn't known |
| `order(player, what, ...)` | Does what a click does, for tests and admin tools. Each call is a new order |
| `mirror(name, data)` | Writes an event of your own into the game log, for other programs that read it |

A `ShopError` means that the mod refused: `bad_args` (something is missing or wrong) or `unknown_verb` (this mod version doesn't know the command). A `BridgeTimeout`, from `arkparse.bridge`, means that no answer came. `ShopClient` takes the same options as `BridgeClient`, such as `timeout`. The other methods it has belong to the bridge; the shop mod doesn't know them.

## Limits

- A command is one line of at most 466 characters, and a space counts as three. Keep `rows` below about 300 characters and make more pages. What is too long raises `wire.WireError`; `msg` is cut by itself.
- Accented, Greek and Cyrillic letters arrive. Emoji and Chinese don't: replace them.

## Testing without a server

`FakeShop` stands in for the server and the mod:

```python
from arkparse.shop import ShopClient
from arkparse.shop.testing import FakeShop

server = FakeShop(players=[123456789])
shop = ShopClient(server)

server.place_order(123456789, "panel", id=0, stacks=2)   # the player clicks Buy
print([event.data["id"] for event in shop.events()])
```

It answers as the mod does, but it doesn't close without a sign of life and doesn't check what you send for the panel.

## Versions

- **0.13:** asking for something begins with a search: the panel looks at `ask:<typed>` and no longer at `ask`. `state` with `gone=1` throws a page away.
- **0.12:** a player's points and pages go to that player's game only; before, players nearby received them too. `open` and `order` want a number as player.
- **0.11:** the event `opened`, and the market's pages Wanted and dinos.
- **0.9:** the windows.
- **0.7:** My points.
- **0.6:** `alive`. Older versions work differently.
