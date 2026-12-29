"""Limit what the bridge may do. The settings are saved on the server."""
from arkparse.bridge import BridgeClient, BridgeError
from arkparse.bridge.testing import FakeMod

client = BridgeClient(FakeMod())  # simulated server, see ex_01_connect.py

# deny replaces the whole list, so name everything you want refused.
print(client.config(deny=["cheat", "destroy"], max_destroy_r=5000))

try:
    client.destroy(tag="event")
except BridgeError as error:
    print("Refused:", error)
