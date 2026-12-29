"""Read events that happened while your program was not running (mod 0.24)."""
from arkparse.bridge import BridgeClient
from arkparse.bridge.testing import FakeMod

server = FakeMod(players=[111, 222])  # simulated server, see ex_01_connect.py
server.kill_player(222, by=111)
client = BridgeClient(server)

last_seen = 0  # keep the last event.seq between runs, and start from there
for event in client.iter_stored_events(since=last_seen):
    print(event.seq, event.time, event.kind, "by", event.by, "to", event.to)
    last_seen = event.seq
