"""arkparse.shop: the client for ArkparseShop, a server mod with a points shop in the game.

The mod only shows and passes on. Your program keeps the points, sends the catalogue and decides about each order.
README.md in this folder shows how, asyncapi.md describes every command, answer and event.
The lines look like the bridge's (arkparse.bridge.wire), with the tag SH.
"""
from .client import ShopClient, ShopError, STACKS_BY_RARITY

__all__ = ["ShopClient", "ShopError", "STACKS_BY_RARITY"]
