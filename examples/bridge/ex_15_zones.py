"""Follow who enters and leaves an area, and keep it free of buildings (mod 0.29)."""
from arkparse.bridge import BridgeClient
from arkparse.bridge.testing import FakeMod
from arkparse.classes import Classes

server = FakeMod(players=[111], version="0.31")  # simulated server, see ex_01_connect.py
client = BridgeClient(server)

zone = client.zone("arena", (50000, 50000, 5000), no_building=True)
print("Inside now:", zone["inside"])

client.tp(111, (50000, 50000, 300))  # on a real server the players walk in themselves
server.tick()
server.player_builds(111, Classes.structures.placed.utility.large_storage_box, (50000, 50500, 300))
server.tick()

for event in client.events():
    if event.sub == zone["sub"]:
        print(event.name, event.data)

client.zone_off("arena")  # after a server restart zones are gone by themselves
