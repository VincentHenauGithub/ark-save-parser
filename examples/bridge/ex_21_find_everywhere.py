"""Go through all dinos of a tribe on the whole map, page by page (mod 0.29)."""
from arkparse.bridge import BridgeClient, DinoSpec, Owner, Transform
from arkparse.bridge.testing import FakeMod
from arkparse.classes import Classes

TRIBE = 1234567890
client = BridgeClient(FakeMod(version="0.31"))  # simulated server, see ex_01_connect.py
for x in (0, 90000, 180000):
    client.spawn_dino(DinoSpec(Classes.dinos.raptor, Transform.at(x, 0, 300), level=20, owner=Owner(team=TRIBE)))

for dino in client.find(team=TRIBE):
    print(dino.id, dino.cls, dino.position)
