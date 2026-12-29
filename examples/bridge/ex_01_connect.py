"""Connect to the bridge and see which mod version and commands the server has."""
from arkparse.bridge import BridgeClient
from arkparse.bridge.testing import FakeMod

# FakeMod is a simulated server, so every example here runs without a game.
client = BridgeClient(FakeMod())

# For a real server, use this instead:
#   from arkparse.api import RconApi
#   from arkparse.bridge import RconTransport
#   client = BridgeClient(RconTransport(RconApi("your-host", 27020, "your-rcon-password")))

info = client.hello()
print(f"Mod {info.mod} on {info.map}, switched on: {info.enabled}")
print("Commands:", ", ".join(info.verbs))
print("Can teleport players:", client.supports("tp"))
