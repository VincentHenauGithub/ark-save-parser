"""Find dinos on the server. Only reads, changes nothing."""
from arkparse.bridge import BridgeClient, DinoSpec, Transform
from arkparse.bridge.testing import FakeMod
from arkparse.classes import Classes

client = BridgeClient(FakeMod())  # simulated server, see ex_01_connect.py
client.spawn_dino(DinoSpec(Classes.dinos.rex, Transform.at(1000, 2000, 300), level=150))

# Within 5000 units (50 m) of a point. Add cls=, team= or tag= to narrow it down.
for dino in client.query(x=0, y=0, r=5000, cls="Rex_Character_BP_C", limit=50):
    print(dino.id, dino.cls, "level", dino.raw["total_level"], "at", dino.position)
