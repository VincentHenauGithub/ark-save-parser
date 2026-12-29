"""Build an exported base on a running server.

Run it with the export folder: python ex_14_build_from_export.py my_base
(examples/base_api/ex_01_export_base_from_save.py makes such a folder)

Leaning pieces are left out, because the bridge can turn a structure but not tilt it.
Pin codes, item names, the dinos in cryopods and paint can't come along."""
import sys

from arkparse.bridge import BridgeClient, Owner
from arkparse.bridge.testing import FakeMod

if len(sys.argv) < 2:
    sys.exit("Give the folder of an exported base: python ex_14_build_from_export.py my_base")

client = BridgeClient(FakeMod())  # simulated server, see ex_01_connect.py

where = dict(
    at=(1000, 2000, 300),  # where the base's keystone goes
    yaw=90,                # how far to turn the base, in degrees
    owner=Owner(team=1234567890, tribe_name="My Tribe"),
    contents=("items", "ammo", "fuel"),  # also possible: "health", "locks", "signs"; leave it out for the structures only
)

plan = client.build_export(sys.argv[1], **where, dryrun=True)  # places nothing
print("Pieces:", len(plan.report["order"]), "missing commands:", plan.report["missing_verbs"])
print("Leaning, left out:", len(plan.leaning), "can't come along:", plan.lost)

built = client.build_export(sys.argv[1], **where)
print("Built", len(built.refs), "pieces")
