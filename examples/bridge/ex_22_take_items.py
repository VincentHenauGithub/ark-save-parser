"""WARNING: this example TAKES items from a player: exactly the asked number, or nothing (mod 0.29)."""
from arkparse.bridge import BridgeClient, BridgeError, ItemSpec
from arkparse.bridge.testing import FakeMod
from arkparse.classes import Classes

PLAYER = 111
INGOT = Classes.resources.Crafted.metal_ingot
client = BridgeClient(FakeMod(players=[PLAYER], version="0.31"))  # simulated server, see ex_01_connect.py
client.give(PLAYER, [ItemSpec(INGOT, quantity=200)])

print("Taken:", client.take(INGOT, 150, player=PLAYER))

try:
    client.take(INGOT, 100, player=PLAYER)
except BridgeError as error:
    print("Nothing taken:", error.code, "- the player has only", error.message)
