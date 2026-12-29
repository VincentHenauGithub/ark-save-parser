"""Send several commands in one go, which is faster than one by one."""
from arkparse.bridge import BridgeClient, BridgeError
from arkparse.bridge.testing import FakeMod

client = BridgeClient(FakeMod(players=[111]))  # simulated server, see ex_01_connect.py

results = client.batch([
    ("notify", {"player": 111, "text": "Welcome!"}),
    ("tp", {"player": 111, "to": "1000:2000:300"}),
    ("tp", {"player": 999, "to": "1000:2000:300"}),  # not online
])
for result in results:
    print("Failed:" if isinstance(result, BridgeError) else "Done:", result)
