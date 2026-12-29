"""List the online players and send them a message."""
from arkparse.bridge import BridgeClient
from arkparse.bridge.testing import FakeMod

client = BridgeClient(FakeMod(players=[111, 222]))  # simulated server, see ex_01_connect.py

for player in client.players():
    print(player["id"], player["name"], player["tribe"], "level", player["level"], "at", player["pos"])

reached = client.notify("Restart in 10 minutes", secs=8, color=(1, 0.5, 0))
print("Message shown to", reached, "players")
