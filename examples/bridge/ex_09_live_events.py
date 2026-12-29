"""Print kills and deaths as they happen."""
from arkparse.bridge import BridgeClient
from arkparse.bridge.testing import FakeMod

server = FakeMod(players=[111, 222])  # simulated server, see ex_01_connect.py
client = BridgeClient(server)

server.kill_player(222, by=111)  # on a real server the players do this themselves

# Events with sub "*" are always in the game log, no subscription needed.
for event in client.events(timeout=1):
    if event.sub == "*" and event.name in ("death", "kill"):
        print(event.name, event.data)
