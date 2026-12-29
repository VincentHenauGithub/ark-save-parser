"""Place a storage box and put items in it."""
from arkparse.bridge import BridgeClient, ItemSpec, Owner, StructureSpec, Transform
from arkparse.bridge.testing import FakeMod
from arkparse.classes import Classes

client = BridgeClient(FakeMod())  # simulated server, see ex_01_connect.py

box = client.spawn_structure(StructureSpec(
    Classes.structures.placed.utility.large_storage_box,
    Transform.at(1000, 2000, 300),
    owner=Owner(team=1234567890, tribe_name="My Tribe"),
    items=[ItemSpec(Classes.resources.Crafted.metal_ingot, quantity=100)],
))
print("Placed", box.cls, box.id)

for item in client.inventory(box.id, kind="structure"):
    print(item["qty"], item["class"])
