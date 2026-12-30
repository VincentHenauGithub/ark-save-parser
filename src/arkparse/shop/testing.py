"""FakeShop: a stand-in for the ArkparseShop mod, answering the same lines the Blueprint does (asyncapi.yaml says what they are)."""
from __future__ import annotations

import itertools
import json
from typing import Any, Callable, Dict, List, Optional

from ..bridge import wire

VERBS = ["hello", "order", "state", "done", "reject", "cache", "log", "open", "alive"]      # v0.6: only the thin mod is left
P = "SH"
CHUNK = 700                 # a reply of more than CHUNK + 100 characters comes in parts of this many
OUTCOMES = 300              # ends of orders the mod keeps


class FakeShop:
    replies = "log"

    def __init__(self, players: Optional[List[int]] = None):
        # what the panel shows (pushed by the service) and the orders' outcomes
        self.cache: Dict[Any, Any] = {}                  # player or page -> {"points": "120", ...}, all of it text; "open<player>" -> a count
        self.outcomes: Dict[str, Dict[str, Any]] = {}    # order id -> {"order", "done": bool, "reason", "msg"}, the oldest first
        self._orders = itertools.count(1)
        self.online = set(players or [])
        self.beats = 0                                 # signs of life received
        self.mod = "0.0-fake"                          # a real number here ("0.7.0") turns on what the service only sends to newer mods
        self.clock: Optional[Callable[[], float]] = None      # the server's; with it orders are numbered as the mod does: o<unix time>-<n>
        self._out: List[str] = []

    def send(self, line: str) -> Optional[str]:
        req_id, verb, args = wire.parse_request(line, P)
        self._out.extend(self._handle(req_id, verb, args))           # a line sent twice is done twice: the mod doesn't look at the id
        return None

    def read(self) -> List[str]:
        out, self._out = self._out, []
        return out

    def _ok(self, req_id, data):
        body = "ok " + json.dumps(data, separators=(",", ":"))
        if len(body) <= CHUNK + 100:
            return [f"[{P}] {req_id} {body}"]
        parts = [body[i:i + CHUNK] for i in range(0, len(body), CHUNK)]
        return [f"[{P}] {req_id} part {n}/{len(parts)} {text}" for n, text in enumerate(parts, 1)]

    def _err(self, req_id, code, msg=""):
        return [wire.error_line(req_id, code, msg, P)]

    def _ev(self, name, data):
        return wire.event_line("*", name, {"ts": int(self.clock()) if self.clock else 1800000000, **data}, P)

    def _handle(self, req_id, verb, args):
        if verb not in VERBS:
            return self._err(req_id, "unknown_verb", verb)
        return getattr(self, "_v_" + verb)(req_id, args)

    def _v_hello(self, req_id, args):
        return self._ok(req_id, {"proto": 1, "mod": self.mod, "map": "TheIsland_WP", "verbs": VERBS,
                                 "reply": "log", "limits": {"line": 466, "chunk": 700}})

    def place_order(self, player: int, what: str, **fields: Any) -> str:
        """Test helper: a player clicks buy in the panel. The mod writes an order line and waits. Every field but `player` is text."""
        oid = f"o{int(self.clock()) if self.clock else player}-{next(self._orders)}"
        self._out.append(self._ev("order", {"order": oid, "player": player, "what": what, **{k: self._text(v) for k, v in fields.items()}}))
        return oid

    @staticmethod
    def _text(value: Any) -> str:
        return wire.dec(wire.enc(value))           # as it comes out of a line: True is "1"

    @staticmethod
    def _number(value: Any) -> bool:
        """`open` and `order` write the player into their answer as a number, so only a number will do."""
        return str(value if value is not None else "").lstrip("-").isdigit()

    def _v_open(self, req_id, args):           # open player=: bumps the counter the panel buff watches
        if not self._number(args.get("player")):
            return self._err(req_id, "bad_args", "need player (a number)")
        key = f"open{int(args['player'])}"
        self.cache[key] = int(self.cache.get(key, 0) or 0) + 1
        return self._ok(req_id, {"player": int(args["player"]), "open": self.cache[key]})

    def _v_order(self, req_id, args):          # order player= what= ...: what a panel click sends
        if not self._number(args.get("player")) or "what" not in args:
            return self._err(req_id, "bad_args", "need player (a number) and what")
        extra = {k: v for k, v in args.items() if k not in ("player", "what", "order")}       # the number is the mod's to give
        oid = self.place_order(int(args["player"]), args["what"], **extra)
        return self._ok(req_id, {"order": oid})

    def _v_cache(self, req_id, args):
        if "order" in args:
            return self._ok(req_id, {"outcome": self.outcomes.get(args["order"])})
        return self._ok(req_id, {"state": self.cache.get(self._pkey(args.get("player", -1)), {})})

    @staticmethod
    def _pkey(player):
        """Player ids are numbers; the panel's catalog pages use names (player=cat_resource_1)."""
        text = str(player)
        return int(text) if text.lstrip("-").isdigit() else text

    def _v_state(self, req_id, args):          # state player= [fields]: kept as text, in the place of what was there
        if "player" not in args:
            return self._err(req_id, "bad_args", "need player")
        if "gone" in args:                     # a page nobody needs any more
            self.cache.pop(self._pkey(args["player"]), None)
            return self._ok(req_id, {"gone": args["player"]})
        entry = self.cache[self._pkey(args["player"])] = {k: v for k, v in args.items() if k != "player"}
        return self._ok(req_id, {"player": args["player"], "cached": entry})

    def _end(self, req_id, args, done):
        if "order" not in args:
            return self._err(req_id, "bad_args", "need order")
        oid = args["order"]
        self.outcomes[oid] = {"order": oid, "done": done, "reason": args.get("reason", ""), "msg": args.get("msg", "")}
        while len(self.outcomes) > OUTCOMES:
            del self.outcomes[next(iter(self.outcomes))]
        return [self._ev("order_result", self.outcomes[oid]), *self._ok(req_id, {"order": oid, "shown": True})]

    def _v_done(self, req_id, args):           # done order= [msg=]
        return self._end(req_id, args, True)

    def _v_reject(self, req_id, args):         # reject order= [reason=] [msg=]
        return self._end(req_id, args, False)

    def _v_log(self, req_id, args):            # log name= json= : the service's record, mirrored into the game log
        self._out.append(f"[{P}] ev * {args.get('name', 'note')} {args.get('json', '{}')}")
        return self._ok(req_id, {"logged": True})

    def _v_alive(self, req_id, args):          # alive: the service is there; no answer, not even in the log
        self.beats += 1
        return []
