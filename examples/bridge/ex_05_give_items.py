"""Give items to an online player."""
from arkparse.bridge import BridgeClient, ItemSpec
from arkparse.bridge.spec import exact_item
from arkparse.bridge.testing import FakeMod
from arkparse.classes import Classes

PLAYER = 123456789  # the "id" from client.players()
client = BridgeClient(FakeMod(players=[PLAYER]))  # simulated server, see ex_01_connect.py

result = client.give(PLAYER, [
    ItemSpec(Classes.resources.Crafted.metal_ingot, quantity=200),
    exact_item(Classes.equipment.weapons.advanced.longneck, quality_index=5),  # 0 Primitive .. 5 Ascendant
])
print("Added:", result["added"], "failed:", result["failed"] or "none")

for item in client.inventory(player=PLAYER):
    print(item["qty"], item["class"])
