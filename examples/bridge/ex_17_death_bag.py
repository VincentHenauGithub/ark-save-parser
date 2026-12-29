"""Bring a player the things they lost when they died (mod 0.26)."""
from arkparse.bridge import BridgeClient, ItemSpec
from arkparse.bridge.testing import FakeMod
from arkparse.classes import Classes

PLAYER = 111
server = FakeMod(players=[PLAYER], version="0.31")  # simulated server, see ex_01_connect.py
client = BridgeClient(server)

client.give(PLAYER, [ItemSpec(Classes.resources.Crafted.metal_ingot, quantity=200)])
server.kill_player(PLAYER)  # on a real server this happens by itself
server.respawn(PLAYER)

# The player has to be alive and online.
for bag in client.bags(PLAYER):
    print(bag["kind"], "with", bag["items"], "items,", bag["fit"], "fit, gone in", bag["left"], "seconds")
    result = client.bring_bag(PLAYER, bag["id"])
    print("Moved:", result["moved"], "stayed behind:", result["left"])
