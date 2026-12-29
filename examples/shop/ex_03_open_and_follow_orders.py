"""Open the shop on a player's screen and follow the orders."""
from arkparse.shop import ShopClient
from arkparse.shop.testing import FakeShop

PLAYER = 123456789
server = FakeShop(players=[PLAYER])  # simulated server, see ex_01_smallest_shop.py
shop = ShopClient(server)

shop.alive()
shop.open(PLAYER)  # the same as /shop in the chat

server.place_order(PLAYER, "panel", id=0, stacks=2)  # on a real server the player does this
server.place_order(PLAYER, "look", view="deaths")

for event in shop.events(timeout=1):
    data = event.data
    if event.name == "boot":
        print("The server started: send the catalogue and all points again")
    elif event.name == "opened":  # from mod 0.11
        print("Opened by", data["player"])
    elif event.name == "order" and data["what"] == "look":
        print("Looks at the window", data["view"])  # no order: it asks for that window's pages
    elif event.name == "order":
        print("Order", data["order"], "of", data["player"], data)
        shop.done(data["order"], "Received 200 x Metal Ingot")  # or shop.reject(order, "insufficient", "...")
        print("Ended:", shop.outcome(data["order"]))
