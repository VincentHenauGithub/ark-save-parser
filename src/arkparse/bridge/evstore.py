"""The bridge's event list in the world save (mod v0.24): its packed rows, and the same events as the live log gives them.

The mod keeps the last events (kills, deaths, knock-outs, fights, logins) as seven int32 numbers each in a ring that ARK saves with
the world. `BridgeClient.stored_events` reads them; `StoredEvent.live()` gives back what the log said at the time, so a
program that was away can go through what it missed with the code it already has for live events. A logged event names its row
as ``n``, so both sides can be matched.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

KINDS = ("", "boot", "login", "logout", "kill", "death", "ko", "damage")          # the mod's EV_KINDS
CAUSES = ("env", "self", "player", "tame", "wild", "structure")
FRIENDLY, AFK = 1, 2                                  # flags; the cause is above them
OFF = 16384                                           # metres: positions are kept from -16 to +16 km


def _u(v: int) -> int:
    return int(v) & 0xFFFFFFFF


@dataclass
class Who:
    """A player or tribe in the store: ``key`` is ``p<player id>`` or ``t<tribe id>``."""
    row: int
    key: str
    name: str = ""
    account: str = ""
    tribe: int = 0                                    # row of a player's tribe

    @property
    def id(self) -> Optional[int]:
        return int(self.key[1:]) if len(self.key) > 1 else None


@dataclass
class StoredEvent:
    """One row. ``by`` did it, ``to`` is who it happened to (a login: ``by``); tribes are ids, 0 for none."""
    seq: int
    time: int
    kind: str
    by: Optional[int] = None
    to: Optional[int] = None
    by_tribe: int = 0
    to_tribe: int = 0
    cause: str = "env"
    friendly: bool = False
    afk: bool = False                                 # the victim was AFK
    by_level: int = 0
    to_level: int = 0
    pos: Optional[Tuple[float, float, float]] = None  # in the game's units (cm), to the metre
    amount: int = 0                                   # damage: in the whole fight; death: seconds lived; logout: seconds online; boot: its id
    hits: int = 0                                     # damage only, up to 65535
    cls: str = ""                                     # kill: the dino killed; death: what did it
    names: Dict[int, str] = field(default_factory=dict, repr=False)

    def live(self) -> List[Tuple[str, Dict[str, Any]]]:
        """[(event name, body)] as the log gave them; ``stored`` marks them. Levels and AFK of the moment come along
        (``levels``, ``victim_afk``), since nobody can look them up any more."""
        base: Dict[str, Any] = {"ts": self.time, "n": self.seq, "stored": True}
        pos = list(self.pos) if self.pos else None
        fight = {"levels": [self.by_level, self.to_level], "victim_afk": self.afk, "friendly": self.friendly}
        if self.kind in ("login", "logout"):
            more = {"secs": self.amount} if self.kind == "logout" else {"name": self.names.get(self.by, "")}
            return [("session", {**base, "player": self.by, "event": self.kind, **more})]
        if self.kind == "ko":
            by = {"kind": self.cause, **({"player": self.by} if self.cause == "player" else {}), "tribe": self.by_tribe}
            return [("ko", {**base, "player": self.to, "pos": pos, "by": by})]
        if self.kind == "damage":
            return [("pvp_hit", {**base, **fight, "attacker": self.by, "attacker_tribe": self.by_tribe, "victim": self.to,
                                 "victim_tribe": self.to_tribe, "amount": self.amount, "hits": self.hits, "sum": self.amount, "pos": pos})]
        rider = {"rider": self.by} if self.cause == "tame" and self.by is not None else {}
        did = {"player": self.by} if self.cause == "player" else {"tribe": self.by_tribe, "by": {"kind": self.cause, "tribe": self.by_tribe}, **rider}
        if self.kind == "kill":
            return [("kill", {**base, **fight, **did, "victim": {"class": self.cls, "team": self.to_tribe, "level": self.to_level, "pos": pos}})]
        if self.kind == "death":
            killer = {"kind": self.cause, "tribe": self.by_tribe, "class": self.cls, **({"player": self.by} if self.cause in ("player", "self") else {})}
            name = self.names.get(self.to, "")
            out = [("death", {**base, **fight, "player": self.to, "name": name, "pos": pos, "cause": self.cause, "life": self.amount,
                              "killer": killer, **rider})]
            if self.cause in ("player", "tame"):
                out.append(("kill", {**base, **fight, **did, "victim": {"player": self.to, "name": name}}))
            return out
        return []


def pack(seq: int, time: int, kind: str, by: int, to: int, by_tribe: int, to_tribe: int, cause: str, friendly: bool, afk: bool,
         by_level: int, to_level: int, pos: Optional[Sequence[float]], amount: int, extra: int) -> str:
    """A row as the mod sends it; `by`, `to` and the tribes are rows of its tables."""
    flags = friendly * FRIENDLY + afk * AFK + CAUSES.index(cause) * 4
    x, y, z = (min(32767, max(0, round(v / 100) + OFF)) for v in pos) if pos else (0, 0, 0)
    info = KINDS.index(kind) + flags * 32 + min(1023, by_level) * 2048 + min(1023, to_level) * 2097152
    return ",".join(str(v) for v in (seq, time, by + to * 65536, by_tribe + to_tribe * 65536, info, x + y * 32768, amount, extra + z * 65536))


def unpack(row: str, who: Dict[int, Who], classes: Dict[int, str]) -> StoredEvent:
    seq, time, w, tr, info, pos, amount, extra = (int(v) for v in row.split(","))
    w, tr, info, pos = _u(w), _u(tr), _u(info), _u(pos)
    extra, z = extra & 65535, extra >> 16 & 32767     # hits or the class, and the height
    ident = lambda r: who[r].id if r in who else None
    kind = KINDS[info & 31] if info & 31 < len(KINDS) else ""
    flags = info >> 5 & 63
    x, y = pos & 32767, pos >> 15 & 32767
    e = StoredEvent(seq, time, kind, ident(w & 65535), ident(w >> 16), ident(tr & 65535) or 0, ident(tr >> 16) or 0,
                    CAUSES[flags >> 2] if flags >> 2 < len(CAUSES) else "env", bool(flags & FRIENDLY), bool(flags & AFK),
                    info >> 11 & 1023, info >> 21 & 1023, ((x - OFF) * 100.0, (y - OFF) * 100.0, (z - OFF) * 100.0) if x or y else None, amount)
    if kind == "damage":
        e.hits = extra
    else:
        e.cls = classes.get(extra, "")
    e.names = {v.id: v.name for v in (who.get(w & 65535), who.get(w >> 16)) if v and v.id is not None}
    return e


def boots(text: str) -> List[Tuple[int, int]]:
    """[(row, random id)] of the server's starts, oldest first (the mod keeps about the last 80)."""
    return [(int(a), int(b)) for a, b in re.findall(r"(?:^|;)(\d+)@(\d+)(?=;)", text)]
