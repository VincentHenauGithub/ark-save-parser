"""Talk to the ArkparseBridge mod on a running server.

    client = BridgeClient(RconTransport(RconApi(host, port, password)))
    info = client.hello()
    rex = client.spawn_dino(DinoSpec(Classes.dinos.rex, Transform.at(x, y, z), level=150))
    client.dino(rex.id, heal=True, tamed_points={"MELEE_DAMAGE": 20})

Each call sends one line and waits for the reply with the same id. Without an answer the line is sent once
more, but only when that can't act twice: a mod from 0.24 on runs a line once and repeats its first answer;
to an older one only commands that change nothing are resent. From 0.28 on a long command (wall, fill, ..) takes many server
ticks; resent meanwhile, the mod says how far it is, and the client waits on as long as that goes forward.
"""
from __future__ import annotations

import contextlib
import dataclasses

import warnings

import logging
import math
import re
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Tuple, Union

from . import evstore, pods, wire
from .spec import (STAT_NAMES, StructureSpec, DinoSpec, ItemSpec, Owner, Transform, class_path, dino_change_args, equipment_kind,
                   items_arg, traits_arg)
from .transport import Transport

log = logging.getLogger("arkparse.bridge")


#: What `BridgeClient.players` can leave out (mod v0.25): the groups of a row and their keys. Every row has the rest.
PLAYER_FIELDS = {"body": ("xp", "weight", "weight_max", "items", "equipped", "last_death"),
                 "stats": ("deaths", "kills", "tame_kills", "stats", "tribe_stats"), "live": ("live",)}
TRACK_EVENTS = {"death", "kill", "ko", "hit", "pvp_hit", "respawn", "combat_start", "combat_end", "enemy_near", "enemy_base",
                "suspect", "session", "afk", "tame_death", "tame_owner", "all"}
TRACK_CFG = {"afk", "radius", "hist_every", "combat", "tp_dist", "foot_speed", "near_every", "near_cap", "records"}
TRACK_STATS = ["kills", "kills_player", "kills_tame", "kills_wild", "kills_friendly",
               "deaths", "deaths_player", "deaths_tame", "deaths_wild", "deaths_structure", "deaths_env",
               "deaths_self", "deaths_friendly", "kill_streak", "best_kill_streak", "death_streak",
               "worst_death_streak", "knockouts", "kos_dealt",
               "dmg_dealt_player", "dmg_dealt_tame", "dmg_dealt_wild", "dmg_dealt_structure", "dmg_dealt_friendly",
               "dmg_dealt_other", "dmg_taken_player", "dmg_taken_tame", "dmg_taken_wild", "dmg_taken_structure",
               "dmg_taken_env", "dmg_taken_self", "dmg_taken_friendly",
               "dist_foot", "dist_mounted", "play_total", "play_active", "play_afk", "sessions", "respawns",
               "life_longest", "fights", "suspect_teleport", "suspect_speed", "suspect_fly", "suspect_noclip",
               "suspect_god", "hits_dealt_player", "hits_taken_player"]
TRIBE_STATS = TRACK_STATS[:5]            # by the tribe's tames


UNCLAIMED = 2_000_000_000            # the team of a tame that belongs to nobody
CUDDLES = ("PET", "FOOD", "WALK")    # EBabyCuddleType


def _with_zeros(row: Dict[str, Any]) -> Dict[str, Any]:
    """The mod leaves counters at 0 out (v0.29). They are put back: to a reader a missing one would be an unchanged one."""
    for key, names in (("stats", TRACK_STATS), ("tribe_stats", TRIBE_STATS), ("tame_stats", TRIBE_STATS)):
        if isinstance(row.get(key), dict):
            row[key] = {**dict.fromkeys(names, 0), **row[key]}
    return row


@dataclass(frozen=True)
class HistRow:
    """One position sample: ``flags`` has r (riding), a (AFK), c (in a fight), s (first row
    after a spawn: a new path starts, don't draw a line from the previous row)."""
    seq: int
    player: int
    ts: int
    x: float
    y: float
    z: float
    flags: str = ""

    @classmethod
    def parse(cls, row: str) -> "HistRow":
        seq, pid, ts, x, y, z, *rest = row.split(",")
        return cls(int(seq), int(pid), int(ts), float(x), float(y), float(z), rest[0] if rest else "")


def log_events(lines: Iterable[str], names: Optional[Iterable[str]] = None) -> List[wire.Event]:
    """The always-logged tracking events (``[AB] ev * <name> {...}``) in game-log lines, for a
    log hook (ShooterGame.log, RCON GetGameLog): deaths with their cause, PvP kills, knock-outs,
    fights, enemies near, suspect moves, logins. `names` keeps only those events."""
    keep = set(names) if names is not None else None
    out = []
    for line in lines:
        item = wire.parse_line(line)
        if isinstance(item, wire.Event) and item.sub == "*" and item.name not in ("boot", "events", "audit", "store", "working", "unfinished") and (keep is None or item.name in keep):
            out.append(item)
    return out

def _s32(v: int) -> int:
    """A uint32 from a save as the game's Blueprint int32."""
    v = int(v) & 0xFFFFFFFF
    return v - (1 << 32) if v >= (1 << 31) else v


def u32(v: int) -> int:
    """A Blueprint int32 id from the mod back to the save's uint32."""
    return int(v) & 0xFFFFFFFF


def live_ref(what: Any, kind: Optional[str] = None, save: Any = None) -> Tuple[str, str]:
    """(kind, id) for `get`: from arkparse objects, save objects or UUIDs, or a plain id."""
    import uuid as _uuid
    if save is not None and isinstance(what, (str, _uuid.UUID)) and kind is None:
        what = save.get_game_object_by_id(_uuid.UUID(str(what)))
        if what is None:
            raise ValueError("no such object in the save")
    obj = getattr(what, "object", None) if not hasattr(what, "get_property_value") else what
    name = type(what).__name__
    ident = getattr(what, "id_", None)
    if ident is not None and hasattr(ident, "id1") and name != "InventoryItem" and "Item" not in type(ident).__name__:
        return "dino", f"{ident.id1}_{ident.id2}"
    if name == "InventoryItem" or (ident is not None and "Item" in type(ident).__name__):
        return "item", f"{_s32(ident.id1)}_{_s32(ident.id2)}"
    if name == "ArkPlayer":
        return "player", str(_s32(what.id_))
    if name == "ArkTribe":
        return "tribe", str(what.tribe_id)
    if obj is not None and name != "str" and hasattr(obj, "get_property_value"):
        gp = obj.get_property_value
        if gp("DinoID1") is not None:
            return "dino", f"{gp('DinoID1')}_{gp('DinoID2')}"
        if gp("StructureID") is not None:
            return "structure", f"s{_s32(gp('StructureID'))}"
        item_id = gp("ItemID")
        if item_id is not None:
            return "item", f"{_s32(item_id.id1)}_{_s32(item_id.id2)}"
        if gp("PlayerDataID") is not None:
            return "player", str(_s32(gp("PlayerDataID")))
        if gp("TribeID") is not None:
            return "tribe", str(gp("TribeID"))
        raise ValueError(f"no game id on {name}")
    if isinstance(ident, int) and kind is None:          # a parsed Structure: id_ is StructureID
        return "structure", f"s{_s32(ident)}"
    if kind is None:
        raise ValueError("pass kind= with a plain id")
    if kind == "structure" and not str(what).startswith("s"):
        return kind, f"s{_s32(int(what))}"
    return kind, str(what)


class BridgeError(RuntimeError):
    """The mod answered with an error."""

    def __init__(self, verb: str, code: str, message: str):
        super().__init__(f"{verb}: {code} {message}".rstrip())
        self.verb, self.code, self.message = verb, code, message


class BridgeTimeout(RuntimeError):
    """No reply in time (mod missing, wrong reply channel, or server busy). The command may still have been
    carried out: `BridgeClient.late(req_id)` tells when its answer comes in after all."""

    req_id: Optional[str] = None
    partly: Optional[List[Any]] = None       # of `BridgeClient.batch`: the results of the commands in the lines before this one
    items: Optional["LostItems"] = None      # of give and fill: see `BridgeClient.known_items` and `late_items`


class Eggs(List[Dict[str, Any]]):
    """`BridgeClient.eggs`: the rows, and in `total` how many there are on the server."""
    total = 0


@dataclass
class LostItems:
    """How far a give or fill had come when one of its requests got no answer. Entries are named by class path."""
    label: Optional[str]                     # the target, when there is just one
    before: Dict[str, Dict[str, Any]]        # what the requests before it did
    asked: List[str]                         # in the request without an answer
    unsent: List[str]                        # in those after it, which weren't sent
    held: List[str]                          # not sent because of a part stack (see `give`)
    joined: List[str]                        # went along in another entry


class Unsupported(RuntimeError):
    """The installed mod version doesn't have this verb."""


@dataclass
class ServerInfo:
    proto: int
    mod: str
    map: str
    verbs: List[str]
    limits: Dict[str, Any] = field(default_factory=dict)
    raw: Dict[str, Any] = field(default_factory=dict)
    unsupported_edit: List[str] = field(default_factory=list)   # dino fields fixed after spawn (sex)
    enabled: bool = True                     # mod v0.18: off until `config enabled=1` when False
    deny: List[str] = field(default_factory=list)                # mod v0.18: verbs the server refuses

    @staticmethod
    def of(d: Mapping[str, Any]) -> "ServerInfo":
        return ServerInfo(int(d.get("proto", 0)), str(d.get("mod", "?")), str(d.get("map", "?")),
                          list(d.get("verbs", [])), dict(d.get("limits", {})), dict(d),
                          list(d.get("unsupported_edit", [])), bool(d.get("enabled", True)),
                          [v for v in str(d.get("deny", "")).split(",") if v])


@dataclass
class ActorRef:
    """What the mod returns for a spawned or changed actor."""
    id: str
    cls: str = ""
    tag: Optional[str] = None
    position: Optional[Tuple[float, float, float]] = None
    raw: Dict[str, Any] = field(default_factory=dict)

    @property
    def existed(self) -> bool:
        """`spawn_dino(keep=True)` made nothing: this is the dino the tag was used for before."""
        return bool(self.raw.get("existed"))

    @staticmethod
    def of(d: Mapping[str, Any]) -> "ActorRef":
        pos = d.get("pos")
        return ActorRef(str(d.get("id", "")), str(d.get("class", "")), d.get("tag"),
                        tuple(pos) if pos else None, dict(d))


def new_session() -> str:
    """What a client's request ids begin with. The answers to earlier clients are still in the game log, and the mod answers a line it knows from the
    last two minutes without doing it: two clients with the same one would take each other's answers (AP-263). Small letters only: the mod's lists don't
    tell capitals apart."""
    return "".join(secrets.choice("0123456789abcdefghijklmnopqrstuvwxyz") for _ in range(6))


