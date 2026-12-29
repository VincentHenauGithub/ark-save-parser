"""Build several structures as one base, where each piece rests on another."""
from arkparse.bridge import BaseSpec, BridgeClient, LinkKind, LinkSpec, Owner, StructureSpec, Transform
from arkparse.bridge.testing import FakeMod
from arkparse.classes import Classes

client = BridgeClient(FakeMod())  # simulated server, see ex_01_connect.py
placed = Classes.structures.placed

base = BaseSpec(
    structures=[
        StructureSpec(placed.stone.floor, Transform.at(0, 0, 300), key="floor"),
        StructureSpec(placed.utility.vault, Transform.at(0, 0, 320), key="vault"),
    ],
    links=[LinkSpec(LinkKind.SUPPORT, source="vault", target="floor")],  # the vault rests on the floor
    owner=Owner(team=1234567890, tribe_name="My Tribe"),
    keystone="floor",
)

plan = client.build(base, dryrun=True)  # places nothing
print("Order:", plan["order"], "missing commands:", plan["missing_verbs"])

for key, ref in client.build(base).items():
    print(key, ref.id)
