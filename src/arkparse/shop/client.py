"""ShopClient: talk to the ArkparseShop mod over any arkparse.bridge transport."""
from __future__ import annotations

from typing import Any, Dict, Optional

from ..bridge import wire
from ..bridge.client import BridgeClient, BridgeError

ShopError = BridgeError

# How special a resource is decides its stack size (user request 2026-12-12); prices follow.
STACKS_BY_RARITY = {"common": 1000, "uncommon": 250, "rare": 100, "epic": 25, "legendary": 10}


class ShopClient(BridgeClient):
    """The mod shows and passes on, and decides nothing: points, prices and orders live in the service that drives it.
    (Until mod 0.5 it had a small shop of its own: points, catalog, buy, history, audit, rule. Removed in 0.6.)"""

    prefix = "SH"
    READS = frozenset({"hello", "state", "done", "reject", "cache", "log", "open"})       # the same again changes nothing; an order would

    def push_state(self, player: int, **fields: Any) -> Dict[str, Any]:
        """What the player's panel shows (points, lock seconds, ...): the mod only caches it."""
        return self._call_text("state", {"player": player, **fields}, "msg")

    def _call_text(self, verb: str, args: Dict[str, Any], key: str) -> Dict[str, Any]:
        """``call`` with the text under ``key`` cut until the line fits: a long message must not
        stop an order's outcome from reaching the panel."""
        args = dict(args)
        while args.get(key) and not self._fits(verb, args):
            args[key] = str(args[key])[:-8]
        return self.call(verb, args)

    def done(self, order: str, msg: str = "") -> None:
        self._call_text("done", {"order": order, "msg": msg or None}, "msg")

    def reject(self, order: str, reason: str, msg: str = "") -> None:
        self._call_text("reject", {"order": order, "reason": reason, "msg": msg or None}, "msg")

    def alive(self) -> None:
        """The service's sign of life (mod v0.6). Without one for 75 seconds the panel says "The shop is closed right now" and
        no order leaves it. The mod doesn't answer, so this neither waits nor fills the game log."""
        self.transport.send(wire.request("", self._next_id(), "alive", {}, self.prefix))

    def open(self, player: int) -> int:
        """Open the in-game panel for a player (mod v0.4): the player's panel buff sees the
        counter move within a second. Returns the counter."""
        return int(self.call("open", {"player": player}).get("open", 0))

    def order(self, player: int, what: str, **fields: Any) -> str:
        """What a panel click does (mod v0.3): the mod writes ``[SH] ev * order {...}`` for the
        ShopService and returns the order id. For tests, RCON and the admin tools."""
        return str(self.call("order", {"player": player, "what": what, **fields})["order"])

    def cached_state(self, player: int) -> Dict[str, Any]:
        """What the player's panel shows (the state the service pushed). All values are text: points is "120"."""
        return dict(self.call("cache", {"player": player}).get("state") or {})

    def outcome(self, order: str) -> Optional[Dict[str, Any]]:
        """How the order ended: ``{"order", "done", "reason", "msg"}``, or None: not yet, or longer ago than the last 300. The panel doesn't show it."""
        return self.call("cache", {"order": order}).get("outcome")

    def mirror(self, name: str, data: Dict[str, Any]) -> None:
        """Write one of the service's records into the game log (``[SH] ev * <name> {json}``)."""
        import json as _json
        data = dict(data)
        line = lambda: {"name": name, "json": _json.dumps(data, separators=(",", ":"))}
        for key in ("note", "msg"):             # the free text gives way first
            while data.get(key) and not self._fits("log", line()):
                data[key] = str(data[key])[:-8]
        self.call("log", line())


__all__ = ["ShopClient", "ShopError", "STACKS_BY_RARITY"]
