"""Check whether a base can defend itself, and follow who damages it (mod 0.29)."""
from arkparse.bridge import BridgeClient, Owner, StructureSpec, Transform
from arkparse.bridge.testing import FakeMod
from arkparse.classes import Classes

TRIBE = 1234567890
server = FakeMod(players=[111], version="0.31")  # simulated server, see ex_01_connect.py
client = BridgeClient(server)
turret = client.spawn_structure(StructureSpec(Classes.structures.placed.turrets.auto, Transform.at(0, 0, 300),
                                              owner=Owner(team=TRIBE)))

for row in client.state(area=(0, 0, 5000)):
    print(row["class"], "power:", row.get("powered"), "ammo:", row.get("ammo"), "ready:", row.get("ready"))

# Everything of the tribe, also what it builds later. Hits come together, one event per attacker every 5 seconds.
watch = client.watch(team=TRIBE, everywhere=True, kind="structure", on=["damaged", "broken"])

server.hit_structure(turret.id, 300, by=111)  # on a real server the raiders do this
server.hit_structure(turret.id, 700, by=111)

for event in client.events():
    if event.sub == watch["sub"] and event.name == "damaged":
        print("Player", event.data["player"], "hit it", event.data["hits"], "times for", event.data["amount"])
    elif event.sub == watch["sub"] and event.name == "broken":
        print("Player", event.data["player"], "broke", event.data["class"])
