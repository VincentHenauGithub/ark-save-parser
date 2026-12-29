"""WARNING: this example DESTROYS dinos. On a real server they are gone for good."""
from arkparse.bridge import BridgeClient, DinoSpec, Transform
from arkparse.bridge.testing import FakeMod
from arkparse.classes import Classes

client = BridgeClient(FakeMod())  # simulated server, see ex_01_connect.py
for x in (0, 500, 1000):
    client.spawn_dino(DinoSpec(Classes.dinos.raptor, Transform.at(x, 0, 300), level=20, tag="event"))

# Look first with query, then remove exactly those, one by one.
found = client.query(x=0, y=0, r=2000, tag="event")
print("Found:", [dino.id for dino in found])
for dino in found:
    client.destroy(id=dino.id)
print("Left:", len(client.query(x=0, y=0, r=2000, tag="event")))
