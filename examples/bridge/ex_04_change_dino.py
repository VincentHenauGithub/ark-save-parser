"""Change a dino that is already in the world."""
from arkparse.bridge import BridgeClient, DinoSpec, Owner, Transform
from arkparse.bridge.testing import FakeMod
from arkparse.classes import Classes

client = BridgeClient(FakeMod())  # simulated server, see ex_01_connect.py
rex = client.spawn_dino(DinoSpec(Classes.dinos.rex, Transform.at(0, 0, 300), level=100,
                                 owner=Owner(team=1234567890)))

# Only what you name changes.
state = client.dino(rex.id, name="Rexy", tamed_points={"MELEE_DAMAGE": 20}, heal=True)
print(state["name"], state["tamed_points"], "level", state["total_level"])

state = client.dino(rex.id, to=Transform.at(500, 500, 300))
print("Moved to", state["pos"])
