"""WARNING: this example TAKES an item from a player. It keeps it in the safe and hands it out again (mod 0.26)."""
from arkparse.bridge import BridgeClient, ItemSpec
from arkparse.bridge.testing import FakeMod
from arkparse.classes import Classes

SELLER, BUYER = 111, 222
INGOT = "PrimalItemResource_MetalIngot_C"
client = BridgeClient(FakeMod(players=[SELLER, BUYER], version="0.31"))  # simulated server, see ex_01_connect.py
client.give(SELLER, [ItemSpec(Classes.resources.Crafted.metal_ingot, quantity=200)])

stack = next(item for item in client.inventory(player=SELLER) if item["class"] == INGOT)
key = client.safe_put(SELLER, stack["id"], amount=50)["key"]  # keep the key: it is how you get the item back

for row in client.safe_list()["rows"]:
    print("In the safe:", row["n"], row["item"]["class"], "from", row["who"])

client.safe_give(BUYER, key)
print("The buyer has", sum(item["qty"] for item in client.inventory(player=BUYER) if item["class"] == INGOT), "ingots")
print("Handed out:", client.safe_list()["gone"])  # key -> player
