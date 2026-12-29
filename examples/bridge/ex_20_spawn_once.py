"""Spawn a dino that can't be made twice, also after a lost answer or a server restart (mod 0.30)."""
from arkparse.bridge import BridgeClient, DinoSpec, Owner, Transform
from arkparse.bridge.testing import FakeMod
from arkparse.classes import Classes

client = BridgeClient(FakeMod(version="0.31"))  # simulated server, see ex_01_connect.py
prize = DinoSpec(Classes.dinos.rex, Transform.at(0, 0, 300), level=150, owner=Owner(team=1234567890),
                 tag="prize-0042")  # a tag of its own for each dino

first = client.spawn_dino(prize, keep=True)
again = client.spawn_dino(prize, keep=True)  # makes nothing
print("Same dino:", again.id == first.id, "already there:", again.existed)

print("Ever made:", client.made("prize-0042")["row"])
print("Never made:", client.made("prize-0043")["row"])
