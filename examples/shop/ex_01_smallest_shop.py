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