class BridgeClient:
    prefix = wire.PREFIX          # the mod's tag: "AB" here, "SH" for the shop (arkparse.shop)

    def __init__(self, transport: Transport, timeout: float = 10.0,
                 poll: float = 0.25, retries: int = 1, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep, patience: float = 300.0):
        self.transport = transport
        self.timeout = timeout
        self.patience = patience                 # seconds: the longest wait for a command the mod says it is still at (v0.28)
        self.poll = poll
        self.retries = retries
        self.session = new_session()
        self._n = 0
        self._clock, self._sleep = clock, sleep
        self._replies: Dict[str, wire.Reply] = {}
        self._parts: Dict[str, List[wire.Reply]] = {}
        self._events: List[wire.Event] = []
        self._working: Dict[str, int] = {}       # request -> parts of all commands done by then, from `ev * working` (v0.28)
        self._parts_all = 0                      # part lines of whatever request, also of answers nobody waits for: the mod writes them in one row
        self._unheard: Dict[str, None] = {}      # requests whose answer nobody waits for (any more), the last ones
        self._seen_events: Dict[str, None] = {}   # the last SEEN_EVENTS event lines, oldest first, to drop repeats
        self.bad_lines = 0                         # lines with the mod's tag that couldn't be read
        self.info: Optional[ServerInfo] = None
        self.world_clock: Optional[Dict[str, Any]] = None      # what the last `players` said besides the players: {"day", "time", "boot"}
        self._ask_inv_from = float("-inf")       # an `inv` nobody answered isn't asked again before this
        self._ev_tables: Dict[str, Any] = {"who": {}, "names": {}}      # of stored_events: row -> player or tribe, row -> class

    # -- plumbing ---------------------------------------------------------------------

    def _next_id(self) -> str:
        self._n += 1
        return f"{self.session}.{self._n}"

    def _absorb(self, lines: Sequence[str]) -> None:
        for line in lines:
            try:
                self._absorb_line(line)
            except wire.WireError as e:            # one unreadable line must not cost the others read with it
                self.bad_lines += 1
                log.warning("unreadable [%s] line skipped: %s", self.prefix, e)

    def _absorb_line(self, line: str) -> None:
        item = wire.parse_line(line, self.prefix)
        if isinstance(item, wire.Event) and item.sub == "*" and item.name == "working" and isinstance(item.data, dict):
            if str(item.data.get("id")) not in self._unheard:
                self._keep(self._working, str(item.data.get("id")), int(item.data.get("all", 0)))
        elif isinstance(item, wire.Event):
            # with a time or number of its own the text tells it apart; `boot` is the same at every start, so there the log's time counts too
            numbered = isinstance(item.data, dict) and ("ts" in item.data or "n" in item.data)
            key = line[line.index(f"[{self.prefix}]"):] if numbered else line
            if key not in self._seen_events:
                self._seen_events[key] = None
                if len(self._seen_events) > self.SEEN_EVENTS:      # a repeat comes soon after its line, never later
                    del self._seen_events[next(iter(self._seen_events))]
                self._events.append(item)
                if len(self._events) > self.KEEP_EVENTS:           # nobody reads them here: the newest stay
                    del self._events[0]
        elif isinstance(item, wire.Reply):
            self._parts_all += item.kind == "part"
            if item.req_id in self._unheard:
                return
            if item.kind == "part":
                bucket = self._parts.get(item.req_id)
                if bucket and (item.index, item.data) == (bucket[-1].index, bucket[-1].data):
                    return                                         # the same line, read twice
                if not bucket or item.index[0] <= bucket[-1].index[0] or item.index[1] != bucket[-1].index[1]:
                    # lines keep their order: going back means a second answer, to a line that was sent again. The first missed
                    # a part, and may say something else: never put the two together
                    bucket = []
                    self._keep(self._parts, item.req_id, bucket)
                bucket.append(item)
                if len(bucket) == item.index[1]:
                    del self._parts[item.req_id]
                    self._answered(item.req_id, wire.join_parts(bucket, self.prefix))
            elif item.kind in ("ok", "err"):
                self._answered(item.req_id, item)

    def _keep(self, where: Dict[str, Any], key: str, value: Any) -> None:
        """Remember, but only the last KEEP_LATE: answers that come after their call gave up are asked for soon (`late`) or never."""
        where.pop(key, None)
        where[key] = value
        while len(where) > self.KEEP_LATE:
            del where[next(iter(where))]

    def _answered(self, req_id: str, reply: wire.Reply) -> None:
        if req_id not in self._replies:
            self._keep(self._replies, req_id, reply)

    def _parts_heard(self, req_id: str) -> int:
        """How many parts of a long answer have come in so far."""
        return len(self._parts.get(req_id, ()))

    def _done_with(self, *req_ids: str) -> None:
        """Whatever still comes in for these is the answer to a line that was sent again: nothing of it is kept."""
        for req_id in req_ids:
            self._replies.pop(req_id, None)
            self._parts.pop(req_id, None)
            self._working.pop(req_id, None)
            self._keep(self._unheard, req_id, None)

    #: Commands that only look. The others are resent only to a mod that runs a line once (v0.24, "once" in hello): the mods
    #: before it ran a resent line again, so a lost answer could give an item twice.
    READS = frozenset({"hello", "query", "inv", "players", "history", "stats", "get", "deathcache", "events", "perf", "state", "made"})

    #: Seconds at most that a command that only looks waits while the mod writes other long answers. Long answers go out one after the other,
    #: a line a tick (v0.29): asked again, this one would stand in that row twice, and everybody behind it waits longer still (AP-296).
    IN_ROW = 60.0

    @contextlib.contextmanager
    def waiting(self, patience: float) -> Iterator["BridgeClient"]:
        """Another `patience` for the calls within: ``with client.waiting(900): client.destroy_count(tag="old")``."""
        before, self.patience = self.patience, patience
        try:
            yield self
        finally:
            self.patience = before

    def call(self, verb: str, args: Optional[Mapping[str, Any]] = None, timeout: Optional[float] = None,
             check: bool = True, patience: Optional[float] = None) -> Any:
        """Send `verb` and return the reply's JSON (raises BridgeError on ``err``). `timeout`: seconds without a word from the mod.
        `patience`: seconds at most while it says that it is still at work; past it a BridgeTimeout, since it may still finish."""
        if check and verb != "hello":
            self.require(verb)
        if verb == "spawn" and args and not self._fits(verb, args):
            args, later = self._split_spawn(args)
            if later:
                made = self.call(verb, args, timeout, check, patience)
                if made.get("existed"):                  # an older dino answers to this tag: it is somebody's by now
                    return made
                return self.call("dino", dict(later, id=made["id"]), timeout, check, patience)
        req_id = self._next_id()
        line = wire.request("", req_id, verb, args, self.prefix)
        deadline_each = self.timeout if timeout is None else timeout
        # sent again only when that can't act twice; otherwise the same time goes into waiting for the first answer
        again = verb in self.READS or bool(self.info and self.info.raw.get("once"))
        attempt, far = 0, None                       # far: how far the mod last said its queue was
        give_up = self._clock() + (self.patience if patience is None else patience)
        in_row = self._clock() + self.IN_ROW if verb in self.READS else float("-inf")
        while attempt <= self.retries:
            direct = self.transport.send(line) if again or attempt == 0 else None
            if direct and getattr(self.transport, "replies", None) != "direct":
                self._absorb(direct.splitlines())
            end, heard, row = self._clock() + deadline_each, None, self._parts_all
            while True:
                if req_id in self._replies:
                    reply = self._replies[req_id]
                    self._done_with(req_id)
                    if reply.kind == "err":
                        if reply.code == "unsupported":
                            raise Unsupported(f"{verb}: {reply.message}")
                        raise BridgeError(verb, reply.code or "failed", reply.message)
                    return reply.data
                if self._clock() >= (min(end, give_up) if req_id in self._working else end):
                    break
                self._absorb(self.transport.read())
                if req_id not in self._replies:
                    come = self._parts_heard(req_id)
                    if come and come != heard:               # a long answer is coming in, a line a tick (v0.29): each part is a word from the mod
                        end, heard = self._clock() + deadline_each, come
                    elif not come and row != self._parts_all and self._clock() < in_row:      # others' parts: its turn is still to come
                        end = self._clock() + deadline_each
                    row = self._parts_all
                    self._sleep(self.poll)
            now = self._working.pop(req_id, None)
            if now is None or now == far:            # no word of it, or nothing moves
                attempt += 1
            far = far if now is None else now
            if far is not None and self._clock() >= give_up:
                break
        late = BridgeTimeout(f"No reply to {verb} ({req_id}) after {self.retries + 1} tries" if attempt > self.retries else
                             f"The server is still busy with {verb} ({req_id}): not waited for any longer")
        late.req_id = req_id
        raise late

    def late(self, req_id: Optional[str]) -> Optional[wire.Reply]:
        """The answer to a call that timed out, once it has come in with the lines read since; None while it hasn't."""
        reply = self._replies.get(req_id) if req_id else None
        if reply is not None:
            self._done_with(req_id)
        return reply

    def _length(self, verb: str, args: Mapping[str, Any]) -> int:
        """How long the request line is at most (an id of 14 characters: the session, a dot and 7 digits)."""
        return len(self.prefix) + 16 + len(verb) + sum(len(k) + 2 + len(wire.enc(v)) for k, v in args.items() if v is not None)

    def _fits(self, verb: str, args: Mapping[str, Any]) -> bool:
        return self._length(verb, args) <= wire.MAX_LINE

    #: What a dino can get just after its spawn, when all of it together is too long for one line.
    SPAWN_LATER = ("traits", "name", "colors", "imprinter", "imprinter_id", "imprint", "mpts", "tpts")

    def _split_spawn(self, args: Mapping[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        now, later = dict(args), {}
        if args.get("kind") == "dino":
            for key in self.SPAWN_LATER:
                if self._fits("spawn", now):
                    break
                if now.get(key) is not None:
                    later[key] = now.pop(key)
            if {"mpts", "tpts"} & set(later):
                later["heal"] = "1"
        return now, later

    def batch(self, calls: Sequence[Tuple[str, Optional[Mapping[str, Any]]]], timeout: Optional[float] = None, wait: bool = True, patience: Optional[float] = None) -> List[Any]:
        """Run several commands with one request line each batch (mod v0.15 ``batch``): fewer RCON
        round trips, and their replies arrive together. Returns one result per call, in order:
        the reply data, or the BridgeError for that call. Splits into several batches when the
        commands don't fit one console line; a command that fills a line by itself goes alone. Without an answer to one of
        the lines: BridgeTimeout, whose ``partly`` has the results of the lines before it.
        `wait=False`: only sends them, once, and returns nothing: for who sees by other means whether it worked and can't stand still
        (from 0.28 on a batch waits for the batches before it). Their answers are dropped. `patience`: see `call`, for each line."""
        self.require("batch")
        subs = []
        for verb, args in calls:
            sub = " ".join([verb, *(f"{k}={wire.enc(v)}" for k, v in (args or {}).items() if v is not None)])
            if "|" in sub:
                raise ValueError(f"{verb}: '|' can't appear in a batched command")
            subs.append(sub)
        groups, cur = [], []
        for sub in subs:
            trial = cur + [sub]
            if cur and not self._fits("batch", {"cmds": "|".join(trial)}):
                groups.append(cur)
                trial = [sub]
            cur = trial
        if cur:
            groups.append(cur)
        results: List[Any] = []
        if not wait:
            for group in groups:
                req_id = self._next_id()
                self._done_with(req_id, *(f"{req_id}.{n}" for n in range(1, len(group) + 1)))
                self.transport.send(wire.request("", req_id, "batch", {"cmds": "|".join(group)}, self.prefix))
            return results
        for group in groups:
            if len(group) == 1:
                verb, args = calls[len(results)]
                try:
                    results.append(self.call(verb, args, timeout, check=False, patience=patience))
                except BridgeError as error:
                    results.append(error)
                except Unsupported as error:
                    results.append(BridgeError(verb, "unsupported", str(error).removeprefix(f"{verb}: ")))
                except BridgeTimeout as error:
                    error.partly = results
                    raise
                continue
            req_id = self._next_id()
            line = wire.request("", req_id, "batch", {"cmds": "|".join(group)}, self.prefix)
            self.transport.send(line)
            want = [f"{req_id}.{n}" for n in range(1, len(group) + 1)] + [req_id]
            each = self.timeout if timeout is None else timeout
            end, far, heard = self._clock() + each, None, None
            give_up = self._clock() + (self.patience if patience is None else patience)
            whole = lambda: self._replies.get(req_id)            # refused as a whole ("disabled"): its commands have no answer of their own
            waits = bool(self.info and self.info.raw.get("queue"))       # v0.28: sent again, a batch at work says that it is
            while not all(w in self._replies for w in want) and not (whole() and whole().kind == "err"):
                if self._clock() >= (min(end, give_up) if req_id in self._working else end):
                    now = self._working.pop(req_id, None)
                    if not waits or far is not None and now in (None, far) or now is not None and self._clock() >= give_up:
                        late = BridgeTimeout(f"No full reply to batch {req_id}")
                        late.req_id, late.partly = req_id, results
                        raise late
                    far = -1 if now is None else now
                    self.transport.send(line)
                    end = self._clock() + each
                self._absorb(self.transport.read())
                if not all(w in self._replies for w in want):
                    come = [self._parts_heard(w) for w in want]
                    if any(come) and come != heard:
                        end, heard = self._clock() + each, come
                    self._sleep(self.poll)
            said = self._replies[req_id]
            for w, (verb, _) in zip(want[:-1], calls[len(results):len(results) + len(group)]):
                r = self._replies.get(w, said)
                results.append(BridgeError(verb, r.code or "failed", r.message) if r.kind == "err" else r.data)
            self._done_with(*want)
        return results

    # -- capabilities -----------------------------------------------------------------

    def hello(self) -> ServerInfo:
        self.info = ServerInfo.of(self.call("hello", {"proto": wire.PROTOCOL}))
        if self.info.proto != wire.PROTOCOL:
            raise Unsupported(f"Mod speaks protocol {self.info.proto}, this client {wire.PROTOCOL}")
        return self.info

    def supports(self, verb: str) -> bool:
        """The server's mod has `verb` and doesn't refuse it (mod v0.18 `config deny=`)."""
        if self.info is None:
            self.hello()
        return verb in self.info.verbs and (verb in ("hello", "config") or verb not in self.info.deny)

    def has(self, feature: str) -> bool:
        """The mod says in `hello` that it does this: ``once`` (v0.24), ``fields`` (v0.25), ``stacks`` (v0.26:
        what it gives goes on or beside what is there), ``broken`` and ``notify_area`` (v0.27),
        ``queue`` (v0.28: wall, destroy, fill, give, clear and batch take several ticks, at most `config(queue_ms=)` of work in each),
        ``raids`` (`watch` with "damaged" and `everywhere`), ``tame_death``, ``zones`` and ``pages`` (v0.29),
        ``breeding`` and ``pods`` (v0.33: `breeding`, `pod`), ``short_rows`` (v0.35: `find` and `query` with `short`),
        ``eggs``, ``hide_engrams`` and ``imprinter_id`` (v0.37), ``loot_shared`` and ``drop_engrams`` (v0.38)."""
        if self.info is None:
            self.hello()
        return bool(self.info.raw.get(feature))

    def _from_version(self, major: int, minor: int) -> bool:
        """For what `hello` has no word for: the mod's version number."""
        if self.info is None:
            self.hello()
        found = re.match(r"(\d+)\.(\d+)", self.info.mod)
        return bool(found) and (int(found[1]), int(found[2])) >= (major, minor)

    def config(self, enabled: Optional[bool] = None, deny: Optional[Sequence[str]] = None,
               max_destroy_r: Optional[float] = None, max_spawns_min: Optional[float] = None,
               cryo_cooldown_s: Optional[float] = None, cryo_sickness_s: Optional[float] = None,
               one_log: Optional[bool] = None, queue_ms: Optional[float] = None,
               zone_rules_s: Optional[float] = None) -> Dict[str, Any]:
        """The mod's safety settings (v0.18), saved on the server; with no arguments, read them.
        `enabled=False` turns every verb but hello and config off; `deny` lists verbs to refuse
        (an empty list allows all again); `max_destroy_r` caps r= of destroy, clear, dino and
        structure; `max_spawns_min` caps spawns per minute. Since v0.19 also the time of the two cryopod
        debuffs, in seconds (0: none, -1: the game's own time): `cryo_cooldown_s` on the player after a
        deploy, `cryo_sickness_s` on the deployed dino. From v0.26 `one_log=True` writes the mod's lines to the game log only (the one
        RCON reads), not to ShooterGame.log as well; `perf` rows "log game" and "log file" say what each costs. From 0.28 `queue_ms` is how much work
        of the long commands goes into one server tick (default 5; 0: a command does all of it at once, as before). From 0.29 `zone_rules_s`
        is how often the rules of zones look at pieces and dinos, one time for all zones (default 2; the mod works with 0.5 to 60). Refused commands raise BridgeError
        with code "disabled", "denied" or "limit"."""
        args = {"enabled": None if enabled is None else ("1" if enabled else "0"),
                "deny": None if deny is None else (",".join(deny) or "none"),
                "max_destroy_r": max_destroy_r, "max_spawns_min": max_spawns_min,
                "cryo_cooldown_s": cryo_cooldown_s, "cryo_sickness_s": cryo_sickness_s,
                "one_log": None if one_log is None else int(one_log), "queue_ms": queue_ms, "zone_rules_s": zone_rules_s}
        res = self.call("config", args)
        if self.info is not None:
            self.info.enabled = bool(res.get("enabled", True))
            self.info.deny = [v for v in str(res.get("deny", "")).split(",") if v]
        return res

    def require(self, verb: str) -> None:
        if self.info is not None and verb in self.info.deny and verb not in ("hello", "config"):
            raise BridgeError(verb, "denied", "this server's bridge refuses it (config deny=)")
        if not self.supports(verb):
            raise Unsupported(f"The mod on this server (v{self.info.mod}) has no '{verb}' command")

    # -- dinos (P1) -------------------------------------------------------------------

    @staticmethod
    def _left_out(fields: Sequence[str], strict: bool = False) -> None:
        """Say which settings of a spec the mod can't do, or refuse it. Those of items are told by `_filled`, which sends them."""
        if strict and fields:
            raise Unsupported(f"The live mod can't set {list(fields)}")
        told = [f for f in fields if not f.startswith(("inventory.", "items."))]
        if told:
            warnings.warn(f"The live mod can't set {told}: left out", stacklevel=3)

    def spawn_dino(self, spec: DinoSpec, strict: bool = False, keep: bool = False) -> ActorRef:
        """Spawn `spec` in the world. It needs a transform. Its `inventory` is filled after the
        spawn (a dino only has an inventory once tamed, so give it an owner). The mod can't do
        what `spec.live_unsupported()` names (boss, passive, ...): those are left out with a warning,
        and `strict` refuses such a spec.

        `keep` (mod v0.30): the world save remembers under the spec's tag that this dino was made, for `made`. One tag is
        one dino for good: a tag used before makes nothing, and the ref of that older dino comes back with ``existed``."""
        if spec.transform is None:
            raise ValueError("A dino spawned in the world needs a transform")
        if keep and not spec.tag:
            raise ValueError("A dino is remembered by its tag: give the spec one")
        old = spec.imprinter_id is not None and not self._from_version(0, 37)      # an older mod drops it without a word
        self._left_out([*spec.live_unsupported(), *(["imprinter_id"] if old else [])], strict)
        if keep:
            self._keeps()
        ref = ActorRef.of(self.call("spawn", dict(spec.to_args(), keep=1) if keep else spec.to_args()))
        if spec.inventory and not ref.existed:
            self._fill_checked(ref.id, spec.inventory)
        return ref

    def _keeps(self) -> None:
        if self.info is not None and not self.info.raw.get("made"):
            raise Unsupported("Remembering which dinos were made needs mod 0.30")

    def made(self, tag: str) -> Dict[str, Any]:
        """Was a dino with this tag ever made (`spawn_dino(keep=True)`) or registered (`keep_dino`)? ``{"row", "since", "now",
        "pending"}``: the row is ``{"tag", "id", "ts", "removed"}`` or None. ``removed`` is when the bridge itself took the dino
        away; one that died, was traded or is in a cryopod has None there.

        Without a row it is not in this world only if ``since`` lies before the request, ``pending`` is false (else a batch with
        a spawn still waits: ask again), and the request can't arrive any more. ``since`` is from when on the list is complete.
        Times are unix times of the server's clock; ``now`` is that clock. Mod v0.30."""
        self._keeps()
        return self.call("made", {"tag": tag})

    def keep_dino(self, id: str, tag: str) -> Dict[str, Any]:
        """Remember a dino that is there already under `tag`, so that `made` tells when the bridge took it away. Returns its
        row. Asking again changes nothing. Codes: "not_found" (no such dino), "exists" (the tag is another dino's). Mod v0.30."""
        self._keeps()
        return self.call("dino", {"id": id, "keep": tag})["row"]

    def spawn_dinos(self, specs: Sequence[DinoSpec]) -> List[ActorRef]:
        return [self.spawn_dino(s) for s in specs]

    def spawn_structure(self, spec: "StructureSpec", strict: bool = False, parent: Optional[str] = None) -> ActorRef:
        """Spawn one structure at its transform, placed for its owner's team. With `parent` (a
        structure id, mod v0.17) the game's placement puts it on that structure: it is supported
        by it and collapses with it, like a piece a player placed. What the mod can't set
        (`spec.p1_unsupported()`: pin, power, ...) is left out with a warning; `strict` refuses such a spec."""
        self._left_out(spec.p1_unsupported(), strict)
        args = spec.to_args()
        if parent:
            args["parent"] = parent
        ref = ActorRef.of(self.call("spawn", args))
        edits = spec.edit_args()
        if edits:
            self.call("structure", dict(edits, id=ref.id))
        if spec.items:
            self._fill_checked(ref.id, spec.items, kind="structure")
        return ref

    def spawn_structures(self, specs: Sequence["StructureSpec"], strict: bool = False) -> List[ActorRef]:
        return [self.spawn_structure(s, strict) for s in specs]

    def link(self, a: str, b: str, both: bool = True) -> None:
        """The game's LinkStructure between two structures (mod v0.17): power, pipes, wireless."""
        self.call("link", {"a": a, "b": b, "both": "1" if both else None})

    BUILD_LINKS = ("power", "wireless")
    KEEP_EVENTS = 20_000        # events that wait for `events`; past that the oldest go
    KEEP_LATE = 500             # answers nobody has asked for yet (`late`), and requests that are over
    SEEN_EVENTS = 5000          # event lines kept to recognise a line read twice (a re-read comes soon after the first)

    @staticmethod
    def build_plan(base: "BaseSpec") -> List[Tuple[str, "StructureSpec", Optional[str]]]:
        """(key, spec, parent key) in the order build() places them: keystone first, each piece
        after its support (SUPPORT links, else SNAP: source = the piece, target = what holds it).
        Pieces whose support is missing or in a cycle come last, unsupported. The base's owner
        fills in pieces without one."""
        specs = {s.key: s for s in base.structures}
        parent: Dict[str, str] = {}
        for kind in ("support", "snap"):
            for ln in base.links:
                if getattr(ln.kind, "value", ln.kind) == kind and ln.source not in parent and ln.source != ln.target:
                    parent[ln.source] = ln.target
        order: List[str] = []
        pending = list(specs)
        if base.keystone in pending:
            pending.remove(base.keystone)
            pending.insert(0, base.keystone)
        while pending:
            ready = [k for k in pending if parent.get(k) is None or parent[k] in order]
            if not ready:                       # a cycle or a missing support: place the rest unsupported
                ready = pending[:]
                for k in ready:
                    parent.pop(k, None)
            for k in ready:
                order.append(k)
                pending.remove(k)
        out = []
        for key in order:
            spec = specs[key]
            if spec.owner is None and base.owner is not None:
                spec = dataclasses.replace(spec, owner=base.owner)
            out.append((key, spec, parent.get(key)))
        return out

    def check_build(self, base: "BaseSpec", link_kinds: Sequence[str] = BUILD_LINKS) -> Dict[str, Any]:
        """What `build` would do, without spawning anything: the placing order, pieces that end
        up unsupported (their support is missing or in a cycle), pieces that lean (the mod only
        turns them, so `build` refuses the base), fields the mod can't set per piece, the links it would make, and the verbs the server's mod lacks for it."""
        plan = self.build_plan(base)
        supported_by = {}
        for kind in ("support", "snap"):
            for ln in base.links:
                if getattr(ln.kind, "value", ln.kind) == kind and ln.source not in supported_by and ln.source != ln.target:
                    supported_by[ln.source] = ln.target
        links = [(getattr(ln.kind, "value", ln.kind), ln.source, ln.target) for ln in base.links
                 if getattr(ln.kind, "value", ln.kind) in link_kinds]
        verbs = ["spawn"] + (["link"] if links else []) + (["structure"] if any(s.edit_args() for _, s, _ in plan) else [])
        verbs += ["fill"] if any(s.items for _, s, _ in plan) else []
        verbs += ["clear"] if base.clear_foliage_radius else []
        return {
            "order": [k for k, _, _ in plan],
            "unsupported_pieces": [k for k, _, par in plan if k in supported_by and par is None],
            "tilted_pieces": [k for k, s, _ in plan if not s.transform.is_yaw_only],
            "unsupported_fields": {k: f for k, s, _ in plan if (f := s.p1_unsupported())},
            "links": links,
            "dinos": len(base.dinos),
            "missing_verbs": [v for v in dict.fromkeys(verbs) if not self.supports(v)],
        }

    def build(self, base: "BaseSpec", link_kinds: Sequence[str] = BUILD_LINKS,
              progress: Optional[Callable[[int, int], None]] = None, rollback: bool = True,
              dryrun: bool = False) -> Dict[str, ActorRef]:
        """Build a whole base live (P4, mod v0.17): every structure in `build_plan` order, each
        placed on its support so the pieces depend on each other like placed ones; then the game
        links of `link_kinds`; then the base's dinos. Returns key -> ActorRef.

        With `clear_foliage_radius` on the base, foliage around the keystone is cleared first.
        With `rollback` (default), a failure part way removes everything this build spawned
        before the error is raised again, so a failed build leaves no half base. `dryrun`
        returns `check_build`'s report instead of building (and spawns nothing)."""
        if dryrun:
            return self.check_build(base, link_kinds)          # type: ignore[return-value]
        plan = self.build_plan(base)
        tilted = [k for k, s, _ in plan if not s.transform.is_yaw_only]
        if tilted:                              # before anything is placed
            raise ValueError(f"The mod can only turn pieces (yaw), not tilt them: {tilted}")
        done: Dict[str, ActorRef] = {}
        dinos: List[ActorRef] = []
        try:
            if base.clear_foliage_radius:
                key = base.keystone or plan[0][0]
                t = next(s for k, s, _ in plan if k == key).transform
                self.clear(t.x, t.y, t.z, float(base.clear_foliage_radius))
            for i, (key, spec, par) in enumerate(plan):
                done[key] = self.spawn_structure(spec, parent=done[par].id if par in done else None)
                if progress:
                    progress(i + 1, len(plan))
            for ln in base.links:
                if getattr(ln.kind, "value", ln.kind) in link_kinds:
                    self.link(done[ln.source].id, done[ln.target].id)
            for d in base.dinos:
                if d.owner is None and base.owner is not None:
                    d = dataclasses.replace(d, owner=base.owner)
                dinos.append(self.spawn_dino(d))
        except Exception:
            if rollback:
                self.undo_build(done, dinos)
            raise
        return done

    def build_export(self, folder: Any, at: Sequence[float], yaw: float = 0.0, owner: Optional[Owner] = None,
                     contents: Iterable[str] = (), on_ground: Optional[Callable[["StructureSpec"], bool]] = None,
                     link_kinds: Sequence[str] = BUILD_LINKS, progress: Optional[Callable[[int, int], None]] = None,
                     rollback: bool = True, dryrun: bool = False, tag_prefix: Optional[str] = None) -> "ExportBuild":
        """Build a base export live in one call: read it (`arkparse.bridge.exports.export_spec`), leave out the
        leaning pieces the mod can't place, hold every piece on what really holds it (`basespec.holders`, with
        `on_ground` saying which pieces stand on the ground; None: the foundations), and build it with `build`.

        `contents` brings what was in and on the pieces, only on request: "items", "ammo", "fuel", "health",
        "locks", "signs" (or `exports.ALL`). Item names and PIN codes can't come along; `lost` counts them.
        With `dryrun`, `report` is `check_build`'s report and nothing is spawned."""
        from .basespec import holders
        from .exports import ExportBuild, export_spec
        spec = export_spec(folder, at=at, yaw=yaw, owner=owner, contents=contents, tag_prefix=tag_prefix)
        base = holders(spec.base, on_ground)
        if dryrun:
            return ExportBuild(base, {}, spec.leaning, spec.lost, self.check_build(base, link_kinds))
        refs = self.build(base, link_kinds, progress=progress, rollback=rollback)
        return ExportBuild(base, refs, spec.leaning, spec.lost)

    def undo_build(self, structures: Mapping[str, ActorRef], dinos: Sequence[ActorRef] = ()) -> List[str]:
        """Remove what a build spawned: its dinos, then its pieces from the top down (the last
        placed first). Pieces that already went down with their support are skipped. Returns
        the ids removed."""
        gone: List[str] = []
        for ref in list(dinos)[::-1]:
            try:
                self.dino(ref.id, destroy=True)
                gone.append(ref.id)
            except (BridgeError, BridgeTimeout):
                pass
        for ref in list(structures.values())[::-1]:
            try:
                gone += self.destroy(id=ref.id, kind="structure") or []
            except (BridgeError, BridgeTimeout):
                pass
        return gone

    def dino(self, target: Optional[str] = None, *, by: str = "id", area: Optional[Sequence[float]] = None,
             of_team: Optional[int] = None, damage: Optional[float] = None, scaled: bool = False,
             by_player: Optional[int] = None,
             add_traits: Optional[Sequence[Any]] = None, remove_traits: Optional[Sequence[Any]] = None,
             exact_traits: bool = False, level: Optional[int] = None,
             base_points: Optional[Mapping[Any, int]] = None, tamed_points: Optional[Mapping[Any, int]] = None,
             mutated_points: Optional[Mapping[Any, int]] = None, is_female: Optional[bool] = None,
             colors: Optional[List[int]] = None, owner: Optional[Owner] = None, name: Optional[str] = None,
             imprint_pct: Optional[float] = None, imprinter_name: Optional[str] = None,
             imprinter_id: Optional[str] = None, baby_age: Optional[float] = None, neutered: Optional[bool] = None,
             mutations_male: Optional[int] = None, mutations_female: Optional[int] = None,
             heal: Optional[bool] = None, wild: Optional[bool] = None,
             kill: Optional[bool] = None, destroy: Optional[bool] = None, to: Optional[Transform] = None) -> Dict[str, Any]:
        """Change one dino (by="id"), every dino with a tag (by="tag") or every dino in
        `area=(x, y, r)` (narrowed with `of_team`), and return the new state: one dict for an
        id, else ``{"dinos": [...]}``. Stat dicts replace the points for the stats they name.
        `owner` moves tamed dinos to its team and tames wild ones. `damage` takes exactly that
        much health (a killing amount goes through the game's damage); `scaled` applies it as a
        hit instead, reduced by the target's resistance. `by_player` credits the hit to that online
        player (their controller is the instigator), so a killing blow counts as their kill. The mutation
        counters (`mutations_male`, `mutations_female`) need mod v0.25. Before mod v0.25 don't move (`to`) a wild dino that is far
        from every player: the game removes it within a second, though the answer shows the new place.
        `imprinter_id` (mod v0.37) is the account of who imprinted it (`account` of a player row): the game gives the rider's bonus by this one, `imprinter_name` is only shown.
        `exact_traits` (mod v0.31) takes every gene trait off first, so only those of `add_traits` are left, or none."""
        if exact_traits and not self._from_version(0, 31):          # an older mod ignores it: the old traits would stay without a word
            raise Unsupported("only the wanted traits on a dino that is there needs mod 0.31")
        if imprinter_id is not None and not self._from_version(0, 37):
            raise Unsupported("the account of the imprinter needs mod 0.37")
        args: Dict[str, Any] = self._pick(target, by, area)
        args.update(of_team=of_team, damage=damage, scaled=1 if scaled and damage is not None else None,
                    by=by_player if damage is not None else None,
                    traits=traits_arg(add_traits) if add_traits else None,
                    rmtraits=traits_arg(remove_traits) if remove_traits else None, cleartraits=1 if exact_traits else None)
        args.update(dino_change_args(
            level=level, base_points=base_points, tamed_points=tamed_points, mutated_points=mutated_points,
            is_female=is_female, colors=colors, owner=owner, name=name, imprint_pct=imprint_pct,
            imprinter_name=imprinter_name, imprinter_id=imprinter_id, baby_age=baby_age, neutered=neutered,
            mutations_male=mutations_male, mutations_female=mutations_female,
            heal=heal, wild=wild, kill=kill, destroy=destroy))
        if to is not None:
            args["to"] = ":".join(wire.enc(round(v, 2)) for v in to.position)
        return self.call("dino", args)

    # -- structures --------------------------------------------------------------------

    def structure(self, target: Optional[str] = None, *, by: str = "id", area: Optional[Sequence[float]] = None,
                  owner: Optional[Owner] = None, max_health: Optional[float] = None,
                  health_pct: Optional[float] = None, heal: bool = False, damage: Optional[float] = None,
                  locked: Optional[bool] = None, add_tag: Optional[str] = None, pin: Optional[int] = None,
                  of_team: Optional[int] = None, text: Optional[str] = None,
                  scaled: bool = False, on: Optional[bool] = None, range_: Optional[int] = None,
                  targets: Optional[int] = None) -> List[Dict[str, Any]]:
        """Change structures picked by id, tag or `area=(x, y, r)` or `(x, y, r, z)` (see `query`; with `of_team` to narrow it)
        and return their new states. `owner` moves them to another team. Pins can't be set live.
        `damage` is exact unless `scaled` (see `dino`). `on` switches torches (they need fuel),
        transmitters and the like (mod v0.22). `range_` (0 low, 1 medium, 2 high) and `targets` (0 to 5, a place in the
        game's own list; a new turret has 1) are for turrets (mod v0.29); see `state`."""
        if (range_ is not None or targets is not None) and not self.supports("state"):
            raise Unsupported("a turret's range and targets need mod 0.29")
        if range_ not in (None, 0, 1, 2):
            raise ValueError("range_ is 0, 1 or 2")
        if targets not in (None, 0, 1, 2, 3, 4, 5):
            raise ValueError("targets is 0 to 5")
        if pin is not None:
            raise Unsupported("Pin codes can only be set in the save (the mod can't write them)")
        args: Dict[str, Any] = self._pick(target, by, area)
        if owner is not None:
            args.update(team=owner.team, pid=owner.player_id, pname=owner.player_name, tname=owner.tribe_name)
        args.update(max_health=max_health, health_pct=health_pct, heal=heal or None, damage=damage,
                    scaled=1 if scaled and damage is not None else None,
                    locked=None if locked is None else int(locked), addtag=add_tag, of_team=of_team, text=text,
                    on=None if on is None else int(on), range=range_, targets=targets)
        return list(self.call("structure", args).get("structures", []))

    def state(self, target: Optional[str] = None, *, by: str = "id", area: Optional[Sequence[float]] = None,
              team: Optional[int] = None, cls: Optional[str] = None, page: int = 40) -> List[Dict[str, Any]]:
        """Can a base defend itself: the structures there that need power or fuel, can be switched or shoot. ``[{"id", "class", "pos",
        "team"}]`` and, where it makes sense, ``powered``, ``on``, ``fuel`` (it has some), ``ammo``, ``range`` (0 low to 2 high), ``targets``
        and ``ready`` (a turret that would shoot). Changes nothing. Mod v0.29."""
        args = {**self._pick(target, by, area), "team": team, "class": cls, "limit": page}
        rows: List[Dict[str, Any]] = []
        start: Optional[int] = 0
        while start is not None:
            got = self.call("state", {**args, "from": start or None})
            rows += got["rows"]
            start = got["next"] if got["rows"] else None
        return rows

    # -- items -----------------------------------------------------------------------

    def take(self, item: str, amount: int, *, player: Optional[int] = None, dino: Optional[str] = None, structure: Optional[str] = None,
             part: bool = False) -> int:
        """Take exactly `amount` of an item out of one inventory; returns how many went. `item` is a blueprint (only plain ones count then: no
        blueprints, nothing worn, no gear with stats) or an item's id from `inventory` ("123_456"). With fewer there nothing is taken:
        BridgeError "short", its message says how many there are; `part=True` takes those. Mod v0.29."""
        if sum(v is not None for v in (player, dino, structure)) != 1:
            raise ValueError("give exactly one of player, dino or structure")
        if amount < 1 or amount != int(amount):
            raise ValueError("amount must be a whole number above 0")
        what = {"item": class_path(item)} if "/" in item else {"iid": item}
        where = {"player": player} if player is not None else {"id": dino} if dino is not None else {"kind": "structure", "id": structure}
        return int(self.call("take", {**where, **what, "n": int(amount), "part": part or None})["taken"])

    def fill(self, target: str, items: Sequence[ItemSpec], *, by: str = "id", kind: str = "dino",
             clear: bool = False, listing: bool = False, fresh: bool = False) -> List[Dict[str, Any]]:
        """Add `items` to the inventory of a dino (kind="dino", tamed only) or a structure with
        an inventory (kind="structure"), picked by id or tag. One result per target:
        ``{"id", "added", "failed", "unequipped", ["items"] | "error"}``. "unequipped" names items
        asked equipped that the game refused (e.g. a saddle for another species); they stay in
        the inventory. "held": see `give`; looked at for one target picked by id, unless it is
        `fresh` (just made, so empty)."""
        args: Dict[str, Any] = self._pick(target, by)
        args.update(kind=kind if kind == "structure" else None)
        return self._filled("fill", args, items, clear, listing, fresh)

    def give(self, player_id: int, items: Sequence[ItemSpec], clear: bool = False) -> Dict[str, Any]:
        """Add `items` to an online player's inventory (player = the linked player id).

        A mod before 0.26 writes the asked amount over a part stack that is already there (150 ingots, 10 given: 10
        left). With such a mod, what could land on one isn't sent: it is named in "failed" and in "held".
        From 0.26 on, "short" (when there) says what an entry that was added is short of, because the inventory got full:
        ``{class path: amount}``. Older mods lose that without a word."""
        return self._filled("give", {"player": player_id}, items, clear, False)[0]

    @staticmethod
    def _stacks(it: ItemSpec) -> bool:
        """Whether the game may put it on a stack that is there (tools can't be told from bolas, so they count too)."""
        return not (it.is_blueprint or it.equipped or it.quality_index is not None or any(it.raw().values())
                    or equipment_kind(it.blueprint) in ("armor", "saddle", "shield"))

    def _apart(self, args: Dict[str, Any], items: List[ItemSpec], look: bool) -> Tuple[List[ItemSpec], List[str], List[str]]:
        """For a mod that overwrites part stacks: (what can be sent, with one entry per kind of stackable item; the class
        path of every entry that went into another; the paths held back because the target has some of it)."""
        first: Dict[tuple, int] = {}
        out: List[ItemSpec] = []
        joined: List[str] = []
        for it in items:
            key = (class_path(it.blueprint), it.quality or 0) if self._stacks(it) else None
            if key is not None and key in first:
                at = first[key]
                out[at] = dataclasses.replace(out[at], quantity=out[at].quantity + it.quantity)
                joined.append(key[0])
                continue
            if key is not None:
                first[key] = len(out)
            out.append(it)
        if not look or not any(self._stacks(it) for it in out):
            return out, joined, []
        there: Optional[set] = None                  # None: it didn't say, so everything that stacks waits
        if self._clock() >= self._ask_inv_from:
            try:
                rows = self.inventory(player=args["player"]) if "player" in args else self.inventory(args["id"], kind=args.get("kind") or "dino")
                there = {str(r.get("class")) for r in rows if not r.get("bp")}
            except BridgeError as e:
                if e.code in ("not_found", "no_inventory"):      # the command itself says so; anything else says nothing of what is there
                    there = set()
            except BridgeTimeout:
                self._ask_inv_from = self._clock() + 600
        held = [it for it in out if self._stacks(it) and (there is None or class_path(it.blueprint).rsplit(".", 1)[-1] in there)]
        return [it for it in out if not any(it is h for h in held)], joined, [class_path(h.blueprint) for h in held]

    def _filled(self, verb: str, args: Dict[str, Any], items: Sequence[ItemSpec], clear: bool,
                listing: bool, fresh: bool = False) -> List[Dict[str, Any]]:
        """Send the items in as many requests as the line limit needs; merge the per-target results.
        Cryopods holding a dino are spawned and cryo'd into the target after the plain items. ``fresh``: just made."""
        unread = sorted({f for it in items for f in it.live_unsupported()})
        if unread:
            warnings.warn(f"The live mod can't set {unread} of items: left out", stacklevel=3)
        pods = [it for it in items if it.cryopod is not None]
        items = [it for it in items if it.cryopod is None]
        if pods and not ("player" in args or args.get("kind") == "structure" and "id" in args):
            raise Unsupported("cryopods with a dino go to a player or to one structure picked by id")
        if any(p.cryopod.owner is None for p in pods):              # it would be a wild one, which no pod takes
            raise ValueError("The dino in a cryopod needs an owner")
        joined: List[str] = []
        held: List[str] = []
        try:
            overwrites = bool(items) and not self.has("stacks")
        except BridgeTimeout as e:                   # of its greeting, whose late answer would say nothing about the items
            raise BridgeError(verb, "no_answer", f"nothing was sent: {e}") from e
        if overwrites:
            items, joined, held = self._apart(args, items, look=not (fresh or clear) and ("player" in args or "id" in args))
            if held and not items and not listing:
                names = held + [j for j in joined if j in held]
                label = f"p{args['player']}" if "player" in args else args["id"]
                merged = {label: {"id": label, "added": 0, "failed": ";".join(names), "unequipped": "", "held": ";".join(held)}}
                return self._with_pods(args, pods, merged)
        batches: List[List[str]] = [[]]
        for entry in (it.to_entry() for it in items):
            if batches[-1] and not self._fits(verb, dict(args, items=";".join(batches[-1] + [entry]), clear=1, list=1)):
                batches.append([])
            batches[-1].append(entry)
        merged: Dict[str, Dict[str, Any]] = {}
        paths = [class_path(it.blueprint) for it in items]
        for n, batch in enumerate(batches):
            last, done = n == len(batches) - 1, sum(map(len, batches[:n]))
            try:
                res = self.call(verb, dict(args, items=";".join(batch) or None, clear=(clear and n == 0) or None,
                                           list=(listing and last) or None))
            except BridgeTimeout as e:
                e.items = LostItems(f"p{args['player']}" if "player" in args else args.get("id"), merged, paths[done:done + len(batch)],
                                    paths[done + len(batch):] + [class_path(p.blueprint) for p in pods], held, joined)
                raise
            except BridgeError as e:
                if n == 0:
                    raise
                for m in merged.values():            # what came before is there: the rest counts as failed
                    m["failed"] = ";".join(filter(None, [m["failed"], *paths[done:], f"{e.code}: {e.message}"]))
                break
            self._merge(merged, res, paths[done:done + len(batch)])
        self._settle(merged, joined, held)
        return self._with_pods(args, pods, merged)

    @staticmethod
    def _merge(merged: Dict[str, Dict[str, Any]], res: Mapping[str, Any], asked: Sequence[str] = ()) -> None:
        """One request's answer into the result so far. ``asked``: its entries, which a target with an error didn't get."""
        for t in res.get("targets", []):
            m = merged.setdefault(t["id"], {"id": t["id"], "added": 0, "failed": "", "unequipped": ""})
            if "error" in t:
                m["error"] = t["error"]
                m["failed"] = ";".join(filter(None, [m["failed"], *asked]))
            m["added"] += int(t.get("added", 0))
            if t.get("failed"):
                m["failed"] = ";".join(filter(None, [m["failed"], t["failed"]]))
            if t.get("unequipped"):
                m["unequipped"] = ",".join(filter(None, [m["unequipped"], t["unequipped"]]))
            for row in filter(None, str(t.get("short") or "").split(",")):
                path, _, n = row.rpartition(":")
                m.setdefault("short", {})[path] = m.get("short", {}).get(path, 0) + int(n)
            if "items" in t:
                m["items"] = t["items"]

    @staticmethod
    def _settle(merged: Dict[str, Dict[str, Any]], joined: Sequence[str], held: Sequence[str]) -> None:
        for m in merged.values():
            if "error" in m and not m["added"]:
                m["failed"] = ""
                continue
            m.pop("error", None)                     # e.g. they died between two requests: some of it is there, the rest failed
            missing = [n for n in re.split("[;,]", m["failed"]) if n]
            back = [*held, *(j for j in joined if j in held or j in missing)]        # an entry that went into another shares its fate
            m["added"] += sum(1 for j in joined if j not in held and j not in missing)
            if back:
                m["failed"] = ";".join(filter(None, [m["failed"], *back]))
            if held:
                m["held"] = ";".join(held)

    def known_items(self, error: BridgeTimeout) -> List[Dict[str, Any]]:
        """After a give or fill without an answer: its result as far as it is known. "failed" names what wasn't sent and
        what nobody knows of. Empty when nothing is known."""
        lost = error.items
        return self._closed(lost, {"targets": [{"id": lost.label, "added": 0, "failed": ";".join(lost.asked)}]}) if lost and lost.label else []

    def late_items(self, data: Mapping[str, Any], error: BridgeTimeout) -> List[Dict[str, Any]]:
        """What that give or fill would have returned, now that the answer to its lost request (`late`) is here."""
        return self._closed(error.items or LostItems(None, {}, [], [], [], []), data)

    def _closed(self, lost: LostItems, data: Mapping[str, Any]) -> List[Dict[str, Any]]:
        merged = {k: dict(m, **({"short": dict(m["short"])} if "short" in m else {})) for k, m in lost.before.items()}
        self._merge(merged, data, lost.asked)
        for m in merged.values():
            m["failed"] = ";".join(filter(None, [m["failed"], *lost.unsent]))
        self._settle(merged, lost.joined, lost.held)
        return list(merged.values())

    def _with_pods(self, args: Dict[str, Any], pods: Sequence[ItemSpec], merged: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
        for pod in pods:
            target = {"player": args["player"]} if "player" in args else {"into": args["id"]}
            dino = self.spawn_dino(pod.cryopod).id
            try:
                self.cryo(dino, **target)
            except BridgeTimeout:                       # it may be in the pod by now
                raise
            except BridgeError:                         # refused, so it still stands there: it was only made for the pod
                try:
                    self.destroy(id=dino)
                except (BridgeError, BridgeTimeout) as e:       # what the caller has to know is why there is no pod
                    log.warning("dino %s got no cryopod and may still stand there: %s", dino, e)
                raise
            for m in merged.values():
                m["added"] += 1
        return list(merged.values())

    def cryo(self, dino_id: str, *, player: Optional[int] = None, into: Optional[str] = None,
             pod: Optional[str] = None) -> Dict[str, Any]:
        """Put a live dino into a cryopod in a player's inventory or a container (structure id),
        with the game's own cryo data; the dino leaves the world. `pod` overrides the item class. A wild dino is refused
        (``not_tamed``, mod 0.35); an older mod deleted it and gave an empty pod."""
        if (player is None) == (into is None):
            raise ValueError("give exactly one of player or into")
        return self.call("cryo", {"id": dino_id, "player": player, "into": into, "pod": pod and class_path(pod)})

    def gene_scanner(self, player: int, species: str, traits: Sequence[Any]) -> int:
        """Give an online player a gene scanner that holds `traits` (``Name[tier]``, tier from 0; 1 to 10 of
        them) taken from `species` (a dino class): they go into dinos of that species. Mod v0.20."""
        if not 1 <= len(traits) <= 10:
            raise ValueError("a gene scanner holds 1 to 10 traits")
        self.require("scanner")
        return int(self.call("scanner", {"player": player, "class": class_path(species), "traits": traits_arg(traits)})["traits"])

    def inventory(self, target: Optional[str] = None, *, by: str = "id", kind: str = "dino",
                  player: Optional[int] = None, goods: bool = False) -> List[Dict[str, Any]]:
        """The items of one dino, structure or online player (equipped items have "equipped"). `goods`: only what they can part with, so no
        engrams, implant, skins of the account or worn things (mod 0.32; an older one lists everything: hundreds of lines for a player)."""
        args: Dict[str, Any] = {"player": player} if player is not None else self._pick(target, by)
        args.update(items=None)
        if goods:
            args["goods"] = 1
        if player is None and kind == "structure":
            args["kind"] = "structure"
        targets = self.call("inv", args).get("targets", [])
        if not targets:
            return []
        if "error" in targets[0]:
            raise BridgeError("inv", targets[0]["error"], str(targets[0].get("id")))
        return list(targets[0].get("items", []))

    def _fill_checked(self, target_id: str, items: Sequence[ItemSpec], kind: str = "dino") -> None:
        for t in self.fill(target_id, items, kind=kind, fresh=True):
            if "error" in t:
                raise BridgeError("fill", t["error"], f"{t.get('id')}: inventory not filled")
            if t.get("failed"):
                raise BridgeError("fill", "bad_class", f"{t.get('id')}: {t['failed']}")
            if t.get("unequipped"):
                warnings.warn(f"{t.get('id')}: not equipped (left in the inventory): {t['unequipped']}")

    # -- players -----------------------------------------------------------------------

    def players(self, fields: Optional[Iterable[str]] = None) -> List[Dict[str, Any]]:
        """Online players with a body (dead or alive), one dict each.

        `fields` (mod v0.25) picks the groups of `PLAYER_FIELDS` to include: ``()`` for only the basics, about a tenth
        of the whole answer, or e.g. ``["live"]``. Older mods always give the whole row, like None. The keys:
        ``id`` (linked player id), ``name``, ``tribe``, ``team`` (the tribe id to give their
        dinos and structures), ``pos``, ``level``, ``xp``, ``health``/``health_max``,
        ``weight``/``weight_max``, ``items``/``equipped`` (counts; `inventory(player=)` lists
        them), ``riding`` (``{"id","class"}`` or None), ``dead``, ``admin``, ``deaths``,
        ``kills``, ``tame_kills`` (by their tribe's tames), ``last_death`` (position or None),
        ``account`` (v0.23: the platform account id as the server knows it, the same for every survivor
        of a player; "" when it has none), and from v0.11:

        - ``stats``: every `TRACK_STATS` counter (saved by the mod, so it survives restarts):
          kills by kind, deaths by cause, streaks, knock-outs, damage dealt and taken by kind,
          distance on foot and mounted, play time (total, active, AFK), sessions, respawns,
          longest life, fights, suspect counts;
        - ``tribe_stats``: kills by the tribe's tames;
        - ``live``: ``afk``, ``idle`` (s since the last activity), ``pvp_since`` (s since
          damage from another tribe's player or tame, or None), ``in_combat``, ``alive_for``,
          ``session``, ``xp_per_hour``, ``near_allies``/``near_enemies`` (players within
          ``radius``), ``enemy_structures``, ``flags`` (``"fly,god,"``).

        Older mods give fewer keys (v0.9 only the first five).

        The answer also tells the game's own clock and which start of the server this is; `world_clock` keeps it:
        ``{"day": 163, "time": "Day 163, 17:03:37", "boot": id}`` (``boot`` is None before v0.24)."""
        args: Dict[str, Any] = {}
        if fields is not None:
            groups = [fields] if isinstance(fields, str) else list(fields)
            if set(groups) - set(PLAYER_FIELDS):
                raise ValueError(f"fields are {', '.join(PLAYER_FIELDS)}, not {sorted(set(groups) - set(PLAYER_FIELDS))}")
            if self.has("fields"):
                args["fields"] = ",".join(groups) or "basic"
        res = self.call("players", args)
        self.world_clock = {k: res.get(k) for k in ("day", "time", "boot")}
        return [_with_zeros(row) for row in res.get("players", [])]

    def perf(self, reset: bool = False) -> Dict[str, Any]:
        """How long the mod's own work takes on the server: ``{"since": seconds measured, "rows": [{"name", "runs",
        "avg_ms", "max_ms"}]}``, longest first. Names are ``cmd <verb>``, ``timer <name>`` and ``event <name>``; from mod
        0.26 a search says how it looked (``cmd query structure near``, ``id`` or ``all``: a walk over the map), and a
        batch has a row for each kind of part (``part give``). From 0.28 ``tick <verb>`` is the work of a long command in one tick and
        ``job <verb>`` the time until its answer; ``queue`` is how many are at work or waiting, ``unfinished`` what a restart cut off. One server tick has about 33 ms. `reset` starts the count again after this answer. Mod v0.25; from 0.33 a row also has ``max_at``, the unix seconds of its longest run."""
        res = self.call("perf", {"reset": 1 if reset else None})
        rows = [dict(zip(("name", "runs", "avg_ms", "max_ms", "max_at"), r)) for r in res["rows"]]
        out = {"since": res["since"], "rows": sorted(rows, key=lambda r: -r["max_ms"])}
        return {**out, **{k: res[k] for k in ("queue", "unfinished") if k in res}}

    def track(self, on: Sequence[str] = ("death", "kill")) -> Dict[str, Any]:
        """Subscribe to player events; they come from `events()` with the returned ``sub``.
        Names (`TRACK_EVENTS`): ``death`` (``cause`` player/self/tame/wild/structure/env/
        friendly, ``killer``, ``life`` s), ``kill``, ``ko``, ``hit`` (every hit a player
        takes), ``pvp_hit`` (every hit between player characters, not by their dinos:
        ``attacker``/``victim`` with tribes, ``amount``, ``health_left``, ``weapon`` item,
        ``dtype``, ``friendly``, ``dist``, ``pos``; logged by default), ``combat_start``/``combat_end`` (a fight with another tribe), ``enemy_near``,
        ``enemy_base``, ``suspect`` (teleport/speed/fly/noclip/god), ``session`` (login/
        logout), ``afk``, ``tame_death`` (mod v0.29: a tamed dino died, whatever killed it: ``id``, ``class``, ``name``,
        ``level``, ``pos``, ``team``, ``tname`` and who or what did it as in `watch` "broken"),
        ``tame_owner`` (mod v0.31, logged by default: a tamed dino has another owner: ``id``, ``class`` and the teams ``from`` and ``to``); or ``all``. Every event carries ``ts`` (unix seconds). One
        subscription at a time; calling again replaces it. Some names also go to the game
        log as ``ev *`` lines whether subscribed or not: see `track_config(log=...)`."""
        bad = set(on) - TRACK_EVENTS
        if bad:
            raise ValueError(f"unknown events {sorted(bad)}")
        self._knows_tames(on)
        return self.call("track", {"on": ",".join(on)})

    def _knows_tames(self, names: Sequence[str]) -> None:
        if "tame_death" in names and not self.has("tame_death"):          # an older mod takes the name and never says anything
            raise Unsupported("the event for a dead tame needs mod 0.29")
        if "tame_owner" in names and not self._from_version(0, 31):
            raise Unsupported("the event for a tame's new owner needs mod 0.31")

    def untrack(self) -> None:
        self.call("track", {"off": 1})

    def track_config(self, log: Optional[Sequence[str]] = None, save: bool = False, forget: bool = False, **cfg: float) -> Dict[str, Any]:
        """Change the tracking settings without subscribing; returns ``{"log","cfg",...}``.
        ``cfg`` keys (`TRACK_CFG`, defaults in brackets): ``afk`` [180 s idle], ``radius``
        [12000 = 40 foundations], ``hist_every`` [10 s], ``combat`` [60 s without PvP damage
        ends a fight], ``tp_dist`` [20000 in one 3 s scan], ``foot_speed`` [2000/s],
        ``near_every`` [15 s between structure counts], ``records`` [1; 0 (mod 0.34): the server
        keeps nothing about players: no counters, no path, no names, no places of death, empty rows
        in `stored_events`. What was kept before stays until ``forget``]. ``forget`` (mod 0.34):
        take away for good what was kept about all players; the numbers of the events go on. ``log``: the event names always
        written to the game log as ``[AB] ev * <name> {...}`` (for log hooks; ``[]`` for
        none). ``save``: write the stats store now (the mod saves every 60 s anyway)."""
        bad = set(cfg) - TRACK_CFG
        if bad:
            raise ValueError(f"unknown settings {sorted(bad)}")
        if "records" in cfg and not self._from_version(0, 34):
            raise Unsupported("keeping no records about players needs mod 0.34")
        if forget and not self._from_version(0, 34):
            raise Unsupported("taking away what was kept about players needs mod 0.34")
        args: Dict[str, Any] = {"set": 1, **cfg}
        if log is not None:
            self._knows_tames(log)
            args["log"] = ",".join(log) or "none"
        if save:
            args["save"] = 1
        if forget:
            args["forget"] = 1
        return self.call("track", args)

    def history(self, player: Optional[int] = None, since: int = 0, limit: int = 300) -> Dict[str, Any]:
        """Position history rows after sequence number `since`: ``{"seq","oldest","next",
        "rows":[HistRow,...]}``. Pass ``next`` as `since` to continue; `iter_history` does it."""
        args: Dict[str, Any] = {"since": since, "limit": limit}
        if player is not None:
            args["player"] = player
        res = dict(self.call("history", args))
        res["rows"] = [HistRow.parse(r) for r in res.get("rows", [])]
        return res

    def iter_history(self, player: Optional[int] = None, since: int = 0, limit: int = 300):
        """Every history row after `since`, page by page (the mod keeps the last 20000 rows)."""
        while True:
            page = self.history(player=player, since=since, limit=limit)
            yield from page["rows"]
            if page["next"] <= since or page["next"] >= page["seq"]:
                return
            since = page["next"]

    def stored_events(self, since: int = 0, limit: int = 200) -> Dict[str, Any]:
        """What the mod keeps in the world save (v0.24): the events after row `since`, oldest first:
        ``{"seq","oldest","next","cap","boots":[(row, id),..],"rows":[StoredEvent,..]}``. ``oldest`` above ``since + 1``: the
        list went round and rows are gone. Pass ``next`` as `since` to go on; `iter_stored_events` does it. The tables
        with players and class names are read once and again when they grew."""
        tables = self._ev_tables
        res = dict(self.call("events", {"since": since, "limit": limit, "who": len(tables["who"]), "names": len(tables["names"])}))
        if res["who_n"] < len(tables["who"]) or res["names_n"] < len(tables["names"]) or res["boots"] != tables.get("boots", res["boots"]) \
                or res.get("meta", 0) != tables.get("meta", res.get("meta", 0)):
            tables = self._ev_tables = {"who": {}, "names": {}}          # the server started: the world may have gone back, or be another one; or somebody made it forget the players (0.34)
            again = self.call("events", {"since": res["seq"], "limit": 1, "who": 0, "names": 0})
            res["who"], res["names"] = again["who"], again["names"]
        tables["boots"], tables["meta"] = res["boots"], res.pop("meta", 0)
        tables["who"].update({r[0]: evstore.Who(*r) for r in res.pop("who")})
        tables["names"].update({r[0]: r[1] for r in res.pop("names")})
        res["rows"] = [evstore.unpack(r, tables["who"], tables["names"]) for r in res["rows"]]
        res["boots"] = evstore.boots(res["boots"])
        return res

    def iter_stored_events(self, since: int = 0, limit: int = 200) -> Iterator[evstore.StoredEvent]:
        while True:
            page = self.stored_events(since, limit)
            yield from page["rows"]
            if page["next"] >= page["seq"] or page["next"] <= since:
                return
            since = page["next"]

    def stored_who(self, fresh: bool = False) -> List[evstore.Who]:
        """Every player and tribe the mod has counters or events of, with the player's account and last name."""
        if fresh or not self._ev_tables["who"]:
            self._ev_tables = {"who": {}, "names": {}}
            self.stored_events(since=2 ** 31 - 2, limit=1)
        return [w for r, w in sorted(self._ev_tables["who"].items()) if r]

    def deathcaches(self, player: int, radius: float = 1500, last: int = 5) -> List[Dict[str, Any]]:
        """What is at a player's last death spots, newest first: ``{"ts","pos","bodies":[{name,
        team,items,pos}],"caches":[{kind:"cache"|"dropped",class,items,team,id,pos}],"structures",
        "structures_capped","tribes"}``. In ASA the corpse keeps the items for its lifespan
        (30 min by default), so a fresh death shows up under ``bodies``; caches are matched by
        class name ("Cache") and dropped-item bags."""
        return list(self.call("deathcache", {"player": player, "r": radius, "last": last}).get("deaths", []))

    def gear(self, player: int) -> List[Dict[str, Any]]:
        """What an online player carries or wears that is damaged and can be repaired: ``[{"id","class","q","dur","max","worn"}]``. "q" is
        the tier (0 to 5), "worn" is true for what they wear or have on the hotbar. Changes nothing. From mod 0.32."""
        return list(self.call("gear", {"player": player}).get("items", []))

    def repair(self, player: int, everything: bool = False, items: Optional[Sequence[str]] = None) -> Dict[str, Any]:
        """Make the pieces of `gear` whole again, broken ones too, without materials: what the player wears and has on the hotbar,
        `everything`, or only `items` (their "id" from `gear`; more commands when there are many). ``{"repaired": n}``. Doing it twice does no harm. From mod 0.32."""
        if items is not None:
            left, done = list(items), 0
            while left:
                n = max(1, next((k for k in range(len(left), 0, -1) if self._fits("gear", {"player": player, "repair": ",".join(left[:k])})), 1))
                done += int(self.call("gear", {"player": player, "repair": ",".join(left[:n])})["repaired"])
                left = left[n:]
            return {"player": player, "repaired": done}
        return self.call("gear", {"player": player, "repair": "all" if everything else "worn"})

    def stat_points(self, player: int) -> Dict[str, Any]:
        """An online player's stat points, in the order of `STAT_NAMES`: ``{"on","moved","points":[12],"max":[12],"per":[12]}``. "max" is each
        stat's maximum, "per" what one more point adds to it; "on" and "moved" are about `craft_points`. From mod 0.32."""
        return self.call("statpoints", {"player": player})

    def craft_points(self, player: int, on: bool, timeout: Optional[float] = None) -> Dict[str, Any]:
        """Move all of a player's stat points into crafting skill, or (`on` false) bring them back to where they were; points spent in
        between stay. Health, stamina, oxygen, food and water keep their number; what the lower maximum cuts off comes back with
        the points, so the switch heals nobody. Answers like `stat_points`. The world save remembers the old division; after a mindwipe there is nothing to bring
        back, and a death undoes it by itself (the game keeps the old division). Doing it twice does nothing more. Error "too_many": over 254 points. From mod 0.32."""
        return self.call("statpoints", {"player": player, **({"to": "craft"} if on else {"back": 1})}, timeout)

    def character(self, player: int) -> Dict[str, Any]:
        """The numbers of an online, living player: ``{"level","extra","spend","xp","hexagons","craft","points":[12],"now":[12],"max":[12],"per":[12]}``, the lists in the order of
        `STAT_NAMES`. "extra" are the levels above 1, "spend" those they have still to give to a stat, "craft" is true while `craft_points` holds their points. From mod 0.37."""
        return self.call("char", {"player": player})

    def set_character(self, player: int, *, extra: Optional[int] = None, points: Optional[Sequence[int]] = None, xp: Optional[float] = None,
                      engram_points: Optional[int] = None, hexagons: Optional[int] = None, now: Optional[Mapping[str, float]] = None) -> Dict[str, Any]:
        """Change the numbers of an online, living player; answers like `character`, read afterwards. Every value is the one it shall be, so sending it again does no harm.
        `extra`: levels above 1. `points`: all 12 stats at once, in the order of `STAT_NAMES`, 0 to 254 each; health and the like keep their number. `now`: by name
        (``{"HEALTH": 200}``), at most the maximum. `engram_points`: the free ones; the game doesn't let the mod read them.
        Points and level stay after a death. Two things to know: a stat put on 0 comes back with its old points after a death, and with fewer `extra` levels than stats
        that have points, only the living body has the points. From mod 0.37."""
        if points is not None and (len(points) != 12 or not all(0 <= int(n) <= 254 for n in points)):
            raise ValueError("points are 12 numbers from 0 to 254")
        args: Dict[str, Any] = {"player": player}
        for key, value in (("extra", extra), ("xp", xp), ("epoints", engram_points), ("hexagons", hexagons)):
            if value is not None:
                args[key] = value
        if points is not None:
            args["points"] = ",".join(str(int(n)) for n in points)
        if now:
            args["now"] = ",".join(f"{STAT_NAMES.index(name)}:{value:g}" for name, value in now.items())
        return self.call("char", args)

    def engrams(self, player: int) -> List[str]:
        """The engrams an online player has unlocked, as class names of their items (`PrimalItemStructure_Campfire_C`). A player can have some 900: 200 to a command.
        From mod 0.36."""
        found: List[str] = []
        while True:
            part = self.call("engram", {"player": player, **({"from": len(found)} if found else {})})
            found += part["has"]
            if not part["has"] or len(found) >= part["all"]:
                return found

    def unlock_engrams(self, player: int, items: Sequence[str], force: bool = False, quiet: bool = False) -> Dict[str, Any]:
        """Unlock engrams for an online player, by the class paths of their items: ``{"player","done","had","refused"}`` with class names; "done" are the
        new ones, "had" those they had before. The game's rules count (level, points, the engrams before it) unless `force`; the points are taken either way, and `force` may bring
        them below zero. `quiet`: the player sees no message on screen. Goes in a few commands when there are many, as the game saves the player at each one. To take one away: `drop_engrams`. From mod 0.36."""
        left, out = list(items), {"done": [], "had": [], "refused": []}
        while left:
            args = lambda n: {"player": player, "give": ",".join(left[:n]), **({"force": 1} if force else {}), **({"quiet": 1} if quiet else {})}
            n = max(1, next((k for k in range(min(len(left), 10), 0, -1) if self._fits("engram", args(k))), 1))
            got = self.call("engram", args(n))
            for k, names in out.items():
                names += got[k]
            left = left[n:]
        return {"player": player, **out}

    def drop_engrams(self, player: int, items: Sequence[str]) -> Dict[str, Any]:
        """Take engrams away from an online player, by the class paths of their items: ``{"player","taken","without","refused","left"}`` with class names; "without" are those
        they didn't have, "left" how many they keep. `engrams` leaves them out at once, but **the player can use them until they have a new body** (after a death; whether a new
        login does it too hasn't been seen yet). The points spent on them don't come back, and engrams that need them stay. From mod 0.38."""
        if not self.has("drop_engrams"):
            raise Unsupported("taking engrams away needs mod 0.38")
        left, out = list(items), {"taken": [], "without": [], "refused": []}
        while True:
            args = lambda n: {"player": player, "drop": ",".join(left[:n])}
            n = max(1, next((k for k in range(min(len(left), 10), 0, -1) if self._fits("engram", args(k))), 1))
            got = self.call("engram", args(n))
            for k, names in out.items():
                names += got[k]
            left = left[n:]
            if not left:
                return {"player": player, **out, "left": got["left"]}

    def hide_engrams(self, names: Sequence[str]) -> Dict[str, Any]:
        """These engrams, and no others, are hidden for everybody: nobody can learn them, who has one keeps it and can still make it. Counts at once and until the server
        restarts. ``{"hidden": how many, "unknown": [names]}``. A name is the engram's class, `EngramEntry_Campfire_C`, or only `Campfire`; the engrams of other mods
        aren't known. **This replaces the lines `OverrideNamedEngramEntries` of Game.ini** until the restart, so give what is hidden there as well. An empty list shows all again.
        Up to 700 at once: with more (the game has about 900) players who are online see the change at their next login only; the server goes by it at once.
        Without an answer (BridgeTimeout) the list of before still counts, or the new one if only the last answer was lost: send the whole list again. From mod 0.37."""
        if not self.has("hide_engrams"):
            raise Unsupported("hiding engrams while the server runs needs mod 0.37")
        left = [n.removeprefix("EngramEntry_").removesuffix("_C") for n in names]
        first, unknown, whole = True, [], self._next_id()      # the lines of one list share a word: the mod takes the list over with the last one only
        while True:
            args = lambda n: {**({"show": "all"} if first else {}), **({"hide": ",".join(left[:n])} if n else {}), **({"more": 1} if n < len(left) else {}),
                              **({"set": whole} if not first or n < len(left) else {})}
            n = next((k for k in range(min(len(left), 60), 0, -1) if self._fits("engram", args(k))), min(len(left), 1))
            got = self.call("engram", args(n))
            unknown += got["unknown"]
            left, first = left[n:], False
            if not left:
                return {"hidden": got["hidden"], "unknown": unknown}

    def hidden_engrams(self) -> List[str]:
        """What `hide_engrams` has hidden since the server started, as short names (`Campfire`). What Game.ini hides isn't in it. From mod 0.37."""
        if not self.has("hide_engrams"):
            raise Unsupported("hiding engrams while the server runs needs mod 0.37")
        return self.engrams_now()["hidden"]

    def engrams_now(self, item: Optional[str] = None) -> Dict[str, Any]:
        """``{"hidden": [names], "used": bool}``: `hidden_engrams`, and whether `hide_engrams` has replaced the list of Game.ini since the server started. An empty list with
        "used" shows every engram; without it Game.ini's still counts. With `item`, the class path of what an engram makes, also "item": whether the game
        hides that one now. The mod names engrams by their place in the game's list of when it was built, so ask this once after a game update. From mod 0.37."""
        if not self.has("hide_engrams"):
            raise Unsupported("hiding engrams while the server runs needs mod 0.37")
        return self.call("engram", {"hidden": 1, "item": item})

    def chibis(self, player: int) -> List[Dict[str, Any]]:
        """The chibis an online player carries or wears: ``[{"id","class","level","xp","worn","mine"}]``; "mine" is the one they marked (`mark_chibi`). From mod 0.32."""
        return list(self.call("chibi", {"player": player}).get("chibis", []))

    def chibi_state(self, player: int) -> Dict[str, Any]:
        """`chibis` and `my_chibi` in one question: ``{"player","mine","chibis"}``. From mod 0.32."""
        return self.call("chibi", {"player": player})

    def move_chibi_xp(self, player: int, source: str, target: str, timeout: Optional[float] = None) -> List[Dict[str, Any]]:
        """All XP of one chibi to another of the same player (their "id" from `chibis`), answered with `chibis` as they are now. What is
        over the most a chibi can have stays with the first. Codes: "no_item", "taken" (`source` is another player's own). Doing it twice does nothing more. From mod 0.32."""
        return list(self.call("chibi", {"player": player, "from": source, "to": target}, timeout).get("chibis", []))

    def set_chibi_xp(self, player: int, item: str, xp: float) -> List[Dict[str, Any]]:
        """Give a chibi exactly this much XP; its level follows: 1 from 30,000, 2 from 135,000, 3 from 540,000, 4 from 1,005,000, 5 from
        2,025,000, which is the most. Answers like `chibis`. From mod 0.32."""
        return list(self.call("chibi", {"player": player, "id": item, "xp": xp}).get("chibis", []))

    def my_chibi(self, player: int) -> Optional[Dict[str, Any]]:
        """The chibi this online player marked as theirs, as it was last seen: ``{"class","level","xp","at"}`` ("at" in unix seconds), or
        None. Whether they have it with them: "mine" in `chibis`. From mod 0.32."""
        return self.call("chibi", {"player": player}).get("mine")

    def mark_chibi(self, player: int, item: str, timeout: Optional[float] = None) -> Dict[str, Any]:
        """This chibi (its "id" from `chibis`) is the player's own from now on, in place of the one before, and can always be brought
        back. Answers ``{"player","mine","chibis"}``. Codes: "no_item", "taken" (another player's own). From mod 0.32."""
        return self.call("chibi", {"player": player, "mine": item}, timeout)

    def bring_chibi(self, player: int, timeout: Optional[float] = None) -> Dict[str, Any]:
        """The player's own chibi back into their inventory, with the level and XP it was last seen with, wherever it is now. There are
        never two: the old one disappears as soon as it is in the inventory of somebody online. Answers like `mark_chibi`. Codes:
        "none_marked", "with_you", "full", "refused". From mod 0.32."""
        return self.call("chibi", {"player": player, "back": 1}, timeout)

    def bags(self, player: int) -> List[Dict[str, Any]]:
        """The bodies and death bags of a player (by linked id) that still have something in them, wherever they are:
        ``[{"id","kind":"body"|"cache","items","left","pos"}]``, "left" in seconds (-1: not known). From mod 0.26.
        From 0.30 also "fit": how many of the items the player can carry now (-1: they are dead or not there). From 0.31
        the account's own skins don't count (every new body has them again), and "free" is how many of the items are other
        skins or chibis."""
        return list(self.call("bag", {"player": player}).get("bags", []))

    def bring_bag(self, player: int, bag: str) -> Dict[str, Any]:
        """Move everything in one of `bags` into the inventory of its living, online owner: ``{"moved","left"}``. What
        doesn't fit stays where it is; from 0.31 "free" says how many of the moved are skins or chibis. BridgeError "no_bag": it isn't there any more, or it is empty."""
        return self.call("bag", {"player": player, "bring": bag})

    def safe_put(self, player: int, item: str, amount: Optional[int] = None) -> Dict[str, Any]:
        """Take a carried item (its "id" from `inventory`) from an online player into the safe: ``{"key","n","item"}``. `amount`
        takes that part of a stack. The safe is a list in the world save, so the item is with the player or in there, also
        after a crash. Codes: "no_item" (not carried, or worn), "bad_amount" (the message says how many there are), "kept"
        (the game did not let go: nothing happened), "spoils" (it has a spoiling time, or is an implant: neither is taken),
        "not_found" (no living player). From mod 0.26."""
        args: Dict[str, Any] = {"player": player, "put": item}
        if amount is not None:
            args["n"] = amount
        return self.call("safe", args)

    def safe_give(self, player: int, key: int) -> Dict[str, Any]:
        """Hand out one thing from the safe to a living, online player, who need not be the one it came from. Codes: "no_key"
        (not in the safe), "full" and "refused" (it is still in the safe)."""
        return self.call("safe", {"player": player, "give": key})

    def safe_list(self, page: int = 50) -> Dict[str, Any]:
        """What is in the safe, and what was handed out: ``{"rows":[{"key","who","n","at","item"}],"gone":{key: player}}``.
        "who" put it in at "at" (unix time); "gone" knows the last 1000. Both are in the world save: after a crash or a wipe
        they say what the world remembers. Keys are random, so an old one never means something new."""
        rows: List[Dict[str, Any]] = []
        n = gone = None
        while True:
            # the hand-overs (some 20 KB when there are 1000) only with the first and the last page: any of them in between shows there
            ends = not rows or len(rows) + page >= n
            res = self.call("safe", {"from": len(rows), "limit": page, "gone": 1 if ends else None})
            if n is not None and (res["n"] != n or ends and res.get("gone") != gone):      # it changed between two pages, so rows moved up: again
                rows, n = [], None
                continue
            n, gone = res["n"], res.get("gone", gone)
            rows += res["rows"]
            if not res["rows"] or len(rows) >= n:
                pairs = (g.split(":") for g in gone or [] if g)
                return {"rows": rows, "gone": {int(k): int(p) for k, p in pairs}}

    def stats(self, who: Optional[str] = None) -> Dict[str, Any]:
        """Saved counters, also of offline players: ``{"stats":{"p123":{"kills":3,..},
        "t456":{..}},"names":{"p123":{"name","tribe","team"}}}``. `who` limits it to one
        key (``"p<player id>"`` or ``"t<tribe id>"``)."""
        res = self.call("stats", {"who": who} if who else None)
        grouped: Dict[str, Dict[str, float]] = {}
        for k, v in res.get("stats", {}).items():
            owner, _, name = k.partition("|")
            grouped.setdefault(owner, {})[name] = v
        return {"stats": grouped, "names": res.get("names", {})}

    def get(self, what: Any, kind: Optional[str] = None, where: Optional[str] = None,
            save: Any = None) -> Dict[str, Any]:
        """The full live state of one thing, by the game's own id (the save's object UUIDs are
        not visible to the game, PIE 2026-12-12). `what` is one of:

        - an arkparse object: a dino, structure, player (`ArkPlayer`), inventory item or tribe;
        - an `ArkGameObject` from a save, or a save UUID with `save=` (the object is read there
          and its DinoID / StructureID / ItemID / PlayerDataID / TribeID used);
        - a live id with `kind`: ``"123_456"`` (dino), ``"s123"`` (structure), a player id,
          ``"<ItemID1>_<ItemID2>"`` (item, as the mod lists it), a tribe id.

        Replies: dinos as `dino()` plus ``stats`` (current and max per stat), ``mutations``,
        ``baby_age``, ``tamer``, ``imprinter_name``, ``owning_player_*``, ``aggression``,
        ``tamed_on_server``, ``uploaded_from``, ``ancestors``, ``traits``, ``items``; structures
        plus ``linked``, ``container``, ``locked``, ``items``; players as
        `players()` plus ``inventory``; items with ``owner`` (``"p<id>"``, a dino or ``"s<id>"``)
        and ``id``, ``name``, ``crafter``, ``crafter_tribe``, ``durability``; tribes with
        ``members`` (saved names, online or not) and ``tame_stats``. Finding an item without
        `where` (``"player"``, ``"dino"``, ``"structure"``) searches every inventory."""
        kind, live_id = live_ref(what, kind, save)
        args: Dict[str, Any] = {"kind": kind, "id": live_id}
        if where:
            args["in"] = where
        got = self.call("get", args)
        return _with_zeros(got) if kind in ("player", "tribe") else got

    def _needs(self, feature: str, what: str) -> None:
        if not self.has(feature):              # an older mod ignores the question and answers with everything else
            raise Unsupported(f"{what} needs mod 0.33 or later; this server runs {self.info.mod}")

    def loot(self) -> Dict[str, Any]:
        """What is changed now by `set_loot` and `set_bag_chance`: ``{"tables":[{"class","mark","crate"}],"chances":[{"class","value","was"}],"filled"}``.
        After a restart of the server it is all the game's own again. "mark" is `bridge.loot.mark` of the table that was sent, "filled" how many crates got ours
        since the start. From mod 0.33."""
        self._needs("loot", "changing loot")
        return self.call("loot", {})

    def set_loot(self, table: Any, path: str = "", own: Any = None, paths: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        """Change what a kind of dino drops or a kind of supply crate holds, now and until the server restarts: ``{"class","mark"}``.
        `table` is a `CrateLoot`, as in a ``ConfigOverrideSupplyCrateItems`` line. `path` (asset path) and `own` (the game's own table, needed when
        `table` appends to it) come from arkparse's loot repository unless given; `paths` are items arkparse doesn't know. Crates that stand there already keep
        what they have. Bags of dinos killed from now on have the new table. ValueError: something the mod can't set; nothing was sent then. From mod 0.33.
        The loot crates that hexagons buy take theirs from shared sets (``/Game/Genesis/CoreBlueprints/LootSets/LootItemSets_LootCrate_lvl1`` and others): give their `path`, from mod 0.38.
        Their number of sets stands in the crate itself, so that of the table does nothing; a crate opened from now on has the new loot, whenever it was bought."""
        from ..config.loot.repository import default_repository
        from . import loot as lootlines
        self._needs("loot", "changing loot")
        known = default_repository().get(table.crate)
        path = (path or (known.path if known else "")).split(".")[0]
        if not path:
            raise ValueError(f"no path known for {table.crate}")
        if path.rsplit("/", 1)[-1].startswith("LootItemSets_") and not self.has("loot_shared"):
            raise Unsupported(f"changing the loot of hexagon crates needs mod 0.38 or later; this server runs {self.info.mod}")
        got: Dict[str, Any] = {}
        for args in lootlines.lines(table, path, lambda a: self._fits("loot", a), own or (known.loot if known else None), paths):
            got = self.call("loot", args)
        return got

    def set_bag_chance(self, dino: str, value: float) -> Dict[str, Any]:
        """How often this kind of dino (asset path) leaves a bag when it dies, 0 to 1, now and until the server restarts: ``{"class","value","was"}``.
        It counts for exactly this class, not for its variants. From mod 0.33."""
        self._needs("loot", "changing loot")
        return self.call("loot", {"chance": dino.split(".")[0], "value": value})

    def reset_loot(self, what: str = "all") -> int:
        """The game's own again, for one class (asset path of a table or a dino) or for all; how many were changed. From mod 0.33."""
        self._needs("loot", "changing loot")
        return int(self.call("loot", {"reset": what.split(".")[0]})["reset"])

    def breeding(self, what: Any, save: Any = None) -> Dict[str, Any]:
        """How far a live dino is with mating, a pregnancy, its cuddles or being tamed. `what` is its id, or a dino from a save, as in
        `get`. Answers the dino as `dino` does, with two things more. The names in them are those of arkparse's `TamedDino`, `TamedBaby` and `Pregnancy`:

        - ``breeding``: ``mating_enabled``, ``next_mating_time`` (None: never had to wait), ``mating_ready_in`` (seconds), ``can_mate``
          (grown up, alive, somebody's, not neutered, not pregnant, wait over; mating may still be switched off), ``pregnancy``, and for a tamed
          baby ``next_cuddle_time``, ``cuddle_in`` (seconds, 0: now), ``wants_cuddle``, ``cuddle_type`` ("PET", "FOOD", "WALK") and
          ``cuddle_food``, all None when it wants no more. Also ``baby``, ``baby_age``, ``dead`` and ``game_time``, the clock of the ``..._time`` ones.
        - ``pregnancy``: None, or ``percentage`` as it was at ``updated_at`` (a mother far from every player isn't counted on), ``time_left``
          as the game tells it (no real pregnancy was seen yet: its unit is not known), and the unborn one: ``level`` (None when the game gives no points), ``base_stat_points``, ``mutated_stat_points``, ``mutations_maternal``,
          ``mutations_paternal``, ``color_set_indices``, ``gender_override``, ``traits``.
        - ``taming``: None for a tame, else ``affinity``, ``required`` and ``percentage``.

        From mod 0.33; from 0.37 with ``imprinter_id``, the account of who imprinted it."""
        self._needs("breeding", "breeding")
        got = self.call("get", {"kind": "dino", "id": live_ref(what, "dino" if isinstance(what, str) else None, save)[1], "fields": "breeding"})
        raw = got["breeding"]
        now, team = float(raw["game_time"]), int(got.get("team") or 0)
        owned = team >= 50000 and team != UNCLAIMED
        mating = raw["next_mating_time"] or None
        ready = max(0.0, mating - now) if mating else 0.0
        cuddle = (raw["next_cuddle_time"] or None) if raw["baby"] and got.get("tamed") else None
        cuddle_in = max(0.0, cuddle - now) if cuddle else None
        kind = CUDDLES[raw["cuddle_type"]] if cuddle and 0 <= raw["cuddle_type"] < len(CUDDLES) else None
        got["breeding"] = {
            "game_time": now, "dead": raw["dead"], "baby": raw["baby"], "baby_age": raw["baby_age"], "mating_enabled": raw["mating_enabled"],
            "next_mating_time": mating, "mating_ready_in": ready,
            "can_mate": owned and not (raw["baby"] or raw["dead"] or got.get("neutered") or raw["pregnancy"]) and ready == 0,
            "pregnancy": self._unborn(raw["pregnancy"]) if raw["pregnancy"] else None,
            "next_cuddle_time": cuddle, "cuddle_in": cuddle_in, "wants_cuddle": cuddle_in == 0 and owned and not raw["dead"],
            "cuddle_type": kind, "cuddle_food": (raw["cuddle_food"] or None) if kind == "FOOD" else None}
        if got["taming"]:
            need = got["taming"]["required"]
            got["taming"]["percentage"] = min(100.0, 100.0 * got["taming"]["affinity"] / need) if need > 0 else 0.0
        return got

    @staticmethod
    def _unborn(raw: Mapping[str, Any]) -> Dict[str, Any]:
        points = lambda values: {name: n for name, n in zip(STAT_NAMES, values) if n}
        try:
            left: Any = float(raw["time_left"])
            left = left if math.isfinite(left) else None
        except ValueError:
            left = raw["time_left"]
        return {"percentage": raw["progress"] * 100, "updated_at": raw["updated_at"] or None, "time_left": left,
                "level": 1 + sum(raw["base"]) + sum(raw["mutated"]) if raw["base"] else None, "base_stat_points": points(raw["base"]), "mutated_stat_points": points(raw["mutated"]),
                "mutations_maternal": raw["mutations_maternal"], "mutations_paternal": raw["mutations_paternal"],
                "color_set_indices": raw["colors"], "gender_override": raw["gender_override"] or None, "traits": raw["traits"]}

    def pod(self, item: Any, where: Optional[str] = None, save: Any = None) -> Dict[str, Any]:
        """The dino in a cryopod that lies in a player's inventory or a container, without letting it out. `item` is the pod's id from
        `inventory`, or a pod from a save. Give `where` ("player" or "structure") when you know it: without it the mod looks through every inventory.
        Answers ``{"id","class","owner","dino","saddle"}``: ``dino`` is None when nothing is stored the game's own way (an empty pod, but also
        an item that is no pod, or a mod's pod that keeps its dino elsewhere: None is no proof that it is empty), else what it is and has, with the names of
        `dino` (``id``, ``class``, ``level``, ``total_level``, points, ``female``, ``name``, ``colors``, ``traits``, ``imprint``, ``mutations``,
        ``baby_age``, ``mating_ready_in``); ``saddle`` says whether a saddle went in with it. Several log lines a pod, so one at a time.
        ValueError when the pod holds something arkparse can't read. From mod 0.33."""
        self._needs("pods", "pod")
        args: Dict[str, Any] = {"kind": "item", "id": live_ref(item, "item" if isinstance(item, str) else None, save)[1], "pod": 1}
        if where:
            args["in"] = where
        got = self.call("get", args)
        held = got["pod"]
        try:
            dino = pods.dino_of(pods.archive_of(held)) if held else None
        except Exception as e:
            raise ValueError(f"cryopod {got['id']}: {e}") from e
        return {"id": got["id"], "class": got["class"], "owner": got["owner"], "dino": dino, "saddle": bool(held) and pods.has_saddle(held)}

    def reset_stats(self, who: Optional[str] = None) -> int:
        """Clear the saved counters (of one ``"p<id>"``/``"t<id>"`` key, or all); returns how many went."""
        args: Dict[str, Any] = {"reset": 1}
        if who:
            args["who"] = who
        return int(self.call("stats", args).get("reset", 0))

    def tp(self, player_id: int, to: Any) -> bool:
        """Teleport an online player to a Transform or an (x, y, z)."""
        pos = to.position if hasattr(to, "position") else tuple(to)
        res = self.call("tp", {"player": player_id, "to": ":".join(wire.enc(round(float(v), 2)) for v in pos)})
        return bool(res.get("moved"))

    def notify(self, text: str, player: Any = "all", secs: Optional[float] = None,
               color: Optional[Sequence[float]] = None, *, area: Optional[Sequence[float]] = None,
               h: Optional[float] = None) -> int:
        """On-screen message for one player (linked id) or "all"; returns how many got it.
        `color` is (r, g, b) from 0 to 1. With `area` (x, y, r[, z]) only for living players within r (flat) of that place, and with
        a z only up to `h` (1500 when left out) above or below it. Mod v0.27; an older one would tell everybody, so it isn't asked."""
        where: Dict[str, Any] = {}
        if area is not None:
            if not self.has("notify_area"):
                raise Unsupported("a message to an area needs mod 0.27")
            where = {**self._pick(None, "id", area), "h": h}
        elif h is not None:
            raise ValueError("h goes with an area")
        res = self.call("notify", {"player": player, "text": text, "secs": secs, **where,
                                   "color": None if color is None else ":".join(str(c) for c in color)})
        return int(res.get("sent", 0))

    def hurt(self, player_id: int, damage: float) -> Dict[str, Any]:
        """Take exactly `damage` health from an online player (armour doesn't count; as much as they have
        left kills them, by nobody): ``{"player", "health", "killed"}``. Mod v0.21."""
        if damage <= 0:
            raise ValueError("damage must be above 0")
        return self.call("hurt", {"player": player_id, "damage": damage})

    def buff(self, player_id: int, add: Optional[str] = None, remove: Optional[str] = None) -> bool:
        """Add or remove a buff (by blueprint) on an online player."""
        if (add is None) == (remove is None):
            raise ValueError("give exactly one of add or remove")
        res = self.call("buff", {"player": player_id, "add": add and class_path(add),
                                 "remove": remove and class_path(remove)})
        return bool(res.get("added", res.get("removed")))

    def cheat(self, as_player: int, command: str) -> None:
        """Run a console command through an online admin's own controller, as if they typed
        it (`cheat GiveItemNum ...`, `cheat SetGodMode 1`, ...). It needs that admin online;
        commands acting on "me" act on them."""
        self.call("cheat", {"as": as_player, "cmd": command})

    # -- foliage ----------------------------------------------------------------------

    def clear(self, x: float, y: float, z: float, r: float, *, dryrun: bool = False,
              regrow: bool = False) -> Dict[str, int]:
        """Clear harvestable foliage (trees, bushes, stones, pick-ups) in the sphere through the
        game's own harvesting, so it regrows like harvested foliage. `z` matters: give the
        ground height (arkparse terrain scan). Returns ``{"found","removed","remaining"}``; up
        to about 1000 elements go per call, so repeat while "remaining" > 0. `dryrun` only
        counts; `regrow` brings the area back now: ``{"regrown","visible"}``."""
        return self.call("clear", {"x": x, "y": y, "z": z, "r": r, "dryrun": dryrun or None,
                                   "regrow": regrow or None})

    @staticmethod
    def _pick(target: Optional[str], by: str, area: Optional[Sequence[float]] = None) -> Dict[str, Any]:
        if area is not None:
            x, y, r, *z = area
            return {"x": x, "y": y, "r": r, **({"z": z[0]} if z else {})}
        if by not in ("id", "tag") or target is None:
            raise ValueError("pick by id or tag, or give an area (x, y, r[, z])")
        return {by: target}

    # -- queries and cleanup (P1) -----------------------------------------------------

    def find(self, kind: str = "dino", cls: Optional[str] = None, team: Optional[int] = None, tag: Optional[str] = None,
             area: Optional[Sequence[float]] = None, page: int = 40, short: bool = False) -> Iterator[ActorRef]:
        """All that match, on the whole map or in `area` (x, y, r[, z]), read page by page: for searches with many answers. The list is made once,
        so nothing comes twice; what is gone meanwhile is left out. Mod v0.29. `short`: only id, class, place, team and whether it is tamed, a
        third of the text (mod 0.35; an older one gives whole rows)."""
        if not self.has("pages"):
            raise Unsupported("a search in pages needs mod 0.29")
        ids = 1 if short and self.has("short_rows") else None
        got = self.call("query", {**(self._pick(None, "id", area) if area is not None else {}), "kind": kind, "class": cls, "team": team, "tag": tag, "page": page, "ids": ids})
        while True:
            for r in got["actors"]:
                yield ActorRef.of(r)
            if got["next"] is None:
                return
            got = self.call("query", {"cursor": got["next"], "page": page, "ids": ids})

    def query(self, x: float, y: float, r: float, kind: str = "dino", cls: Optional[str] = None,
              team: Optional[int] = None, tag: Optional[str] = None, limit: Optional[int] = None,
              z: Optional[float] = None, short: bool = False) -> List[ActorRef]:
        """What is within `r` cm of x, y. Give `z` when you know it: only what is within 100 m above or below counts then,
        and mod 0.26 finds it by place. Without it the mod walks everything on the map in one server tick. `short`: see `find`."""
        rows = self.call("query", {"x": x, "y": y, "z": z, "r": r, "kind": kind, "class": None if cls is None else cls,
                                   "team": team, "tag": tag, "limit": limit,
                                   "ids": 1 if short and self.has("short_rows") else None})
        return [ActorRef.of(r) for r in (rows.get("actors", []) if isinstance(rows, dict) else rows)]

    def eggs(self, cls: Optional[str] = None, team: Optional[int] = None, area: Optional[Sequence[float]] = None, limit: int = 100, wild: bool = False) -> "Eggs":
        """The fertilized eggs that lie on the ground, of wild nests and of players, on the whole map or in `area` (x, y, r): ``{"class","actor","pos","team","by","hatch_s","level",
        "base","mutated","colors","traits",...}``. "class" is the item's; "by" says who dropped it (empty: nobody, so a nest's); "base" and "mutated" are the points
        per stat in the order of `STAT_NAMES`, "level" what it hatches with. A nest is a structure: `find("structure", cls="WyvernNest_C")`.
        `wild` leaves out what a player or a tame dropped, before `limit` counts; "team" doesn't tell them apart. The list has `total`, how many there are, also those over `limit`. From mod 0.37."""
        if not self.has("eggs"):
            raise Unsupported("looking for eggs needs mod 0.37")
        where = {} if area is None else dict(zip("xyr", area[:3]))
        got = self.call("query", {"kind": "egg", "class": cls, "team": team, **where, "limit": limit, "wild": 1 if wild else None})
        out = Eggs({**r, "level": 1 + sum(r["base"]) + sum(r["mutated"])} for r in got["actors"])
        out.total = got["n"]
        return out

    def destroy(self, *, id: Optional[str] = None, x: Optional[float] = None, y: Optional[float] = None,
                r: Optional[float] = None, kind: Optional[str] = None, cls: Optional[str] = None,
                team: Optional[int] = None, tag: Optional[str] = None, dryrun: bool = False, z: Optional[float] = None) -> List[str]:
        """Take away what fits all of these; `z`: see `query`."""
        if id is None and tag is None and r is None:
            raise ValueError("destroy needs an id, a tag or an area (x, y, r)")
        if r is not None and (x is None or y is None):                  # the mod would take 0,0: the middle of the map
            raise ValueError("destroy within r needs x and y")
        res = self.call("destroy", {"id": id, "x": x, "y": y, "z": z, "r": r, "kind": kind, "class": cls,
                                    "team": team, "tag": tag, "dryrun": dryrun or None})
        return list(res.get("ids", [])) if isinstance(res, dict) else list(res)

    def destroy_count(self, **where: Any) -> int:
        """Like `destroy`, but only answers how many: for taking down thousands of pieces. Mod v0.22."""
        if not {"id", "tag", "r"} & set(where):
            raise ValueError("destroy needs an id, a tag or an area (x, y, r)")
        if where.get("r") is not None and (where.get("x") is None or where.get("y") is None):
            raise ValueError("destroy within r needs x and y")
        if "cls" in where:
            where["class"] = where.pop("cls")
        return int(self.call("destroy", dict(where, quiet=1)).get("n", 0))

    # -- events (v0.22) -----------------------------------------------------------------

    WALL_AT_ONCE = 20       # pieces a call: ~26 ms of one server tick

    def wall(self, blueprint: str, columns: Sequence[Sequence[float]], *, rows: int = 1, step: float = 0.0,
             owner: Optional[Owner] = None, health: Optional[float] = None, tag: Optional[str] = None) -> int:
        """Place the same piece in columns: each ``(x, y, z, yaw)`` is the lowest piece, `rows` of them go up
        `step` apart. They aren't linked. Returns how many stand. Mod v0.22."""
        base = {"bp": class_path(blueprint), "rows": rows, "step": step or None, "health": health, "tag": tag,
                "team": owner.team if owner else None, "tname": owner.tribe_name if owner else None}
        most = max(1, self.WALL_AT_ONCE // max(rows, 1))
        runs: List[List[str]] = []
        for column in (":".join(f"{v:.0f}" for v in c) for c in columns):
            if runs and len(runs[-1]) < most and self._fits("wall", dict(base, at=";".join(runs[-1] + [column]))):
                runs[-1].append(column)
            else:
                runs.append([column])
        return sum(int(self.call("wall", dict(base, at=";".join(run)))["placed"]) for run in runs)

    def near(self, x: float, y: float, z: float, r: float, *, h: float = 1500.0,
             kill: Optional[float] = None, bodies: Optional[float] = None, timeout: Optional[float] = None) -> Dict[str, Any]:
        """Who is around a point: living online players and tamed dinos within `r` (flat) and `h` (up and down).
        With `kill`, every dino within that radius dies, wild ones too, and is listed with ``"killed": True``.
        ``{"players": [{"id", "name", "team", "pos", "god", "fly"}], "dinos": [{"id", "class", "name", "tname",
        "team", "tamed", "pos", "killed"}]}``. Mod v0.22.
        With `bodies` (mod v0.30; an older one ignores it), dead dinos within that radius go away and what they carried stays in a bag for half
        an hour; ``"bodies"`` says how many. What a tame killed by this call carried is in a bag at once; its body, if it
        stays, goes with the next call. `timeout`: see `call`."""
        res = self.call("near", {"x": x, "y": y, "z": z, "r": r, "h": h, "kill": kill, "bodies": bodies}, timeout)
        for p in res["players"]:
            p["id"] = int(p.pop("key").lstrip("p") or 0)
        return res

    # -- watch (v0.8) -------------------------------------------------------------------

    def watch(self, target: Optional[str] = None, *, by: str = "id", area: Optional[Sequence[float]] = None,
              kind: str = "dino", on: Sequence[str] = ("death", "destroyed"), team: Optional[int] = None,
              everywhere: bool = False, every: Optional[float] = None, renew: Optional[float] = None) -> Dict[str, Any]:
        """Subscribe to events of dinos or structures picked by id, tag or area (x, y, r[, z]), only those of `team` if given:
        "death", "damage" (amount after the game's scaling), "destroyed" (gone, whatever the reason), and for structures "broken".
        Returns ``{"sub", "on", "ids"}``; events then come from `events()` as ``wire.Event``s with that
        `sub`. Watching an actor again moves it to the new subscription.

        "broken" (mod v0.27): one event for each structure that lost its last health to damage, not for one that `destroy` took away or
        that was picked up, demolished or fell with its floor. Data: ``id``, ``class``, ``pos``, ``team`` (whose it was), ``ts``, ``cause``
        (player, tame, wild, structure, env), ``player`` (their id; of a tame its rider; of a placed explosive such as C4, with cause "structure",
        who placed it; else None), ``tribe`` (of who did it), ``dino`` (a dino
        did it, ridden or not), ``mount`` (class of the dino the player sat on), ``weapon`` (item in their hand at that moment), ``causer``
        (class of what did the damage: a projectile, an explosive, a dino) and ``dtype``. Many at once come over a few server ticks.

        "damaged" (mod v0.29, structures): the hits of one attacker on one structure in `every` seconds (5 when left out) as one event, with
        the keys of "broken" and ``first`` (time of the first hit), ``hits``, ``amount``, ``health``, ``max_health``. What is waiting comes
        before a "broken".

        `everywhere=True` (mod v0.29, structures, only "damaged" and "broken") watches all of `team`, or of everybody without one, also what is
        built later (looked for again every `renew` seconds). The answer has no ids but ``pending``: a ``watching`` event says when they are all found.

        Subscriptions, and the tags of actors, are gone after a server restart (the ``boot`` event): watch again by area and team."""
        bad = set(on) - {"death", "damage", "destroyed", "broken", "damaged"}
        if bad:
            raise ValueError(f"unknown events {sorted(bad)}")
        if "broken" in on:
            if kind != "structure":
                raise ValueError('"broken" is for kind="structure"')
            if not self.has("broken"):
                raise Unsupported("the event for a broken structure needs mod 0.27")
        if "damaged" in on or everywhere:
            if kind != "structure" or everywhere and not set(on) <= {"damaged", "broken"}:
                raise ValueError('"damaged" is for kind="structure", and `everywhere` only for "damaged" and "broken"')
            if everywhere and (target is not None or area is not None):
                raise ValueError("everywhere, or one place: not both")
            if not self.has("raids"):
                raise Unsupported("hits on structures in one event, and watching a whole tribe, need mod 0.29")
        elif every is not None:
            raise ValueError('every goes with "damaged"')
        if renew is not None and not everywhere:
            raise ValueError("renew goes with everywhere")
        args: Dict[str, Any] = ({} if team is not None else {"all": 1}) if everywhere else self._pick(target, by, area)
        args.update(kind="structure" if kind == "structure" else None, on=",".join(on), team=team, every=every, renew=renew)
        return self.call("watch", args)

    def unwatch(self, sub: str) -> int:
        """End a subscription; returns how many actors it still had."""
        return int(self.call("unwatch", {"sub": sub}).get("removed", 0))

    # -- zones, orders (v0.29) ----------------------------------------------------------

    def zone(self, name: str, area: Optional[Sequence[float]] = None, *, corners: Optional[Sequence[Sequence[float]]] = None, height: Optional[Sequence[float]] = None,
             every: Optional[float] = None, no_building: bool = False, no_wild: bool = False, free: Sequence[int] = ()) -> Dict[str, Any]:
        """Watch who comes and goes: a circle `area` (x, y, r) or a polygon `corners` [(x, y), ...], at any height or within `height` (z, h: h up and down).
        Returns ``{"sub", "name", "inside": [player ids]}``; then ``enter`` and ``leave`` events (``zone``, ``player``, ``pos``, ``why`` moved/died/logout),
        looked at `every` seconds (0.2 to 60; 0.5 when left out). The same name replaces a zone.

        `no_building` takes away what players place inside, but not of the tribes in `free`: a ``built`` event each. `no_wild` takes ALL wild dinos
        inside away, also those that are there already; unconscious ones stay. These two rules don't go by `every` but by `config(zone_rules_s=)`,
        2 seconds for all zones: a piece or a wild dino can be there for about 2 seconds, at worst about 4, and longer with very much in the zones. Zones are gone after a server restart: make them again. Mod v0.29."""
        if (area is None) == (corners is None):
            raise ValueError("a zone is a circle (area) or a polygon (corners)")
        if corners is not None and not 3 <= len(corners) <= 32:
            raise ValueError("a polygon has 3 to 32 corners")
        rules = [r for r, on in (("nobuild", no_building), ("nowild", no_wild)) if on]
        where = {"x": area[0], "y": area[1], "r": area[2]} if area is not None else {"poly": ";".join(f"{x:.0f}:{y:.0f}" for x, y in corners)}
        z, h = height if height is not None else (None, None)
        return self.call("zone", {"name": name, **where, "z": z, "h": h, "every": every, "rules": ",".join(rules) or None, "free": ",".join(map(str, free)) or None})

    def zones(self) -> List[Dict[str, Any]]:
        """``[{"name", "sub", "inside", "rules", "built", "wild"}]``: the last two count what the rules took away."""
        return list(self.call("zone", {"list": 1})["zones"])

    def zone_off(self, name: str = "*") -> int:
        """End one zone, or all; returns how many."""
        return int(self.call("zone", {"off": name})["off"])

    def order(self, target: Optional[str] = None, *, by: str = "id", area: Optional[Sequence[float]] = None, of_team: Optional[int] = None, follow: Optional[int] = None,
              stay: bool = False, stance: Optional[str] = None, attack: Union[str, int, None] = None) -> List[Dict[str, Any]]:
        """Order tamed dinos: `follow` a player or `stay`, a `stance` (passive, neutral, aggressive, flee), `attack` a dino (id) or a player (number).
        A wild dino to attack must be within 150 m of the first tame. The game drops `follow` within seconds for a dino of another tribe than the player.
        `attack` without a `stance` leaves the dino on "attack my target".
        Returns ``[{"id", "follow", "stance", "attack"}]`` as the game has it afterwards; ``stance``
        is None for the game's "attack my target", which a new tame has too. Mod v0.29."""
        if follow is not None and stay:
            raise ValueError("follow or stay, not both")
        if stance not in (None, "passive", "neutral", "aggressive", "flee"):
            raise ValueError("stance is passive, neutral, aggressive or flee")
        if follow is None and not stay and stance is None and attack is None:
            raise ValueError("no order given")
        return list(self.call("order", {**self._pick(target, by, area), "of_team": of_team, "follow": follow, "stay": stay or None, "stance": stance,
                                        "attack": f"p{attack}" if isinstance(attack, int) else attack})["dinos"])

    # -- events -----------------------------------------------------------------------

    def events(self, timeout: float = 0.0) -> Iterator[wire.Event]:
        """Events received so far, reading for up to `timeout` seconds for more."""
        end = self._clock() + timeout
        while True:
            self._absorb(self.transport.read())
            while self._events:
                yield self._events.pop(0)
            if self._clock() >= end:
                return
            self._sleep(self.poll)
