"""Spawn a wild dino and a tamed one."""
from arkparse.bridge import BridgeClient, DinoSpec, Owner, Transform
from arkparse.bridge.testing import FakeMod
from arkparse.classes import Classes

client = BridgeClient(FakeMod())  # simulated server, see ex_01_connect.py
here = Transform.at(1000, 2000, 300, yaw=90)

wild = client.spawn_dino(DinoSpec(Classes.dinos.raptor, here, level=120))
print("Wild:", wild.id, wild.raw["base_points"])

# An owner makes it tamed. team is the tribe id.
tamed = client.spawn_dino(DinoSpec(
    Classes.dinos.rex, here,
    base_points={"HEALTH": 40, "MELEE_DAMAGE": 35},
    tamed_points={"MELEE_DAMAGE": 20},
    is_female=True,
    owner=Owner(team=1234567890, tribe_name="My Tribe"),
    name="Rexy",
))
print("Tamed:", tamed.id, tamed.raw["name"], "level", tamed.raw["total_level"])
