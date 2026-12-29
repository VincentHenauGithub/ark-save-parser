"""Give orders to tamed dinos (mod 0.29)."""
from arkparse.bridge import BridgeClient, DinoSpec, Owner, Transform
from arkparse.bridge.testing import FakeMod
from arkparse.classes import Classes

PLAYER = 111
client = BridgeClient(FakeMod(players=[PLAYER], version="0.31"))  # simulated server, see ex_01_connect.py

# A dino only keeps following a player of its own tribe.
tribe = client.players(fields=[])[0]["team"]
for x in (0, 500):
    client.spawn_dino(DinoSpec(Classes.dinos.raptor, Transform.at(x, 0, 300), level=50,
                               owner=Owner(team=tribe), tag="guards"))

for dino in client.order("guards", by="tag", follow=PLAYER, stance="neutral"):
    print(dino["id"], "follows", dino["follow"], "and is", dino["stance"])

for dino in client.order("guards", by="tag", stay=True, stance="passive"):
    print(dino["id"], "follows", dino["follow"], "and is", dino["stance"])
