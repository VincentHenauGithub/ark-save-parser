"""A stand-in for the mod, for tests and for trying the client without a server.

`FakeMod` answers request lines the way the mod does, keeping a small in-memory world.
Its answers have the names and types the mod's have: tests hold them against ``asyncapi.yaml``.
What it keeps for itself (an item's ``dino``, a structure's ``links``) is in `world` and `players`.
"""
from __future__ import annotations

import copy
import itertools
import math
import re
import random
import time
from typing import Any, Dict, List, Optional, Tuple

from . import evstore, wire
from .client import PLAYER_FIELDS
from .spec import STAT_NAMES, equipment_kind

P1_VERBS = ["hello", "spawn", "dino", "query", "destroy", "fill", "give", "inv",
            "structure", "tp", "notify", "buff", "cheat", "clear", "cryo", "watch", "unwatch", "players", "track",
             "history", "stats", "get", "deathcache", "batch", "link", "config", "scanner", "hurt", "wall", "near", "events", "perf", "bag", "safe",
             "take", "state", "zone", "order", "made", "gear", "statpoints", "chibi", "loot", "engram", "char"]
SINCE = {"char": (0, 37), "engram": (0, 36), "loot": (0, 33), "events": (0, 24), "perf": (0, 25), "bag": (0, 26), "safe": (0, 26), "take": (0, 29), "state": (0, 29), "zone": (0, 29), "order": (0, 29), "made": (0, 30), "gear": (0, 32), "statpoints": (0, 32), "chibi": (0, 32)}         # verbs the older versions FakeMod can play don't have
# v0.18 safety settings (`config`): the real mod keeps them in its saved store
SEC_DEFAULTS = {"enabled": 1.0, "max_destroy_r": 50000.0, "max_spawns_min": 600.0, "cryo_cooldown_s": -1.0, "cryo_sickness_s": -1.0, "one_log": 0.0, "queue_ms": 5.0, "zone_rules_s": 2.0}
EGG = {"kind": "egg", "class": "PrimalItemConsumable_Egg_Wyvern_Fertilized_C", "actor": "DroppedItemGeneric_FertilizedEgg_C_1", "pos": [0, 0, 0], "team": 0, "by": "", "hatch_s": 17999.0, "base": [0] * 12,
       "mutated": [0] * 12, "colors": [0] * 6, "traits": [], "mutations_maternal": 0, "mutations_paternal": 0, "gender_override": 0}      # an egg on the ground (0.37)
AREA_VERBS = ("destroy", "clear", "dino", "structure", "near", "order")
QUIET_VERBS = ("hello", "query", "inv", "players", "history", "stats", "get", "deathcache", "batch",
               "track", "watch", "unwatch", "near", "events", "perf", "state", "made")
SCALE = 0.35          # the game's damage reduction in the fake (the lab saw 100 -> 35 on a box)
NO_INVENTORY = ("Wall", "Foundation", "Ceiling", "Floor", "Ramp", "Pillar", "Roof", "Door", "Stairs")
# v0.11 player stats, the same names and defaults as the mod
PSTATS = ["kills", "kills_player", "kills_tame", "kills_wild", "kills_friendly",
          "deaths", "deaths_player", "deaths_tame", "deaths_wild", "deaths_structure", "deaths_env",
          "deaths_self", "deaths_friendly", "kill_streak", "best_kill_streak", "death_streak",
          "worst_death_streak", "knockouts", "kos_dealt",
          "dmg_dealt_player", "dmg_dealt_tame", "dmg_dealt_wild", "dmg_dealt_structure", "dmg_dealt_friendly",
          "dmg_dealt_other", "dmg_taken_player", "dmg_taken_tame", "dmg_taken_wild", "dmg_taken_structure",
          "dmg_taken_env", "dmg_taken_self", "dmg_taken_friendly",
          "dist_foot", "dist_mounted", "play_total", "play_active", "play_afk", "sessions", "respawns",
          "life_longest", "fights", "suspect_teleport", "suspect_speed", "suspect_fly", "suspect_noclip",
          "suspect_god", "hits_dealt_player", "hits_taken_player"]
TSTATS = ["kills", "kills_player", "kills_tame", "kills_wild", "kills_friendly"]
CFG = {"afk": 180.0, "radius": 12000.0, "hist_every": 10.0, "combat": 60.0, "tp_dist": 20000.0,
       "foot_speed": 2000.0, "near_every": 15.0, "near_cap": 500.0, "records": 1.0}
LOG_DEFAULT = "death,kill,ko,pvp_hit,combat_start,combat_end,enemy_near,enemy_base,suspect,session"          # from 0.31 also tame_owner
HIST_CAP = 20000
MADE_CAP = 2000
EV_CAP = 50000
WILD_LEVELED = ["HEALTH", "STAMINA", "OXYGEN", "FOOD", "WEIGHT", "MELEE_DAMAGE"]


_ITEM_IDS = itertools.count(5000)


def _new_item_id() -> str:
    """Like the mod's "<ItemID1>_<ItemID2>"."""
    return f"{next(_ITEM_IDS)}_{next(_ITEM_IDS)}"


def _points(text: str) -> Dict[str, int]:
    out = {}
    for part in filter(None, (text or "").split(",")):
        k, _, v = part.partition(":")
        if k not in STAT_NAMES:
            raise ValueError(k)
        out[k] = int(v)
    return out


class FakeMod:
    """A Transport whose other end is a simulated ArkparseBridge mod."""

    replies = "log"

    def __init__(self, verbs: Optional[List[str]] = None, map_name: str = "TheIsland_WP",
                 drop_first: int = 0, players: Optional[List[int]] = None, store: Optional[Dict[str, Any]] = None,
                 saved: Optional[Dict[str, Any]] = None, clock: float = 1_800_000_000.0, version: str = "0.25"):
        """`version` "0.22", "0.23" or "0.24" plays that mod: without the later verbs, answers and `hello` keys."""
        self.version = tuple(int(n) for n in version.split(".")[:2])
        self.mod = f"{self.version[0]}.{self.version[1]}.0-fake"
        self.verbs = verbs or [v for v in P1_VERBS if self.version >= SINCE.get(v, (0, 0))]
        self.perf: Dict[str, int] = {}       # "cmd <verb>" -> runs
        self.perf_from = 0.0
        self.map = map_name
        self.world: Dict[str, Dict[str, Any]] = {}
        self.sent: List[str] = []
        self._out: List[str] = []
        self._done: Dict[str, List[str]] = {}
        self._ids = itertools.count(1000)
        self.solid = False                   # True: `tp` refuses a place where a living player stands, as the game can
        self.once = self.version >= (0, 24)  # a resent line isn't run again
        self.untameable: set = set()         # class names the game doesn't tame: before 0.35 it stayed wild behind an "ok"
        self.asleep_far: set = set()          # wild dinos far from every player: before 0.25 the game removes one that is moved
        self._leaving: set = set()
        self.drop_first = drop_first          # simulate lost replies
        self.slow: Dict[str, int] = {}        # 0.28: verb -> how often a resend hears "working" before the answer comes ("stuck" in it: nothing moves)
        self._jobs: Dict[str, List[Any]] = {}
        self.unfinished: List[Dict[str, Any]] = [dict(j) for j in (saved or {}).get("jobs", [])] if self.version >= (0, 28) else []      # long commands the last restart cut off
        self.tame_was: Dict[str, List[str]] = {}      # 0.31: tame -> its owners since the server started, newest first: "team:since", at most 4
        self._parts_done = 0
        self.breed: Dict[str, Dict[str, Any]] = {}    # 0.33: dino -> what `get fields=breeding` says otherwise than for a dino nothing goes on with (test helper)
        self.foliage: List[List[float]] = []  # harvestable elements [x, y, z, visible]
        self.stack_size: Optional[int] = None  # how many of a stackable item fit in one slot (None: any number)
        self.safe: List[Dict[str, Any]] = copy.deepcopy((saved or {}).get("safe", []))             # goods in the world save (0.26 `safe`), and "key:player" of what was handed out
        self.safe_gone: List[str] = list((saved or {}).get("safe_gone", []))
        self.craft: Dict[int, Dict[str, Any]] = copy.deepcopy((saved or {}).get("craft", {}))     # 0.32: player -> {"was", "n"}, whose points are in crafting
        self.chibi_own: Dict[int, Dict[str, Any]] = copy.deepcopy((saved or {}).get("chibi_own", {}))      # 0.32: player -> {"mark", "item", "at"}, the chibi that is theirs
        self.chibi_gone = set((saved or {}).get("chibi_gone", ()))      # marks of chibis that came back anew
        self.made: List[Dict[str, Any]] = copy.deepcopy((saved or {}).get("made", []))             # 0.30: what `spawn keep=1` made, oldest first
        self.made_since = int((saved or {}).get("made_since", clock))                             # from when on that list is complete
        self.bags: List[Dict[str, Any]] = []             # dead bodies and death bags (0.26 `bag`)
        self._bag_n = 0
        self.slot_limit: Dict[str, int] = {}  # inventory label ("p<id>", a structure id) -> max items (test helper)
        self.watch_sub: Dict[str, str] = {}   # actor id -> subscription
        self.watch_on: Dict[str, List[str]] = {}
        self.watch_every: Dict[str, float] = {}               # 0.29: subscription -> seconds its hits are gathered
        self.watch_wide: Dict[str, Dict[str, Any]] = {}       # 0.29: team, or "all" -> its standing watch
        self.hits: Dict[Tuple[str, str], Dict[str, Any]] = {}  # (structure, attacker) -> the hits not told yet
        self.zones: Dict[str, Dict[str, Any]] = {}            # 0.29: name -> zone
        self._ruled_at = -1e9                                 # when the rules of all zones were last looked at
        self._deep = 0                                        # how many batches the command at work stands in
        self.searches: Dict[str, Dict[str, Any]] = {}         # 0.29: what `query page=` found
        self.track_sub = ""                    # player tracking: one subscription
        self.track_on: List[str] = []
        # v0.11 stats: "<who>|<name>" -> value (saved in `store` by save, like the mod's SaveGame slot)
        store = store if store is not None else {}
        self.store = store
        # v0.24: counters and events live in the world save (`saved`: what world_save() gave back, None = a new world).
        # The slot's counters of an older mod come along once, into a world without a store.
        ev = copy.deepcopy({k: v for k, v in saved.items() if not k.startswith(("safe", "made", "jobs", "craft", "chibi"))}) if saved else {"rows": {}, "seq": 0, "day_secs": 86400 + 12 * 3600, "cap": EV_CAP, "boots": "", "who": ["|"], "names": [""], "Stats": dict(store.get("Stats", {}))}
        if saved:
            store.pop("Stats", None)                   # moved: a wiped world must not find them again
        self.ev = ev
        ev.setdefault("day_secs", 86400 + 12 * 3600)   # the game's own clock, in the world save like the real one
        self.day_speed = 13.0                          # game seconds per second (measured on the live server, 2026-12-26)
        self.stats: Dict[str, float] = ev["Stats"]
        self.pairs: Dict[Tuple[int, int], Dict[str, float]] = {}
        self.boot = random.randrange(1, 2_000_000_000)
        self.names: Dict[str, Dict[str, Any]] = dict(store.get("Names", {}))
        self.meta_rev = 0
        self.cfg: Dict[str, float] = {k: v for k, v in {**CFG, **store.get("Cfg", {})}.items() if k != "records" or self.version >= (0, 34)}
        log_default = LOG_DEFAULT + (",tame_owner" if self.version >= (0, 31) else "")
        self.log_on: str = store.get("LogOn", log_default) if store.get("LogCustom") else log_default
        self.deny: str = store.get("Deny", "cheat" if self.version >= (0, 23) else "")      # verbs refused, saved at once
        self.log_custom: bool = bool(store.get("LogCustom"))
        self.hist: List[str] = list(store.get("Hist", []))
        self.hist_seq: int = int(store.get("HistSeq", 0))
        self.death_log: Dict[str, List[str]] = {k: v.split(";") for k, v in store.get("DeathLog", {}).items()}
        self.live: Dict[str, Dict[str, Any]] = {}      # "p<id>" -> this run's state
        self.clock = clock                   # unix time; tick() moves it
        self.now = 100.0                               # game seconds (never 0 on a server: 0 means "never")
        # online players by linked id: position, inventory, buffs, notifications, commands run as them
        self.players: Dict[int, Dict[str, Any]] = {
            pid: {"pos": [0.0, 0.0, 0.0], "items": [], "buffs": set(), "notes": [], "cmds": [],
                  "name": f"Player {pid}", "tribe": f"Tribe of Player {pid}", "team": 1_300_000_000 + pid,
                  "level": 1, "xp": 0.0, "dead": False, "riding": None, "last_death": None,
                  "admin": False, "flags": set(), "ko": False}
            for pid in (players or [])}
        self._ev("boot", amount=self.boot)
        fresh = not ev["boots"]
        ev["boots"] = (ev["boots"] + f"{ev['seq']}@{self.boot};")[-1500:]
        if saved is not None:                          # a restart: whoever was reading the log sees the mod start
            self._out += [*(wire.event_line("*", "unfinished", j) for j in self.unfinished),
                          wire.event_line("*", "events", {"seq": ev["seq"], "who": len(ev["who"]), "new": fresh}),
                          wire.event_line("*", "boot", {"proto": wire.PROTOCOL, "mod": self.mod})]
        for pid in self.players:
            self._login(pid)

    # -- the store in the world save (v0.24) ----------------------------------------------------
    def world_save(self) -> Dict[str, Any]:
        """What the .ark would hold now: `FakeMod(saved=...)` starts a server on it."""
        return copy.deepcopy({**self.ev, "safe": self.safe, "safe_gone": self.safe_gone,
                              **({"craft": self.craft} if self.craft else {}), **({"chibi_own": self.chibi_own, "chibi_gone": self.chibi_gone} if self.chibi_own or self.chibi_gone else {}),
                              **({"made": self.made, "made_since": self.made_since} if self.version >= (0, 30) else {}),
                              **({"jobs": [{"id": k, "verb": j[2], "done": 0, "of": 1} for k, j in self._jobs.items()]} if self._jobs else {})})

    def _who(self, key: str) -> int:
        """The table row of "p<id>" / "t<team>" ("<key>|<name>" kept); 0 = nobody."""
        if not key or key[0] == "t" and int(key[1:]) < 50000:
            return 0
        for i, w in enumerate(self.ev["who"]):
            if w.split("|")[0] == key:
                return i
        self.ev["who"].append(key + "|")
        return len(self.ev["who"]) - 1

    def _ev(self, kind: str, by: str = "", to: str = "", cause: str = "env", friendly: bool = False, to_level: int = 0,
            pos=None, amount: float = 0, cls: str = "", by_team: int = 0, to_team: int = 0) -> int:
        ev = self.ev
        ev["seq"] += 1
        if kind != "boot" and not self._records():      # the number counts, the row stays empty
            ev["rows"][(ev["seq"] - 1) % ev["cap"]] = f"{ev['seq']},0,0,0,0,0,0,0"
            return ev["seq"]
        if cls and cls not in ev["names"]:
            ev["names"].append(cls)
        lvl = lambda k: self.players.get(int(k[1:]), {}).get("level", 0) if k[:1] == "p" else 0
        afk = to[:1] == "p" and bool(self.live.get(to, {}).get("afk"))
        ev["rows"][(ev["seq"] - 1) % ev["cap"]] = evstore.pack(
            ev["seq"], int(self.clock), kind, self._who(by), self._who(to), self._who(f"t{by_team}"), self._who(f"t{to_team}"), cause, friendly,
            afk, lvl(by), max(to_level, lvl(to)), pos, round(amount), ev["names"].index(cls))
        return ev["seq"]

    def _ev_fight(self, a: int, v: int, amount: float, friendly: bool, pos, teams) -> Dict[str, int]:
        """Damage of a to v: one row per fight, which grows."""
        ev, p = self.ev, self.pairs.setdefault((a, v), {"seq": 0, "at": -1e9, "sum": 0.0, "hits": 0})
        if not (p["seq"] > max(0, ev["seq"] - ev["cap"]) and self.now - p["at"] <= self.cfg["combat"]):
            p.update(sum=0.0, hits=0, seq=self._ev("damage", f"p{a}", f"p{v}", "player", friendly, pos=pos, by_team=teams[0], to_team=teams[1]))
        p.update(at=self.now, sum=p["sum"] + amount, hits=p["hits"] + 1)
        i = (p["seq"] - 1) % ev["cap"]
        old = ev["rows"][i].split(",")
        if self._records():
            ev["rows"][i] = ",".join(old[:6] + [str(round(p["sum"])), str((int(old[7]) & ~65535) + min(65535, p["hits"]))])      # the height stays
        return {"n": p["seq"], "hits": p["hits"], "sum": round(p["sum"])}

    def _v_events(self, req_id, args):
        ev = self.ev
        if "cap" in args:
            cap = int(args["cap"])
            if not 1000 <= cap <= 200000 or ev["seq"] > min(cap, ev["cap"]):
                return [wire.error_line(req_id, "bad_args", "cap: 1000 to 200000, and only while the list is not full")]
            ev["cap"] = cap
        seq, cap = ev["seq"], ev["cap"]
        oldest = max(1, seq - cap + 1)
        start = max(oldest, int(args.get("since", 0)) + 1)
        last = min(seq, start + max(1, min(1000, int(args.get("limit", 200)))) - 1)
        who = []
        for i in range(int(args.get("who", 1000000)), len(ev["who"])):
            key, name = ev["who"][i].split("|", 1)
            p = self.players.get(int(key[1:]), {}) if key[:1] == "p" else {}
            who.append([i, key, name, p.get("account", ""), self._who(f"t{p.get('team', 0)}") if p else 0])
        return [wire.reply_line(req_id, {
            "seq": seq, "oldest": oldest, "next": last, "cap": cap, "boots": ev["boots"], **({"meta": self.meta_rev} if self.version >= (0, 34) else {}), "who_n": len(ev["who"]), "names_n": len(ev["names"]),
            "rows": [ev["rows"][(i - 1) % cap] for i in range(start, last + 1)], "who": who,
            "names": [[i, ev["names"][i]] for i in range(int(args.get("names", 1000000)), len(ev["names"]))]})]

    # Transport
    def send(self, line: str) -> Optional[str]:
        self.sent.append(line)
        req_id, verb, args = wire.parse_request(line)
        if self.once and req_id in self._done:                     # a resent line: answer again, don't act
            out = self._done[req_id]
            if req_id in self._jobs:                                # still at it: says so, and doesn't run it again
                job = self._jobs[req_id]
                job[0] -= 1
                self._parts_done += "stuck" not in self.slow
                if job[0] > 0:
                    out = [wire.event_line("*", "working", {"id": req_id, "verb": verb, "done": 0, "of": 1, "all": self._parts_done})]
                else:
                    del self._jobs[req_id]
        elif self.version >= (0, 28) and self.slow.get(verb):
            self._done[req_id] = self._handle(req_id, verb, args)
            self._jobs[req_id] = [self.slow[verb] + 1, verb == "batch" and any(c.split()[:1] == ["spawn"] for c in args.get("cmds", "").split("|")), verb]
            out = []
        else:
            out = self._handle(req_id, verb, args)
            self._done[req_id] = out
            self.perf[f"cmd {verb}"] = self.perf.get(f"cmd {verb}", 0) + 1
        if self.drop_first > 0:
            self.drop_first -= 1
            return None
        self._out.extend(out)
        return None

    def read(self) -> List[str]:
        out, self._out = self._out, []
        return [f"2026.12.10_12.00.00: {line}" for line in out]   # log lines carry a timestamp

    # the simulated mod
    def _guard(self, verb: str, args: Dict[str, str]) -> Optional[Tuple[str, str]]:
        """The mod's v0.18 Guard: (code, message) when the command is refused."""
        sec = self.__dict__.setdefault("sec", dict(SEC_DEFAULTS))
        admin = verb in ("hello", "config")
        if not admin and sec["enabled"] < 0.5:
            return "disabled", "the bridge is off (config enabled=1)"
        if not admin and verb in self.deny.split(","):
            return "denied", verb
        if verb in AREA_VERBS and "r" in args and float(args["r"]) > sec["max_destroy_r"]:
            return "limit", f"r above max_destroy_r {sec['max_destroy_r']}"
        if verb == "spawn":
            win, n = self.__dict__.get("_spawn_window", (-1e9, 0))
            now = self.__dict__.get("now", 0.0)
            if now - win > 60:
                win, n = now, 0
            n += 1
            self._spawn_window = (win, n)
            if n > sec["max_spawns_min"]:
                return "limit", "spawns above max_spawns_min a minute"
        return None

    def _handle(self, req_id: str, verb: str, args: Dict[str, str]) -> List[str]:
        for gone in self._leaving:           # within a second on a server: here before the next command
            self.world.pop(gone, None)
        self._leaving.clear()
        if verb not in self.verbs:
            return [wire.error_line(req_id, "unknown_verb", verb)]
        refused = self._guard(verb, args)
        if refused:
            return [wire.error_line(req_id, *refused)]
        if verb not in QUIET_VERBS:
            self.__dict__.setdefault("audit", []).append((req_id, verb))
        try:
            return getattr(self, f"_v_{verb}")(req_id, args)
        except (KeyError, ValueError) as e:
            return [wire.error_line(req_id, "bad_args", str(e))]

    def _v_hello(self, req_id, args):
        return [wire.reply_line(req_id, {"proto": wire.PROTOCOL, "mod": self.mod, "map": self.map,
                                         **({"once": True} if self.once else {}), **({"fields": True} if self.version >= (0, 25) else {}),
                                         **({"stacks": True} if self.version >= (0, 26) else {}),
                                         **({"broken": True, "notify_area": True} if self.version >= (0, 27) else {}),
                                         **({"queue": True} if self.version >= (0, 28) else {}),
                                         **({"raids": True, "tame_death": True, "zones": True, "pages": True, "zone_rules": ["nobuild", "nowild"]} if self.version >= (0, 29) else {}),
                                         **({"made": True} if self.version >= (0, 30) else {}),
                                         **({"breeding": True, "pods": True, "loot": True} if self.version >= (0, 33) else {}),
                                         **({"short_rows": True} if self.version >= (0, 35) else {}), **({"eggs": True, "hide_engrams": True, "imprinter_id": True} if self.version >= (0, 37) else {}),
                                         **({"loot_shared": True, "drop_engrams": True} if self.version >= (0, 38) else {}),
                                         "verbs": self.verbs, "limits": {"line": wire.MAX_LINE, "chunk": 700},
                                         "reply": "log", "unsupported_edit": ["sex", "pin"],
                                         "enabled": self.__dict__.get("sec", SEC_DEFAULTS)["enabled"] >= 0.5,
                                         "deny": self.deny})]

    def _v_perf(self, req_id, args):       # v0.25: the fake has no times of its own, every run is 0.1 ms; batched commands count as "cmd batch"
        out = wire.reply_line(req_id, {"since": round(self.now - self.perf_from), **({"queue": len(self._jobs), "unfinished": self.unfinished} if self.version >= (0, 28) else {}),
                                        "rows": [[k, n, 0.1, 0.1, *([int(self.clock)] if self.version >= (0, 33) else [])] for k, n in self.perf.items()]})
        if args.get("reset") == "1":
            self.perf, self.perf_from = {}, self.now
        return [out]

    def _v_config(self, req_id, args):     # v0.18: enabled= deny= max_destroy_r= max_spawns_min=; v0.19: cryo_*_s=
        sec = self.__dict__.setdefault("sec", dict(SEC_DEFAULTS))
        for k in SEC_DEFAULTS:
            if k in args and (k != "zone_rules_s" or self.version >= (0, 29)):
                sec[k] = float(args[k])
        if "deny" in args:
            self.deny = self.store["Deny"] = "" if args["deny"] == "none" else args["deny"]
        return [wire.reply_line(req_id, {"enabled": sec["enabled"] >= 0.5, "deny": self.deny,
                                         **{k: v for k, v in sec.items() if k != "enabled" and (k != "zone_rules_s" or self.version >= (0, 29))}})]

    @staticmethod
    def _dino_state(d: Dict[str, Any]) -> Dict[str, Any]:
        """What the mod says of a dino: these names, always all of them."""
        team, level = int(d.get("team") or 0), d.get("level", 1)
        return {"id": d["id"], "kind": "dino", "bp": d.get("bp", ""), "class": d["class"], "pos": list(d["pos"]), "level": level, "total_level": d.get("total_level") or level + sum(sum((d.get(k) or {}).values()) for k in ("tamed_points", "mutated_points")),
                **{k: dict(d.get(k) or {}) for k in ("base_points", "tamed_points", "mutated_points")}, "health_pct": d.get("health_pct", 100.0),
                "female": bool(d.get("female")), "tamed": team >= 50000, "team": team,              # teams below 50000 are the game's own: such a dino isn't a tame
                **{k: d.get(k) or "" for k in ("name", "tname", "pname")}, "pid": int(d.get("pid") or 0), "neutered": bool(d.get("neutered")),
                "imprint": d.get("imprint", 0.0), "imprinter": d.get("imprinter") or "", "colors": list(d.get("colors") or [0] * 6), "traits": list(d.get("traits") or [])}

    @staticmethod
    def _structure_state(st: Dict[str, Any]) -> Dict[str, Any]:
        """What the mod says of a structure."""
        return {"id": st["id"], "kind": "structure", "class": st["class"], "pos": list(st["pos"]), "yaw": st.get("yaw", 0.0), "team": int(st.get("team") or 0),
                "health": st.get("health", 1000.0), "max_health": st.get("max_health", 1000.0), "tname": st.get("tname") or "", "pid": int(st.get("pid") or 0), "pname": st.get("pname") or ""}

    @staticmethod
    def _item_state(it: Dict[str, Any]) -> Dict[str, Any]:
        """What the mod says of an item; the rest is what this fake keeps about it."""
        return {"id": it.get("id", ""), **{k: it.get(k, "") for k in ("name", "crafter", "crafter_tribe")}, "durability": it.get("durability", 100.0), "class": it["class"],
                "qty": it.get("qty", 1), "bp": it.get("bp", False), "quality": it.get("quality", 0), "rating": it.get("rating", 0.0), "stats": list(it.get("stats") or [0] * 8),
                "equipped": it.get("equipped", False)}

    def _state_of(self, a: Dict[str, Any]) -> Dict[str, Any]:
        return self._dino_state(a) if a["kind"] == "dino" else self._structure_state(a)

    def _apply(self, d: Dict[str, Any], args: Dict[str, str]) -> None:
        if "team" in args:               # owner first: tamed points need a tamed dino
            d["team"] = int(args["team"])
        if "lvl" in args:            # like a wild spawn: level-ups spread at random over the leveled stats
            d["level"] = int(args["lvl"])
            rng = random.Random(f"{d['id']}:{d['level']}")
            pts: Dict[str, int] = {}
            for _ in range(d["level"] - 1):
                k = rng.choice(WILD_LEVELED)
                pts[k] = pts.get(k, 0) + 1
            d["base_points"] = pts
        if "pts" in args:            # only the stats named change
            d["base_points"] = {k: v for k, v in {**d.get("base_points", {}), **_points(args["pts"])}.items() if v}
            d["level"] = 1 + sum(d["base_points"].values())
        if "tpts" in args:
            if d.get("team") is None:
                raise ValueError("tamed points on a wild dino")
            d["tamed_points"] = {k: v for k, v in {**d.get("tamed_points", {}), **_points(args["tpts"])}.items() if v}
        if "mpts" in args:
            d["mutated_points"] = {k: v for k, v in {**d.get("mutated_points", {}), **_points(args["mpts"])}.items() if v}
        if "sex" in args:
            d["female"] = args["sex"] == "f"
        if "colors" in args:
            d["colors"] = [int(c) for c in args["colors"].split(",")]
        for k in ("pname", "tname", "name", "imprinter", "tag", *(("imprinter_id",) if self.version >= (0, 37) else ())):
            if k in args:
                d[k] = args[k]
        if "pid" in args:
            d["pid"] = int(args["pid"])
        for k, f in (("imprint", float), ("age", float), ("mutm", int), ("mutf", int)):
            if k in args:
                d[k] = f(args[k])
        if "neutered" in args:
            d["neutered"] = args["neutered"] == "1"
        if args.get("cleartraits") == "1" and self.version >= (0, 31):
            d["traits"] = []
        if "traits" in args:
            for t in args["traits"].split(","):          # one trait up to three times whatever its level, some fewer; more is refused without a word
                family = t.partition("[")[0]
                if sum(h.partition("[")[0] == family for h in d.get("traits", [])) < {"Aggressive": 2}.get(family, 3):
                    d["traits"] = [*d.get("traits", []), t]
        if "rmtraits" in args:
            for t in args["rmtraits"].split(","):        # one for each time it is named
                if t in d.get("traits", []):
                    left = list(d["traits"])
                    left.remove(t)
                    d["traits"] = left
        if args.get("wild") == "1":
            for k in ("team", "pid", "pname", "tname", "name", "tamed_points"):
                d.pop(k, None)
        if args.get("heal") == "1":
            d["health_pct"] = 100.0
        if "to" in args:
            d["pos"] = [float(v) for v in args["to"].split(":")]
            if d["id"] in self.asleep_far and d.get("team") is None and self.version < (0, 25):
                self._leaving.add(d["id"])
        tp = sum(d.get("tamed_points", {}).values()) + sum(d.get("mutated_points", {}).values())
        d["total_level"] = d.get("level", 1) + tp
        if "damage" in args:          # last, as in the mod: after heal=. Exact (max health 1000 in the fake) unless scaled=1
            amount = float(args["damage"]) * (SCALE if args.get("scaled") == "1" else 1.0)
            d["health_pct"] = max(0.0, d.get("health_pct", 100.0) - amount / 10)
            self._emit(d["id"], "damage", amount=amount)
            if "by" in args and int(args["by"]) in self.players:
                self._dealt(int(args["by"]), d, amount)
            if d["health_pct"] == 0 and "by" in args:
                self._kill_by(int(args["by"]), d)
            if d["health_pct"] == 0:
                self._tame_died(d, self._cause_row(int(args["by"]) if "by" in args else None))
                self._emit(d["id"], "death")

    def _v_spawn(self, req_id, args):
        if "Nope" in args.get("bp", ""):         # a class the game can't load (the mod's class cast fails)
            return [wire.error_line(req_id, "bad_class", args["bp"])]
        if args.get("kind") == "structure":      # like the real mod: placed at the transform, unlinked
            sid = f"s{next(self._ids)}"
            st: Dict[str, Any] = {"id": sid, "kind": "structure", "class": args["bp"].rsplit(".", 1)[-1],
                                  "pos": [float(args["x"]), float(args["y"]), float(args["z"])],
                                  "yaw": float(args.get("yaw", 0)), "team": int(args.get("team", 0)),
                                  "tname": args.get("tname", ""), "pid": int(args.get("pid", 0)),
                                  "pname": args.get("pname", ""), "health": 1000.0, "max_health": 1000.0}
            if "tag" in args:
                st["tag"] = args["tag"]
            st["links"] = []
            par = self.world.get(args.get("parent", ""))      # v0.17: placed on its parent (collapses with it)
            if self.version >= (0, 29) and "parent" in args and (par is None or par.get("kind") != "structure"):      # v0.29: nothing is placed (before: it was, on nothing)
                return [wire.error_line(req_id, "not_found", f"no parent {args['parent']}")]
            if par is not None and par.get("kind") == "structure":
                st["on"] = par["id"]
                st["links"].append(par["id"])
            self.world[sid] = st
            return [wire.reply_line(req_id, self._structure_state(st))]
        if args.get("kind") != "dino":
            return [wire.error_line(req_id, "bad_args", "spawn kind is dino or structure")]
        if "lvl" in args and "pts" in args:
            return [wire.error_line(req_id, "bad_args", "lvl and pts")]
        keep = self.version >= (0, 30) and args.get("keep") == "1"
        if keep:
            if not args.get("tag"):
                return [wire.error_line(req_id, "bad_args", "keep needs a tag")]
            row = self._made_row(args["tag"])
            if row is not None:                  # one tag, one dino, for good
                return [wire.reply_line(req_id, {**row, "existed": True})]
        aid = f"D{next(self._ids)}"
        d: Dict[str, Any] = {"id": aid, "class": args["bp"].rsplit(".", 1)[-1], "bp": args["bp"], "kind": "dino",
                             "pos": [float(args["x"]), float(args["y"]), float(args["z"])], "level": 1,
                             "health_pct": 100.0}
        self._apply(d, args)
        if d["class"] in self.untameable and int(args.get("team", 0)) >= 50000 and args.get("wild") != "1":
            if self.version >= (0, 35):          # it stayed wild: taken away, and said so
                return [wire.error_line(req_id, "not_tamed", args["bp"])]
            d["team"] = 0                        # before: a wild one behind an "ok" (AP-298)
        self.world[aid] = d
        if keep:
            self._keep(args["tag"], aid)
        return [wire.reply_line(req_id, self._dino_state(d))]

    def _targets(self, args, team_key: str = "team"):
        """Every filter that is given must hold, as in the mod's Match: id, tag, class, place and `team_key` (team on
        query/destroy/fill, of_team on the edit verbs, where team= is the new team)."""
        if "id" in args and args["id"] not in self.world:
            raise KeyError(f"no actor {args['id']}")
        found = [self.world[args["id"]]] if "id" in args else list(self.world.values())
        if "tag" in args:
            found = [d for d in found if args["tag"] in (d.get("tag"), *d.get("tags", []))]
        if "class" in args:
            found = [d for d in found if d["class"] == args["class"]]
        if "r" in args:
            x, y, r = float(args["x"]), float(args["y"]), float(args["r"])
            found = [d for d in found if math.dist(d["pos"][:2], (x, y)) <= r and self._level(d, args)]
        if team_key in args:
            found = [d for d in found if str(d.get("team")) == args[team_key]]
        return found

    def _level(self, d, args) -> bool:
        """x y z r (0.26): only what is within 100 m above or below z."""
        return self.version < (0, 26) or "z" not in args or abs(d["pos"][2] - float(args["z"])) <= 10000

    # -- was this ever made (v0.30) -------------------------------------------------------------
    def _made_row(self, tag: str) -> Optional[Dict[str, Any]]:
        return next((r for r in self.made if r["tag"] == tag), None)

    def _keep(self, tag: str, did: str) -> Dict[str, Any]:
        row = {"tag": tag, "id": did, "ts": int(self.clock), "removed": None}
        self.made.append(row)
        while len(self.made) > MADE_CAP:
            self.made_since = max(self.made_since, self.made.pop(0)["ts"])
        return row

    def _took(self, did: str) -> None:
        """The bridge itself took this dino away."""
        for row in self.made:
            if row["id"] == did and row["removed"] is None:
                row["removed"] = int(self.clock)

    def _v_made(self, req_id, args):
        if not args.get("tag"):
            return [wire.error_line(req_id, "bad_args", "need tag")]
        return [wire.reply_line(req_id, {"row": self._made_row(args["tag"]), "since": self.made_since, "now": int(self.clock),
                                         "pending": any(j[1] for j in self._jobs.values())})]

    def _v_dino(self, req_id, args):
        if self.version >= (0, 30) and "keep" in args:           # only registers, whatever else is asked
            d = self.world.get(args.get("id", ""))
            if not args["keep"]:
                return [wire.error_line(req_id, "bad_args", "keep needs a tag")]
            row = self._made_row(args["keep"])
            if row is not None and row["id"] != args.get("id"):
                return [wire.error_line(req_id, "exists", row["id"])]
            if row is None and (d is None or d["kind"] != "dino"):
                return [wire.error_line(req_id, "not_found", f"no dino {args.get('id', '')}")]
            return [wire.reply_line(req_id, {"row": row or self._keep(args["keep"], args["id"])})]
        if "sex" in args:            # like the real mod: bIsFemale can't be written after spawn
            return [wire.error_line(req_id, "unsupported", "sex can only be set at spawn")]
        try:
            targets = [d for d in self._targets(args, "of_team") if d["kind"] == "dino"]
        except KeyError as e:
            return [wire.error_line(req_id, "not_found", str(e))]
        if not targets:
            return [wire.error_line(req_id, "not_found", "no dino")]
        for d in targets:
            if args.get("kill") == "1" or args.get("destroy") == "1":
                if args.get("kill") == "1":
                    self._tame_died(d, self._cause_row())
                    self._emit(d["id"], "death")
                self._emit(d["id"], "destroyed")
                self.world.pop(d["id"], None)
                if args.get("kill") != "1":
                    self._took(d["id"])
                continue
            self._apply(d, args)
        state = [self._dino_state(d) for d in targets if d["id"] in self.world]
        return [wire.reply_line(req_id, state[0] if "id" in args and state else {"dinos": state})]

    def _v_query(self, req_id, args):
        """Every filter is optional and all that are given must hold, like the mod's Match: a class
        (or team) on its own searches the whole map, an unknown id finds nothing."""
        if self.version >= (0, 37) and args.get("kind") == "egg":      # `eggs_laid`: what lies there, put in by a test
            near = lambda e: "r" not in args or math.dist(e["pos"][:2], (float(args.get("x", 0)), float(args.get("y", 0)))) <= float(args["r"])
            rows = [{**EGG, **e} for e in self.__dict__.setdefault("eggs_laid", [])]
            rows = [e for e in rows if args.get("class", e["class"]) == e["class"] and args.get("team", str(e["team"])) == str(e["team"]) and near(e)
                    and (args.get("wild") != "1" or not e["by"] and int(e["team"]) < 50000)]
            return [wire.reply_line(req_id, {"actors": rows[:int(args.get("limit", 100))], "n": len(rows)})]
        paged = self.version >= (0, 29)
        if paged and "cursor" in args:
            if self._no_pages():
                return [wire.error_line(req_id, "unsupported", "pages in this batch")]
            return self._page(req_id, *args["cursor"].split("."), int(args.get("page", 40)), args)
        area = (float(args.get("x", 0)), float(args.get("y", 0)), float(args["r"])) if "r" in args else None
        rows = [self._state_of(d) for d in self.world.values()
                if d["kind"] == args.get("kind", "dino")
                and ("id" not in args or d["id"] == args["id"])
                and ("tag" not in args or args["tag"] in (d.get("tag"), *d.get("tags", [])))
                and ("team" not in args or str(d.get("team")) == args["team"])
                and ("class" not in args or d["class"] == args["class"])
                and (area is None or math.dist(d["pos"][:2], area[:2]) <= area[2] and self._level(d, args))]
        if paged and "page" in args:
            if self._no_pages():
                return [wire.error_line(req_id, "unsupported", "pages in this batch")]
            key = f"q{next(self._ids)}"
            self.searches[key] = {"ids": [r["id"] for r in rows], "at": self.now}
            while len(self.searches) > 4:
                self.searches.pop(next(iter(self.searches)))
            return self._page(req_id, key, "0", int(args["page"]), args)
        return [wire.reply_line(req_id, {"actors": [self._short(r, args) for r in rows[:int(args.get("limit", 1000))]]})]

    def _short(self, row: Dict[str, Any], args) -> Dict[str, Any]:
        """v0.35 ids=1: only what is needed to pick from a list."""
        return {k: row[k] for k in ("id", "kind", "class", "pos", "tamed", "team") if k in row} if args.get("ids") == "1" and self.version >= (0, 35) else row

    def _no_pages(self) -> bool:
        """A search in pages waits its turn: not in a batch within a batch, nor in any batch while nothing may wait (queue_ms=0)."""
        return self._deep > 1 or self._deep == 1 and self.__dict__.get("sec", SEC_DEFAULTS)["queue_ms"] <= 0

    def _page(self, req_id: str, key: str, at: str, size: int, args) -> List[str]:
        found = self.searches.get(key)
        if found is None or self.now - found["at"] > 60:
            return [wire.error_line(req_id, "expired", "search again")]
        a, size = int(at), min(100, max(1, size))
        return [wire.reply_line(req_id, {"actors": [self._short(self._state_of(self.world[i]), args) for i in found["ids"][a:a + size] if i in self.world],
                                         "n": len(found["ids"]), "next": f"{key}.{a + size}" if a + size < len(found["ids"]) else None})]

    # -- zones and orders (v0.29) ---------------------------------------------------------------
    @staticmethod
    def _within(z: Dict[str, Any], pos) -> bool:
        if z["z"] is not None and abs(pos[2] - z["z"]) > z["h"]:
            return False
        if z["r"] is not None:
            return math.dist(pos[:2], z["at"]) <= z["r"]
        odd, c = False, z["poly"]
        for (x1, y1), (x2, y2) in zip(c, c[1:] + c[:1]):
            if (y1 > pos[1]) != (y2 > pos[1]) and pos[0] < x1 + (pos[1] - y1) * (x2 - x1) / (y2 - y1):
                odd = not odd
        return odd

    def _in_zone(self, z: Dict[str, Any]) -> List[int]:
        return [pid for pid, p in self.players.items() if not p["dead"] and self._within(z, p["pos"])]

    def _v_zone(self, req_id, args):
        if args.get("list") == "1":
            return [wire.reply_line(req_id, {"zones": [{k: z[k] for k in ("name", "sub", "inside", "rules", "built", "wild")} for z in self.zones.values()]})]
        if "off" in args:
            gone = list(self.zones) if args["off"] == "*" else [n for n in self.zones if n == args["off"]]
            for n in gone:
                self.zones.pop(n)
            return [wire.reply_line(req_id, {"off": len(gone)})]
        name, rules = args["name"], [r for r in args.get("rules", "").split(",") if r]
        poly = [tuple(float(v) for v in c.split(":")) for c in args["poly"].split(";")] if "poly" in args else None
        if (poly is None) == ("r" not in args) or poly is not None and not 3 <= len(poly) <= 32 or ("z" in args) != ("h" in args) or set(rules) - {"nobuild", "nowild"}:
            return [wire.error_line(req_id, "bad_args", "need x y r or poly (3 to 32), z with h, rules nobuild,nowild")]
        if name not in self.zones and len(self.zones) >= 20:
            return [wire.error_line(req_id, "limit", "20 zones")]
        z = {"name": name, "sub": req_id, "poly": poly, "r": None if poly else float(args["r"]), "at": None if poly else (float(args["x"]), float(args["y"])),
             "z": float(args["z"]) if "z" in args else None, "h": float(args.get("h", 0)), "every": min(60.0, max(0.2, float(args.get("every", 0.5)))),
             "rules": rules, "free": args.get("free", "").split(","), "built": 0, "wild": 0, "next": self.now, "since": self.now, "looked": False}
        z["inside"] = self._in_zone(z)
        self.zones[name] = z
        return [wire.reply_line(req_id, {"sub": req_id, "name": name, "inside": list(z["inside"])})]

    def _look_zones(self) -> None:
        if self.__dict__.get("sec", SEC_DEFAULTS)["enabled"] < 0.5:          # switched off: nobody looks, and what is built meanwhile stays
            for z in self.zones.values():
                z["since"] = self.now
            return
        self._look_rules()
        for z in self.zones.values():
            if z["next"] > self.now:
                continue
            z["next"] = self.now + z["every"]
            now, was = self._in_zone(z), z["inside"]
            for pid in [p for p in was if p not in now] + [p for p in now if p not in was]:
                p = self.players.get(pid)
                why = {} if pid in now else {"why": "logout" if p is None else "died" if p["dead"] else "moved"}
                self._out.append(wire.event_line(z["sub"], "enter" if pid in now else "leave",
                                                 {"ts": int(self.clock), "zone": z["name"], "player": pid, "pos": p["pos"] if p else z.get("last", {}).get(pid), **why}))
            z["inside"], z["last"] = now, {pid: list(self.players[pid]["pos"]) for pid in now}

    def _look_rules(self) -> None:
        """Pieces and dinos: one round for all zones with rules, `config zone_rules_s=`. The mod spreads it over that time, here it is done at once."""
        ruled = [z for z in self.zones.values() if z["rules"]]
        every = min(60.0, max(0.5, self.__dict__.get("sec", SEC_DEFAULTS)["zone_rules_s"]))
        if not ruled or self.now - self._ruled_at < every and all(z["looked"] for z in ruled):         # a new zone has its first look in the round that goes on
            return
        self._ruled_at = self.now
        for z in ruled:
            z["looked"] = True
            for a in list(self.world.values()):
                if not self._within(z, a["pos"]) or z["z"] is None and not -200_000 <= a["pos"][2] <= 600_000:
                    continue
                if "nobuild" in z["rules"] and a.get("built_by") is not None and a["built_at"] >= z["since"] and (a["team"] or 0) >= 50000 \
                        and str(a["team"]) not in z["free"] and "Cache" not in a["class"]:
                    self.world.pop(a["id"])
                    z["built"] += 1
                    self._out.append(wire.event_line(z["sub"], "built", {"ts": int(self.clock), "zone": z["name"], **{k: a[k] for k in ("id", "class", "team", "pos")},
                                                                         "player": a["built_by"]}))
                elif "nowild" in z["rules"] and a["kind"] == "dino" and (a.get("team") or 0) < 50000 and not a.get("asleep"):
                    self.world.pop(a["id"])
                    z["wild"] += 1
            z["since"] = self.now            # what was built somewhere else and moves in later (on a raft) stays

    def player_builds(self, pid: int, bp: str, pos) -> str:
        """Test helper: a player places a structure (not through the bridge)."""
        sid = f"s{next(self._ids)}"
        self.world[sid] = {"id": sid, "kind": "structure", "class": bp.rsplit(".", 1)[-1], "pos": list(pos), "yaw": 0.0, "team": self.players[pid]["team"], "tname": "", "pid": pid,
                           "pname": "", "health": 1000.0, "max_health": 1000.0, "links": [], "built_by": pid, "built_at": self.now}
        return sid

    def _v_order(self, req_id, args):
        stance = args.get("stance")
        if stance not in (None, "passive", "neutral", "aggressive", "flee") or "follow" in args and args.get("stay") == "1":
            return [wire.error_line(req_id, "bad_args", "follow or stay; stance passive, neutral, aggressive, flee")]
        try:
            found = [d for d in self._targets(args, "of_team") if d["kind"] == "dino" and (d.get("team") or 0) >= 50000]
        except KeyError:
            found = []
        for who in (args.get("follow"), args["attack"][1:] if args.get("attack", "").startswith("p") else None):
            if who is not None and (int(who) not in self.players or self.players[int(who)]["dead"]):
                return [wire.error_line(req_id, "not_found", f"no living player {who}")]
        if not found:
            return [wire.error_line(req_id, "not_found", "no tamed dino")]
        if not args.get("attack", "p").startswith("p"):                      # a tame anywhere, a wild one only within 150 m of the first
            prey = self.world.get(args["attack"])
            if prey is None or prey["kind"] != "dino" or (prey.get("team") or 0) < 50000 and math.dist(prey["pos"], found[0]["pos"]) > 15_000:
                return [wire.error_line(req_id, "not_found", f"nobody to attack: {args['attack']}")]
        rows = []
        for d in found:
            o = d.setdefault("order", {"follow": None, "stance": None, "attack": None})
            if "follow" in args or args.get("stay") == "1":
                o["follow"] = int(args["follow"]) if "follow" in args else None
                d["follows_since"] = self.now
            if "attack" in args:                                              # the game's "attack my target", unless a stance comes with it
                o.update(attack=args["attack"], stance=None)
            o["stance"] = args.get("stance", o["stance"])
            rows.append({"id": d["id"], **o})
        return [wire.reply_line(req_id, {"dinos": rows})]

    def _v_destroy(self, req_id, args):
        if not {"id", "tag", "r"} & set(args):
            return [wire.error_line(req_id, "bad_args", "need id, tag or x y r")]
        try:
            targets = self._targets(args)
        except KeyError:                 # gone already: like the real mod an empty list, no error
            targets = []
        ids = [d["id"] for d in targets if d["kind"] == args.get("kind", "dino") and args.get("class", d["class"]) == d["class"]]   # dinos unless kind=
        if args.get("dryrun") != "1":
            for i in ids:
                self._emit(i, "destroyed")
                self.world.pop(i, None)
                self._took(i)
        if args.get("quiet") == "1":
            return [wire.reply_line(req_id, {"n": len(ids)})]
        return [wire.reply_line(req_id, {"ids": ids})]

    # -- events (v0.22) -------------------------------------------------------------------

    def _v_wall(self, req_id, args):
        if "bp" not in args or "at" not in args:
            return [wire.error_line(req_id, "bad_args", "need bp and at=x:y:z:yaw;...")]
        if "Nope" in args["bp"]:
            return [wire.error_line(req_id, "bad_class", args["bp"])]
        n = 0
        for spot in args["at"].split(";"):
            x, y, z, yaw = (float(v) for v in spot.split(":"))
            for row in range(int(args.get("rows", 1))):
                sid = f"s{next(self._ids)}"
                hp = float(args.get("health", 1000))
                self.world[sid] = {"id": sid, "kind": "structure", "class": args["bp"].rsplit(".", 1)[-1],
                                   "pos": [x, y, z + row * float(args.get("step", 0))], "yaw": yaw,
                                   "team": int(args.get("team", 0)), "tname": args.get("tname", ""), "pid": 0, "pname": "",
                                   "health": hp, "max_health": hp, "links": [], "tag": args.get("tag")}
                n += 1
        return [wire.reply_line(req_id, {"placed": n})]

    @staticmethod
    def _is_dead(d: Dict[str, Any]) -> bool:
        return d.get("health_pct", 100.0) <= 0

    def _bag_of(self, d: Dict[str, Any]) -> None:
        """What a dino carried, in a bag of its tribe for half an hour."""
        if not d.get("items"):
            return
        sid = f"s{next(self._ids)}"
        self.world[sid] = {"id": sid, "kind": "structure", "class": "DeathItemCache_C", "pos": list(d["pos"]), "yaw": 0.0, "team": d.get("team") or 0, "tname": d.get("tname", ""),
                           "pid": 0, "pname": "", "health": 1000.0, "max_health": 1000.0, "links": [], "items": [dict(i, equipped=False) for i in d.pop("items")],
                           "gone_at": self.now + 1800}

    def _v_near(self, req_id, args):
        if "r" not in args:
            return [wire.error_line(req_id, "bad_args", "need x y z r")]
        x, y, z = (float(args.get(k, 0)) for k in "xyz")
        r, h, kill = float(args["r"]), float(args.get("h", 1500)), float(args.get("kill", -1))
        flat = lambda pos: math.dist(pos[:2], (x, y))
        inside = lambda pos: flat(pos) <= r and abs(pos[2] - z) <= h
        players = [{"key": f"p{pid}", "name": p["name"], "team": p["team"], "pos": list(p["pos"]),
                    "god": "god" in p["flags"], "fly": "fly" in p["flags"]}
                   for pid, p in self.players.items() if not p["dead"] and inside(p["pos"])]
        dinos = []
        bodies, gone = float(args.get("bodies", -1)) if self.version >= (0, 30) else -1.0, 0
        for d in [d for d in self.world.values() if d["kind"] == "dino" and inside(d["pos"])]:
            if self._is_dead(d):                      # a body is never listed. 0.30: away with it, and what it carried stays in a bag
                if flat(d["pos"]) <= bodies:
                    self._bag_of(d)
                    self._emit(d["id"], "destroyed")
                    self.world.pop(d["id"])
                    gone += 1
                continue
            dies, tamed = flat(d["pos"]) <= kill, d.get("team", 0) >= 50000
            if dies or tamed:
                dinos.append({"id": d["id"], "class": d["class"], "name": d.get("name") or "", "tname": d.get("tname") or "",
                              "team": d.get("team", 0), "tamed": tamed, "pos": d["pos"], "killed": dies})
            if dies:
                ridden_by_god = any((p["riding"] or {}).get("id") == d["id"] and "god" in p["flags"] for p in self.players.values())
                if tamed and flat(d["pos"]) <= bodies and not ridden_by_god:
                    self._bag_of(d)                   # with the order to die: else it would go with the body
                self._emit(d["id"], "death")
                self.world.pop(d["id"], None)
        return [wire.reply_line(req_id, {"players": players, "dinos": dinos, **({"bodies": gone} if self.version >= (0, 30) else {})})]

    # -- items ----------------------------------------------------------------------------

    @staticmethod
    def _make_items(spec: str):
        """``path,qty,quality,bp,equip,idx:val/...;...`` -> (items, failed paths)"""
        made, failed = [], []
        for entry in filter(None, spec.split(";")):
            f = entry.split(",")
            f += [""] * (6 - len(f))
            path = f[0]
            if not (path.startswith("/Game/") and path.endswith("_C")) or "Nope" in path:
                failed.append(path)
                continue
            stats = [0] * 8
            for kv in filter(None, f[5].split("/")):
                k, _, v = kv.partition(":")
                stats[int(k)] = int(v)
            qidx = int(f[6]) if len(f) > 7 and f[6] != "" else None
            made.append({"id": _new_item_id(), "name": "", "crafter": "", "crafter_tribe": "", "durability": 100.0,
                         "path": path, "class": path.rsplit(".", 1)[-1], "qty": int(f[1] or 1), "bp": f[3] == "1",
                         "quality": qidx or 0, "rating": float(f[7]) if qidx is not None else 0.0, "stats": stats, "equipped": f[4] == "1"})
        return made, failed

    @staticmethod
    def _equips(item_class: str, dino_class: Optional[str]) -> bool:
        """Like the game: a saddle equips only on its species (PrimalItemArmor_RexSaddle_C on Rex_...)."""
        m = re.match(r"PrimalItemArmor_(\w+?)Saddle", item_class)
        return not (m and dino_class and not dino_class.startswith(m.group(1)))

    def _fill_one(self, label: str, inv: Optional[List[Dict[str, Any]]], args, verb: str,
                  dino_class: Optional[str] = None):
        if inv is None:
            return {"id": label, "error": "no_inventory"}
        if args.get("clear") == "1":
            inv.clear()
        made, failed = self._make_items(args.get("items", ""))
        if self.version >= (0, 35):                     # none asked for is a failure, not an item of 0
            failed += [it["path"] for it in made if it["qty"] < 1]
            made = [it for it in made if it["qty"] > 0]
        cap = self.slot_limit.get(label)                # a full inventory: the game refuses the item
        short: List[str] = []
        done = 0
        if self.version >= (0, 26):
            rest = []
            for it in made:
                if equipment_kind(it["class"]) is not None or it["bp"] or any(it["stats"]):
                    rest.append(it)
                    continue
                left, size = it["qty"], self.stack_size or 10 ** 9
                for i in inv:                           # first onto the part stacks, then into free slots
                    if i["class"] == it["class"] and not i["bp"] and i["qty"] < size and left:
                        n = min(left, size - i["qty"])
                        i["qty"] += n
                        left -= n
                while left and (cap is None or len(inv) < cap):
                    inv.append({**{k: v for k, v in it.items() if k != "path"}, "id": _new_item_id(), "qty": min(left, size)})
                    left -= min(left, size)
                if left == it["qty"]:
                    failed.append(it["path"])
                    continue
                done += 1
                if left:
                    short.append(f"{it['path']}:{left}")
            made = rest
        if cap is not None:
            room = max(0, cap - len(inv))
            failed += [it["path"] for it in made[room:]]
            made = made[:room]
        missed = [it["class"] for it in made if it["equipped"] and not self._equips(it["class"], dino_class)]
        for it in made:
            if it["class"] in missed:
                it["equipped"] = False
        for it in made:
            on = next((i for i in inv if i["class"] == it["class"] and not (i["bp"] or it["bp"])), None) if equipment_kind(it["class"]) is None else None
            if on is None:
                inv.append(it)
            else:                                       # it went onto the stack that was there, and then got the amount asked for
                on["qty"] = it["qty"]
            it.pop("path", None)
        out = {"id": label, "added": len(made) + done, "failed": ",".join(failed), "unequipped": ",".join(missed),
               **({"short": ",".join(short)} if short else {})}
        if verb == "inv" or args.get("list") == "1":
            goods = args.get("goods") == "1" and self.version >= (0, 32)
            out["items"] = [self._item_state(i) for i in sorted(inv, key=lambda i: i["equipped"])
                            if not (goods and (i["equipped"] or i.get("initial") or i.get("engram") or "StartingNote" in i["class"]))]
        return out

    def _inventory_of(self, a: Dict[str, Any]) -> Optional[List[Dict[str, Any]]]:
        if a["kind"] == "dino":
            if a.get("team") is None:              # wild dinos have no inventory component
                return None
        elif any(w in a["class"] for w in NO_INVENTORY):
            return None
        return a.setdefault("items", [])

    def _v_fill(self, req_id, args, verb="fill"):
        if not any(k in args for k in ("id", "tag", "player")):
            return [wire.error_line(req_id, "bad_args", "need id, tag or player")]
        if "player" in args:
            p = self.players.get(int(args["player"]))
            if p is None:
                return [wire.error_line(req_id, "not_found", f"no player {args['player']}")]
            return [wire.reply_line(req_id, {"targets": [self._fill_one(f"p{args['player']}", None if p["dead"] else p["items"], args, verb)]})]
        kind = "structure" if args.get("kind") == "structure" else "dino"
        try:
            targets = [a for a in self._targets(args) if a["kind"] == kind]
        except KeyError:
            targets = []
        if not targets:
            return [wire.error_line(req_id, "not_found", "no target")]
        return [wire.reply_line(req_id, {"targets": [self._fill_one(a["id"], self._inventory_of(a), args, verb,
                                                                    a["class"] if kind == "dino" else None)
                                                     for a in targets]})]

    def _v_give(self, req_id, args):
        return self._v_fill(req_id, args, "give")

    def _v_inv(self, req_id, args):
        return self._v_fill(req_id, args, "inv")

    def _v_take(self, req_id, args):           # v0.29: take player=|id=|kind=structure id= item=|iid= n= [part=1]
        n = int(args["n"])
        if n < 1 or ("item" in args) == ("iid" in args) or ("player" in args) == ("id" in args):
            return [wire.error_line(req_id, "bad_args", "need player or id, item or iid, n above 0")]
        if "player" in args:
            p = self.players.get(int(args["player"]))
            if p is None or p["dead"]:
                return [wire.error_line(req_id, "not_found", f"no living player {args['player']}")]
            inv = p["items"]
        else:
            a = self.world.get(args["id"])
            if a is None or a["kind"] != args.get("kind", "dino"):
                return [wire.error_line(req_id, "not_found", f"no actor {args['id']}")]
            inv = self._inventory_of(a)
            if inv is None:
                return [wire.error_line(req_id, "no_inventory", args["id"])]
        if "iid" in args:
            mine = [i for i in inv if i["id"] == args["iid"] and not i["equipped"]]
        else:
            cls = args["item"].rsplit(".", 1)[-1]
            mine = [i for i in inv if i["class"] == cls and not (i["bp"] or i["equipped"] or i["rating"] or any(i["stats"]))]
        there = sum(i["qty"] for i in mine)
        if there < n and args.get("part") != "1":
            return [wire.error_line(req_id, "short", str(there))]
        todo = taken = min(n, there)
        for i in mine:
            k = min(todo, i["qty"])
            i["qty"] -= k
            todo -= k
        inv[:] = [i for i in inv if i["qty"] > 0]
        return [wire.reply_line(req_id, {"taken": taken, "left": there - taken})]

    # -- can a base defend itself (v0.29) -----------------------------------------------------
    NO_POWER = ("Ballista", "Catapult", "Minigun", "Rocket", "Cannon", "Flamethrower", "Plant")      # turrets that shoot without a generator

    def _powered(self, st: Dict[str, Any]) -> bool:
        """Linked, over any number of pieces, to a generator that runs."""
        seen, todo = {st["id"]}, [st["id"]]
        while todo:
            at = todo.pop()
            a = self.world.get(at)
            if a is None:
                continue
            if "Generator" in a["class"] and a.get("active") and self._fuelled(a):
                return True
            near = set(a.get("links", [])) | {o["id"] for o in self.world.values() if at in o.get("links", [])}
            todo += near - seen
            seen |= near
        return False

    @staticmethod
    def _fuelled(st: Dict[str, Any]) -> bool:
        return any(w in i["class"] for i in st.get("items", []) for w in ("Gasoline", "Element", "Wood"))

    def _v_state(self, req_id, args):
        if not any(k in args for k in ("id", "tag", "r")):
            return [wire.error_line(req_id, "bad_args", "need id, tag or x y r")]
        try:
            found = self._targets(args)
        except KeyError as e:
            return [wire.error_line(req_id, "not_found", str(e))]
        rows = []
        for st in found:
            cls = st["class"]
            turret, burns, uses = "Turret" in cls, any(w in cls for w in ("Generator", "Torch", "Forge")), any(w in cls for w in ("Refrigerator", "AirConditioner", "Lamp"))
            if st["kind"] != "structure" or not (turret or burns or uses) or args.get("class", cls) != cls:
                continue
            row: Dict[str, Any] = {k: st.get(k, 0) for k in ("id", "class", "pos", "team")}
            if burns or uses:
                row["on"] = bool(st.get("active"))
            if burns:
                row["fuel"] = self._fuelled(st)
            power = uses or turret and not any(w in cls for w in self.NO_POWER)
            if power:                                   # as the mod: left out for what needs none
                row["powered"] = self._powered(st)
            if turret:
                row["ammo"] = sum(i["qty"] for i in st.get("items", []) if any(w in i["class"] for w in ("Bullet", "Ammo", "ElementShard")))
                row.update(range=st.get("range", 2), targets=st.get("targets", 1), ready=row["ammo"] > 0 and (not power or row["powered"]))
            rows.append(row)
        a, k = int(args.get("from", 0)), int(args.get("limit", 40))
        return [wire.reply_line(req_id, {"n": len(rows), "next": a + k if a + k < len(rows) else None, "rows": rows[a:a + k]})]

    # -- structures -------------------------------------------------------------------------

    def _v_link(self, req_id, args):           # v0.17: link a= b= [both=1]
        a, b = self.world.get(args.get("a", "")), self.world.get(args.get("b", ""))
        if not a or not b or a.get("kind") != "structure" or b.get("kind") != "structure":
            return [wire.error_line(req_id, "not_found", "a and b must be structure ids")]
        a.setdefault("links", []).append(b["id"])
        if args.get("both") == "1":
            b.setdefault("links", []).append(a["id"])
        return [wire.reply_line(req_id, {"a": a["id"], "b": b["id"]})]

    def collapse(self, sid: str) -> List[str]:
        """Test helper: destroy a structure and everything placed on it (as the game does)."""
        gone, todo = [], [sid]
        while todo:
            cur = todo.pop()
            if cur in self.world:
                gone.append(cur)
                del self.world[cur]
                todo += [k for k, v in self.world.items() if v.get("on") == cur]
        return gone

    def break_structure(self, sid: str, by: Optional[int] = None, tame_team: Optional[int] = None, *, dino: str = "", mount: str = "",
                        weapon: str = "PrimalItem_WeaponStoneHatchet_C", causer: str = "", dtype: str = "DmgType_Melee_Human_C",
                        c4_of: Optional[int] = None) -> None:
        """Test helper: the last hit on a structure, by player `by` (with `dino`: by the bite of the dino of that class they ride; `mount`: with
        `weapon` from its back), by a dino of tribe `tame_team` (wild if below 50000), by a C4 charge that player `c4_of` placed, or by nobody."""
        self.hit_structure(sid, self.world[sid]["health"], by, tame_team, dino=dino, mount=mount, weapon=weapon, causer=causer, dtype=dtype, c4_of=c4_of)

    def hit_structure(self, sid: str, amount: float, by: Optional[int] = None, tame_team: Optional[int] = None, **how: Any) -> None:
        """Test helper: a hit that takes `amount` health off a structure, by whom and with what as in `break_structure`; the last one breaks it."""
        st = self.world[sid]
        cause = self._cause_row(by, tame_team, **how)
        row = {"ts": int(self.clock), "class": st["class"], "pos": st["pos"], "team": st.get("team", 0), **cause}
        lost = min(float(amount), st["health"])
        st["health"] -= lost
        sub = self.watch_sub.get(sid, "")
        if "damaged" in self.watch_on.get(sub, []):
            h = self.hits.setdefault((sid, f"{cause['cause']}|{cause['player']}|{cause['tribe']}"),
                                     {"first": int(self.clock), "hits": 0, "amount": 0.0, "until": self.now + self.watch_every.get(sub, 5.0)})
            h.update(row, hits=h["hits"] + 1, amount=h["amount"] + lost, health=st["health"], max_health=st["max_health"])
        if st["health"] > 0:
            return
        self._tell_hits(sid)
        if self.version >= (0, 27):
            self._emit(sid, "broken", **row)
            if "broken" in self.watch_on.get(sub, []):
                self.perf["event broken"] = self.perf.get("event broken", 0) + 1
        self._emit(sid, "destroyed")
        self.collapse(sid)

    def _tell_hits(self, sid: Optional[str] = None) -> None:
        """Send the gathered hits of one structure, or all whose time has come."""
        for key in [k for k, h in self.hits.items() if (k[0] == sid if sid is not None else h["until"] <= self.now)]:
            h = self.hits.pop(key)
            self._emit(key[0], "damaged", **{k: v for k, v in h.items() if k != "until"})

    def _look_wide(self, w: Dict[str, Any]) -> List[str]:
        """0.29: bind what a standing watch hasn't got yet; what somebody watches by place stays theirs."""
        for a in self.world.values():
            if a["kind"] == "structure" and w["team"] in ("all", str(a.get("team"))):
                self.watch_sub.setdefault(a["id"], w["sub"])
        n = sum(s == w["sub"] for s in self.watch_sub.values())
        told, w["n"], w["next"] = w["n"], n, self.now + w["renew"]
        return [] if n == told else [wire.event_line(w["sub"], "watching", {"n": n})]

    def _tame_died(self, d: Dict[str, Any], cause: Dict[str, Any]) -> None:
        if self.version < (0, 29) or (d.get("team") or 0) < 50000 or d.get("died"):
            return
        d["died"] = True
        self._track_emit("tame_death", {"id": d["id"], "class": d["class"], "name": d.get("name", ""), "level": d.get("total_level", d.get("level", 1)),
                                        "pos": d["pos"], "team": d["team"], "tname": d.get("tname", ""), **cause})

    def kill_dino(self, did: str, by: Optional[int] = None, tame_team: Optional[int] = None, **how: Any) -> None:
        """Test helper: a dino dies and its body is gone, killed as in `break_structure` or by nobody."""
        d = self.world[did]
        d["health_pct"] = 0.0
        if by is not None:
            self._kill_by(by, d)
        self._tame_died(d, self._cause_row(by, tame_team, **how))
        self._emit(did, "death")
        self._emit(did, "destroyed")
        self.world.pop(did, None)

    def _cause_row(self, by: Optional[int] = None, tame_team: Optional[int] = None, *, dino: str = "", mount: str = "",
                   weapon: str = "PrimalItem_WeaponStoneHatchet_C", causer: str = "", dtype: str = "DmgType_Melee_Human_C",
                   c4_of: Optional[int] = None) -> Dict[str, Any]:
        """Who or what did it, with the keys of `broken`."""
        src = self._source(by, tame_team, -1)
        dino = dino or (src["json"].get("class", "") if tame_team is not None else "")
        row = {"cause": src["kind"], "player": by, "tribe": src["team"], "dino": bool(dino), "mount": dino or mount if by is not None else "", "weapon": weapon if by is not None and not dino else "",
               "causer": dino or causer or ("PlayerPawnTest_Male_C" if by is not None else ""), "dtype": dtype if by is not None or dino else ""}
        if c4_of is not None:
            row.update(cause="structure", player=c4_of, tribe=self._source(c4_of, None, -1)["team"], causer="C4Charge_C", dtype="DmgType_Explosion_Demolition_C")
        return row

    def _v_structure(self, req_id, args):
        if not any(k in args for k in ("id", "tag", "r")):
            return [wire.error_line(req_id, "bad_args", "need id, tag or x y r")]
        if "pin" in args:
            return [wire.error_line(req_id, "unsupported", "pin codes can only be set in the save")]
        if self.version >= (0, 29) and (args.get("range", "0") not in ("0", "1", "2") or args.get("targets", "0") not in ("0", "1", "2", "3", "4", "5")):     # the game itself takes any number
            return [wire.error_line(req_id, "bad_args", "range is 0 to 2, targets 0 to 5")]
        try:
            targets = [a for a in self._targets(args, "of_team") if a["kind"] == "structure"]
        except KeyError:
            targets = []
        if not targets:
            return [wire.error_line(req_id, "not_found", "no structure")]
        for st in targets:
            if "team" in args:
                st["team"] = int(args["team"])
            if "pid" in args:
                st["pid"] = int(args["pid"])
            for k in ("pname", "tname"):
                if k in args:
                    st[k] = args[k]
            if "max_health" in args:
                st["max_health"] = float(args["max_health"])
            if "health_pct" in args or args.get("heal") == "1":
                st["health"] = st["max_health"] * float(args.get("health_pct", 100)) / 100
            if "damage" in args:
                amount = float(args["damage"]) * (SCALE if args.get("scaled") == "1" else 1.0)
                self._emit(st["id"], "damage", amount=amount)
                self.hit_structure(st["id"], amount)     # damage by nobody; at 0 the game takes it away
            if self.version >= (0, 29) and "Turret" in st["class"]:
                for k in ("range", "targets"):
                    if k in args:
                        st[k] = int(args[k])
            if "on" in args:
                st["active"] = args["on"] == "1"
            if "locked" in args:
                st["locked"] = args["locked"] == "1"
            if "addtag" in args:
                st.setdefault("tags", []).append(args["addtag"])
            if "text" in args:
                st["text"] = args["text"]
        shown = [{**self._structure_state(st), **({"range": st.get("range", 2), "targets": st.get("targets", 1)} if self.version >= (0, 29) and "Turret" in st["class"] else {})}
                 for st in targets]
        return [wire.reply_line(req_id, {"structures": shown})]

    # -- players ------------------------------------------------------------------------------

    def _player(self, req_id, args, key="player"):
        if key not in args:
            return None, [wire.error_line(req_id, "bad_args", f"need {key}")]
        p = self.players.get(int(args[key]))
        if p is None:
            return None, [wire.error_line(req_id, "not_found", f"no player {args[key]}")]
        return p, None

    # -- player tracking and stats (v0.10, v0.11) ------------------------------------------------

    def _records(self) -> bool:
        """False after ``track set=1 records=0`` (0.34): nothing about players is kept."""
        return self.version < (0, 34) or self.cfg.get("records", 1.0) >= 0.5

    def _s(self, who: str, name: str, by: float = 1.0) -> None:
        self._sset(who, name, self._sget(who, name) + by)

    def _sset(self, who: str, name: str, v: float) -> None:
        if self._records():
            self.stats[f"{who}|{name}"] = v

    def _sget(self, who: str, name: str) -> float:
        return self.stats.get(f"{who}|{name}", 0.0)

    def _counters(self, who: str, names) -> Dict[str, int]:
        """As the mod writes them: from 0.29 on without the zeros."""
        all_ = {n: round(self._sget(who, n)) for n in names}
        return {n: v for n, v in all_.items() if v} if self.version >= (0, 29) else all_

    def _smax(self, who: str, name: str, v: float) -> None:
        self._sset(who, name, max(self._sget(who, name), v))

    def _lv(self, pid: int) -> Dict[str, Any]:
        return self.live.setdefault(f"p{pid}", {"active_at": self.now, "session_start": self.now, "life_start": self.now,
                                                "xp0": 0.0, "afk": False, "combat": False, "pvp_last": 0.0,
                                                "pvp_taken_at": 0.0, "vs": [], "dealt": 0.0, "taken": 0.0,
                                                "combat_start": 0.0, "near_allies": 0, "near_enemies": 0,
                                                "enemy_structures": 0, "es_capped": False, "last_pos": None, "hist_at": -1e9})

    def _login(self, pid: int) -> None:
        p = self.players[pid]
        self.live.pop(f"p{pid}", None)
        lv = self._lv(pid)
        lv["xp0"] = p["xp"]
        lv["spawned"] = True                 # like the mod: the first history row of a body starts a path
        self._s(f"p{pid}", "sessions")
        self._meta(pid)
        n = self._ev("login", f"p{pid}", pos=p["pos"], by_team=p["team"])
        self._track_emit("session", {"n": n, "player": pid, "event": "login", "name": p["name"]})

    def join(self, pid: int, team: Optional[int] = None, pos=(0.0, 0.0, 0.0), name: Optional[str] = None) -> None:
        """Test helper: player `pid` logs in (in tribe `team`, default their own)."""
        self.players[pid] = {"pos": [float(v) for v in pos], "items": [], "buffs": set(), "notes": [], "cmds": [],
                             "name": name or f"Player {pid}", "tribe": f"Tribe of {name or f'Player {pid}'}",
                             "team": team or 1_300_000_000 + pid, "level": 1, "xp": 0.0, "dead": False, "riding": None,
                             "last_death": None, "admin": False, "flags": set(), "ko": False}
        self._login(pid)

    def logout(self, pid: int) -> None:
        """Test helper: player `pid` leaves."""
        lv = self._lv(pid)
        if lv["combat"]:
            self._combat_end(pid)
        n = self._ev("logout", f"p{pid}", pos=self.players[pid]["pos"], amount=self.now - lv["session_start"])
        self._track_emit("session", {"n": n, "player": pid, "event": "logout", "secs": round(self.now - lv["session_start"])})
        self.players.pop(pid)
        self.live.pop(f"p{pid}", None)

    def _team_of(self, key: str) -> int:
        if key.startswith("p") and int(key[1:]) in self.players:
            return self.players[int(key[1:])]["team"]
        return int(key[1:]) if key.startswith("t") else 0

    def _day(self) -> Dict[str, Any]:
        """The game's clock as the mod gives it: ``"day": 163, "time": "Day 163, 17:03:37"``."""
        day, left = divmod(int(self.ev["day_secs"]), 86400)
        return {"day": day, "time": f"Day {day}, {left // 3600:02d}:{left // 60 % 60:02d}:{left % 60:02d}"}

    def _v_players(self, req_id, args):
        return [wire.reply_line(req_id, {**self._day(), "ev": self.ev["seq"], "boot": self.boot, "players": [self._cut(self._player_row(pid), args.get("fields")) for pid in self.players]})]

    def _cut(self, row: Dict[str, Any], fields: Optional[str]) -> Dict[str, Any]:
        if self.version < (0, 23):
            row.pop("account")
        if fields is None or self.version < (0, 25):          # an older mod doesn't look at it
            return row
        gone = {k for group, keys in PLAYER_FIELDS.items() if group not in fields.split(",") for k in keys}
        return {k: v for k, v in row.items() if k not in gone}

    def _player_row(self, pid: int) -> Dict[str, Any]:
        if True:
            p = self.players[pid]
            items = p["items"]
            k, lv = f"p{pid}", self._lv(pid)
            sess = max(self.now - lv["session_start"], 1.0)
            live = {"afk": lv["afk"], "idle": round(self.now - lv["active_at"]),
                    "pvp_since": round(self.now - lv["pvp_taken_at"]) if lv["pvp_taken_at"] > 0 else None,
                    "in_combat": lv["combat"], "alive_for": round(self.now - lv["life_start"]), "session": round(sess),
                    "xp_per_hour": round((p["xp"] - lv["xp0"]) / sess * 3600), "near_allies": lv["near_allies"],
                    "near_enemies": lv["near_enemies"], "enemy_structures": lv["enemy_structures"], "enemy_structures_capped": lv["es_capped"],
                    "flags": "".join(f + "," for f in ("fly", "noclip", "god") if f in p["flags"])}
            row = {"id": pid, "name": p["name"], "tribe": p["tribe"], "team": p["team"], "pos": p["pos"],
                         "level": p["level"], "xp": p["xp"], "health": 0.0 if p["dead"] else p.get("hp", 200.0), "health_max": 200.0,
                         "weight": float(len(items)), "weight_max": 300.0,
                         "items": sum(1 for i in items if not i["equipped"]), "equipped": sum(1 for i in items if i["equipped"]),
                         "riding": p["riding"], "dead": p["dead"], "admin": p["admin"],
                         "deaths": round(self._sget(k, "deaths")), "kills": round(self._sget(k, "kills")),
                         "tame_kills": round(self._sget(f"t{p['team']}", "kills")), "last_death": p["last_death"],
                         "stats": self._counters(k, PSTATS), "tribe_stats": self._counters(f"t{p['team']}", TSTATS), "live": live,
                         "account": p.get("account", "")}
            return row

    def _v_track(self, req_id, args):
        if args.get("off") == "1":
            self.track_sub = ""
            return [wire.reply_line(req_id, {"tracking": False})]
        for k in self.cfg:
            if k in args:
                self.cfg[k] = float(args[k])
        if "log" in args:
            self.log_on = "" if args["log"] == "none" else args["log"]
            self.log_custom = True
        if args.get("set") != "1":
            self.track_sub, self.track_on = req_id, args.get("on", "death,kill").split(",")
        if self.version >= (0, 34) and (args.get("forget") == "1" or "records" in args):
            self.meta_rev += 1
            if args.get("forget") == "1":
                self._forget()
            for k in list(self.live):                   # the mod does it at its next look, within 3 s
                self._meta(int(k[1:]))
        if args.get("save") == "1":
            self.save()
        return [wire.reply_line(req_id, {"sub": self.track_sub, "on": ",".join(self.track_on), "log": self.log_on,
                                         "cfg": dict(self.cfg)})]

    def _meta(self, pid: int) -> None:
        """Who a player is, in the tables of the world save."""
        p = self.players.get(pid)
        if p and self._records():
            self.names[f"p{pid}"] = {"name": p["name"], "tribe": p["tribe"], "team": p["team"]}
            self.ev["who"][self._who(f"p{pid}")] = f"p{pid}|{p['name']}"
            self.ev["who"][self._who(f"t{p['team']}")] = f"t{p['team']}|{p['tribe']}"

    def _forget(self) -> None:
        """``track set=1 forget=1`` (0.34): what was kept about players goes, the numbers of the events go on."""
        self.stats.clear(), self.names.clear(), self.death_log.clear(), self.hist.clear()
        self.hist_seq = 0
        del self.ev["who"][1:]
        self.ev["rows"] = {i: f"{row.split(',', 1)[0]},0,0,0,0,0,0,0" for i, row in self.ev["rows"].items()}
        self.save()

    def save(self) -> Dict[str, Any]:
        """Like the mod's SaveStore (every 60 s there): what survives a restart (`FakeMod(store=...)`)."""
        self.store.update({"Names": dict(self.names), "Cfg": dict(self.cfg),
                           "LogOn": self.log_on, "LogCustom": getattr(self, "log_custom", False), "Hist": list(self.hist), "HistSeq": self.hist_seq,
                           "DeathLog": {k: ";".join(v) for k, v in self.death_log.items()}})
        return self.store

    def _track_emit(self, name: str, body: Dict[str, Any]) -> None:
        body = {"ts": int(self.clock), **body}
        if name in ("death", "kill", "ko"):
            body = {**body, **self._day()}
        if self.track_sub and (name in self.track_on or self.track_on == ["all"]):
            self._out.append(wire.event_line(self.track_sub, name, body))
        if name in self.log_on.split(","):
            self._out.append(wire.event_line("*", name, body))

    def _kill_by(self, pid: int, victim: Dict[str, Any]) -> None:
        """A dino killed by an online player's hit (dino damage=... by=<pid>)."""
        self._owner_seen(victim)
        was = self.tame_was.get(victim["id"], [])
        owners = victim.get("owners") or (";".join(was) if len(was) > 1 else "")
        team = victim.get("team", 0)
        tamed = team >= 50000
        friendly = tamed and team == self.players[pid]["team"]
        self._s(f"p{pid}", "kills")
        if not (team == 2_000_000_000 and self.version >= (0, 31)):      # unclaimed: nobody's
            self._s(f"p{pid}", ("kills_friendly" if friendly else "kills_tame") if tamed else "kills_wild")
        n = self._ev("kill", f"p{pid}", "", "player", friendly, victim.get("level", 1), victim["pos"], cls=victim["class"],
                     by_team=self.players[pid]["team"], to_team=team)
        self._track_emit("kill", {"n": n, "player": pid, "victim": {"id": victim["id"], "class": victim["class"],
                                                            "team": team, "level": victim.get("level", 1),
                                                            "pos": victim["pos"], **({"owners": owners} if owners else {})}, "friendly": friendly})

    def _owner_seen(self, d: Dict[str, Any]) -> None:
        """0.31: notes who owns a tame; another one than when last looked at is an event."""
        team = d.get("team") or 0
        if self.version < (0, 31) or team < 50000:
            return
        was = self.tame_was.setdefault(d["id"], [])
        last = int(was[0].split(":")[0]) if was else None
        if team == last:
            return
        was.insert(0, f"{team}:{int(self.clock)}")
        del was[4:]
        if last is not None:
            self._track_emit("tame_owner", {"id": d["id"], "class": d["class"], "from": last, "to": team})

    def _dealt(self, pid: int, victim: Dict[str, Any], amount: float) -> None:
        team = victim.get("team", 0)
        mine = self.players[pid]["team"]
        if victim.get("kind") == "structure":
            kind = "friendly" if team == mine else "structure"
        else:
            kind = ("friendly" if team == mine else "tame") if team >= 50000 else "wild"
            if team == 2_000_000_000 and self.version >= (0, 32):       # unclaimed: nobody's, and no fight
                kind = "other"
        self._s(f"p{pid}", f"dmg_dealt_{kind}", amount)
        self._lv(pid)["active_at"] = self.now
        if kind == "tame":
            self._combat(pid, f"t{team}", dealt=amount)

    def _source(self, by: Optional[int], tame_team: Optional[int], victim: int) -> Dict[str, Any]:
        if by is not None:
            kind = "self" if by == victim else "player"
            return {"kind": kind, "key": f"p{by}", "team": self.players[by]["team"] if by in self.players else 0,
                    "json": {"kind": kind, "player": by, "tribe": self.players[by]["team"] if by in self.players else 0}}
        if tame_team is not None:
            tamed = tame_team >= 50000
            return {"kind": "tame" if tamed else "wild", "key": f"t{tame_team}" if tamed else "", "team": tame_team,
                    "json": {"kind": "tame" if tamed else "wild", "dino": "0_0", "class": "Raptor_Character_BP_C",
                             "tribe": tame_team}}
        return {"kind": "env", "key": "", "team": 0, "json": {"kind": "env", "causer": ""}}

    def _combat(self, pid: int, vs: str, dealt: float = 0.0, taken: float = 0.0) -> None:
        lv = self._lv(pid)
        if not lv["combat"]:
            lv.update(combat=True, combat_start=self.now, dealt=0.0, taken=0.0, vs=[])
            self._s(f"p{pid}", "fights")
            self._track_emit("combat_start", {"player": pid, "vs": vs})
        lv["pvp_last"] = self.now
        lv["dealt"] += dealt
        lv["taken"] += taken
        if vs not in lv["vs"]:
            lv["vs"].append(vs)

    def _combat_end(self, pid: int) -> None:
        lv = self._lv(pid)
        self._track_emit("combat_end", {"player": pid, "secs": round(lv["pvp_last"] - lv["combat_start"]),
                                        "dealt": round(lv["dealt"]), "taken": round(lv["taken"]),
                                        "vs": "," + "".join(v + "," for v in lv["vs"])})
        lv["combat"] = False

    def hit_player(self, pid: int, amount: float, by: Optional[int] = None, tame_team: Optional[int] = None,
                   dtype: str = "DmgType_Melee_Human_C", weapon: str = "PrimalItem_WeaponSword_C") -> None:
        """Test helper: player `pid` takes `amount` from player `by`, from a dino of tribe
        `tame_team` (wild if below 50000), or from the environment."""
        src = self._source(by, tame_team, pid)
        team = self.players[pid]["team"]
        friendly = src["team"] == team and src["key"] not in (f"p{pid}", "")
        self._s(f"p{pid}", f"dmg_taken_{'friendly' if friendly else src['kind']}", amount)
        lv = self._lv(pid)
        lv["active_at"] = self.now
        if not friendly and src["kind"] in ("player", "tame") and not (src["team"] == 2_000_000_000 and self.version >= (0, 32)):
            lv["pvp_taken_at"] = self.now
            self._combat(pid, src["key"], taken=amount)
        if by is not None and by in self.players and by != pid:
            self._s(f"p{by}", f"dmg_dealt_{'friendly' if friendly else 'player'}", amount)
            self._lv(by)["active_at"] = self.now
            if not friendly:
                self._combat(by, f"p{pid}", dealt=amount)
        self._track_emit("hit", {"player": pid, "amount": amount, "dtype": dtype, "cause": src["kind"],
                                 "friendly": friendly, "by": src["json"]})
        if src["kind"] == "player":                 # a player character's hit: weapon, fists, projectile
            if not friendly:
                self._s(src["key"], "hits_dealt_player")
                self._s(f"p{pid}", "hits_taken_player")
            a = self.players.get(by, {"pos": [0.0, 0.0, 0.0]})
            row = self._ev_fight(by, pid, amount, friendly, self.players[pid]["pos"], (src["team"], team))
            self._track_emit("pvp_hit", {**row, "attacker": by, "attacker_tribe": src["team"], "victim": pid,
                                         "victim_tribe": team, "amount": amount, "health_left": 200.0 - amount,
                                         "weapon": weapon, "dtype": dtype, "friendly": friendly,
                                         "dist": round(math.dist(a["pos"], self.players[pid]["pos"])),
                                         "pos": list(self.players[pid]["pos"])})

    def kill_player(self, pid: int, by: Optional[int] = None, tame_team: Optional[int] = None, how: str = "", after: int = -1) -> None:
        """Test helper: player `pid` dies (killed by player `by`, a dino of tribe `tame_team`, or the environment). v0.31: `how`: fall, drown, starve,
        thirst, cold, heat; with an attacker too, whose last hit was `after` seconds before."""
        how = how if self.version >= (0, 31) else ""
        p = self.players[pid]
        k, lv = f"p{pid}", self._lv(pid)
        p["dead"], p["last_death"] = True, list(p["pos"])
        src = self._source(by, tame_team, pid)
        friendly = src["team"] == p["team"] and src["key"] not in (k, "")
        life = self.now - lv["life_start"]
        self._s(k, "deaths")
        self._s(k, f"deaths_{'friendly' if friendly else src['kind']}")
        self._smax(k, "life_longest", life)
        self._sset(k, "kill_streak", 0.0)
        self._s(k, "death_streak")
        self._smax(k, "worst_death_streak", self._sget(k, "death_streak"))
        if self._records():
            self.death_log[k] = ([f"{int(self.clock)},{round(p['pos'][0])},{round(p['pos'][1])},{round(p['pos'][2])}"]
                                 + self.death_log.get(k, []))[:10]
        p["corpse"] = {"pos": list(p["pos"]), "items": len(p["items"])}
        self._bag_n += 1
        self.bags.append({"id": f"Body_{self._bag_n}", "player": pid, "kind": "body", "pos": list(p["pos"]), "until": self.now + 1800,
                          "goods": [dict(i, equipped=False) for i in p["items"]]})
        p["items"] = []
        rider = next((o for o, q in self.players.items() if tame_team is not None and q["team"] == tame_team and q["riding"]), None)
        n = self._ev("death", src["key"] if src["kind"] in ("player", "self") else f"p{rider}" if rider is not None else "", k, src["kind"], friendly,
                     pos=p["pos"], amount=life, cls=src["json"].get("class", "") if src["kind"] != "env" else how, by_team=src["team"], to_team=p["team"])
        rode = {"rider": rider} if rider is not None and src["kind"] == "tame" else {}
        self._track_emit("death", {"n": n, **rode, "player": pid, "name": p["name"], "pos": list(p["pos"]), "cause": src["kind"],
                                   "friendly": friendly, "life": round(life), "killer": src["json"], **({"how": how} if how else {}), **({"after": after} if after >= 0 else {})})
        victim = {"player": pid, "name": p["name"]}
        kk = src["key"]
        if src["kind"] == "player":
            if friendly:
                self._s(kk, "kills_friendly")
            else:
                for stat in ("kills", "kills_player", "kill_streak"):
                    self._s(kk, stat)
                self._smax(kk, "best_kill_streak", self._sget(kk, "kill_streak"))
                self._sset(kk, "death_streak", 0.0)
            self._track_emit("kill", {"n": n, "player": by, "victim": victim, "friendly": friendly})
        elif src["kind"] == "tame":
            self._s(kk, "kills")
            self._s(kk, "kills_friendly" if friendly else "kills_player")
            self._track_emit("kill", {"n": n, **rode, "tribe": src["team"], "by": src["json"], "victim": victim, "friendly": friendly})

    def account_skins(self, pid: int, *classes: str) -> None:
        """Test helper: skins of the account itself. The game marks them, and each new body gets them again."""
        for i in self.players[pid]["items"]:
            if i["class"] in {c.rsplit(".", 1)[-1] for c in classes}:
                i["initial"] = True

    def respawn(self, pid: int, pos=(0.0, 0.0, 0.0)) -> None:
        """Test helper: a dead player gets a new body."""
        p = self.players[pid]
        p["dead"], p["pos"] = False, [float(v) for v in pos]
        lv = self._lv(pid)
        lv.update(life_start=self.now, last_pos=None, spawned=True)
        self._s(f"p{pid}", "respawns")
        self._track_emit("respawn", {"player": pid, "pos": list(p["pos"])})

    def knock_out(self, pid: int, by: Optional[int] = None) -> None:
        """Test helper: player `pid` goes unconscious (knocked out by player `by`)."""
        p = self.players[pid]
        p["ko"] = True
        self._s(f"p{pid}", "knockouts")
        src = self._source(by, None, pid)
        if src["kind"] == "player":
            self._s(src["key"], "kos_dealt")
        n = self._ev("ko", src["key"] if src["kind"] == "player" else "", f"p{pid}", src["kind"], pos=p["pos"], by_team=src["team"], to_team=p["team"])
        self._track_emit("ko", {"n": n, "player": pid, "pos": list(p["pos"]), "by": src["json"]})

    def set_flag(self, pid: int, flag: str, on: bool = True) -> None:
        """Test helper: a cheat state (fly, noclip, god); the next tick reports it."""
        (self.players[pid]["flags"].add if on else self.players[pid]["flags"].discard)(flag)

    def _suspect(self, pid: int, reason: str, **extra) -> None:
        self._s(f"p{pid}", f"suspect_{reason}")
        self._track_emit("suspect", {"player": pid, "reason": reason, "admin": self.players[pid]["admin"], **extra})

    def tick(self, secs: float = 3.0) -> None:
        """One tracking scan after `secs` seconds: play time, AFK, distance, cheats, nearby, history, fights."""
        self.now += secs
        self.clock += secs
        self.ev["day_secs"] += secs * self.day_speed
        self._tell_hits()
        self._look_zones()
        for sid in [k for k, a in self.world.items() if a.get("gone_at", self.now + 1) <= self.now]:
            self.world.pop(sid)                              # a bag of `near bodies=`
        for d in self.world.values():
            if d["kind"] == "dino" and not self._is_dead(d):
                self._owner_seen(d)
        for d in self.world.values():                        # the game drops this order within seconds when the player is of another tribe
            who = d.get("order", {}).get("follow")
            if who is not None and self.now - d["follows_since"] >= 6 and (who not in self.players or self.players[who]["team"] != d["team"]):
                d["order"]["follow"] = None
        for w in self.watch_wide.values():
            if w["next"] <= self.now:
                self._out += self._look_wide(w)
        r = self.cfg["radius"]
        for pid, p in self.players.items():
            k, lv = f"p{pid}", self._lv(pid)
            if not p["dead"]:
                last = lv["last_pos"]
                if last is not None:
                    d = math.dist(last, p["pos"])
                    if d > self.cfg["tp_dist"]:
                        self._suspect(pid, "teleport", dist=round(d))
                    else:
                        self._s(k, "dist_mounted" if p["riding"] else "dist_foot", d)
                        if not p["riding"] and secs > 0 and math.dist(last[:2], p["pos"][:2]) / secs > self.cfg["foot_speed"]:
                            self._suspect(pid, "speed", speed=round(math.dist(last[:2], p["pos"][:2]) / secs))
                    if d > 100:
                        lv["active_at"] = self.now
                lv["last_pos"] = list(p["pos"])
                for flag in ("fly", "noclip", "god"):
                    on = flag in p["flags"]
                    if on and not lv.get(f"f_{flag}"):
                        self._suspect(pid, flag)
                    lv[f"f_{flag}"] = on
                allies = enemies = 0
                who = []
                for oid, o in self.players.items():
                    if oid != pid and not o["dead"] and math.dist(o["pos"], p["pos"]) <= r:
                        if o["team"] == p["team"]:
                            allies += 1
                        else:
                            enemies += 1
                            who.append(f"p{oid}")
                if enemies and not lv["near_enemies"]:
                    self._track_emit("enemy_near", {"player": pid, "enemies": enemies, "who": who, "pos": p["pos"]})
                lv["near_allies"], lv["near_enemies"] = allies, enemies
                ns, tribes = 0, set()
                close, cap = [a for a in self.world.values() if a["kind"] == "structure" and math.dist(a["pos"], p["pos"]) <= r], int(self.cfg["near_cap"])
                for a in close[:cap]:                    # their own count for the limit too
                    if (a.get("team") or 0) >= 50000 and a["team"] != p["team"]:
                        ns += 1
                        tribes.add(a["team"])
                if ns and not lv["enemy_structures"]:
                    self._track_emit("enemy_base", {"player": pid, "structures": ns, "tribes": sorted(tribes), "pos": p["pos"]})
                lv["enemy_structures"], lv["es_capped"] = ns, len(close) > cap
                if self.now - lv["hist_at"] >= self.cfg["hist_every"]:
                    self._hist(pid, p, lv)
                    lv["hist_at"] = self.now
            afk = self.now - lv["active_at"] >= self.cfg["afk"]
            self._s(k, "play_total", secs)
            self._s(k, "play_afk" if afk else "play_active", secs)
            if afk != lv["afk"]:
                lv["afk"] = afk
                self._track_emit("afk", {"player": pid, "afk": afk})
            if lv["combat"] and self.now - lv["pvp_last"] > self.cfg["combat"]:
                self._combat_end(pid)

    def _hist(self, pid: int, p: Dict[str, Any], lv: Dict[str, Any]) -> None:
        if not self._records():
            return
        self.hist_seq += 1
        flags = ("r" if p["riding"] else "") + ("a" if lv["afk"] else "") + ("c" if lv["combat"] else "") + \
            ("s" if lv.pop("spawned", False) else "")
        row = f"{self.hist_seq},{pid},{int(self.clock)},{round(p['pos'][0])},{round(p['pos'][1])},{round(p['pos'][2])},{flags}"
        idx = (self.hist_seq - 1) % HIST_CAP
        if idx < len(self.hist):
            self.hist[idx] = row
        else:
            self.hist.append(row)

    # -- get (v0.12): the full live state of one thing by its game id ------------------------------

    def _v_get(self, req_id, args):
        if "id" not in args:
            return [wire.error_line(req_id, "bad_args", "need id")]
        kind, id_ = args.get("kind", "dino"), args["id"]
        nf = [wire.error_line(req_id, "not_found", f"no {kind} {id_}")]
        if kind in ("dino", "structure"):
            a = self.world.get(id_)
            if a is None or a["kind"] != kind:
                return nf
            if kind == "dino" and self.version >= (0, 33) and "breeding" in args.get("fields", ""):
                out = self._dino_state(a)
                return [wire.reply_line(req_id, {**out, **({"imprinter_id": a.get("imprinter_id", "")} if self.version >= (0, 37) else {}), **self._breeding(a, out["tamed"])})]
            if kind == "dino":
                out = self._dino_state(a)
                hp = a.get("health_pct", 100.0) * 10
                out.update(stats={n: ([hp, 1000.0] if n == "HEALTH" else [100.0, 100.0]) for n in STAT_NAMES},
                           mutations={"female": a.get("mutf", 0), "male": a.get("mutm", 0)}, baby_age=float(a.get("age", 1.0)), tamer=a.get("tname", ""),
                           imprinter_name=a.get("imprinter", ""), **({"imprinter_id": a.get("imprinter_id", "")} if self.version >= (0, 37) else {}), owning_player_id=out["pid"],
                           owning_player_name=a.get("pname", ""), aggression=1, tamed_on_server="", uploaded_from="",
                           ancestors=0, ancestors_male=0,
                           items=[self._item_state(i) for i in a.get("items", [])])
            else:
                out = self._structure_state(a)
                container = self._inventory_of(a) is not None
                out.update(linked=0, container=container)
                if container:
                    out.update(locked=bool(a.get("locked")), items=[self._item_state(i) for i in a.get("items", [])])
            return [wire.reply_line(req_id, out)]
        if kind == "player":
            pid = int(id_)
            if pid not in self.players:
                return [wire.error_line(req_id, "not_found", f"no online player {id_}")]
            return [wire.reply_line(req_id, {**self._player_row(pid),
                                             "inventory": [self._item_state(i) for i in self.players[pid]["items"]]})]
        if kind == "item":
            where = args.get("in", "")
            places = []
            if where in ("", "player"):
                places += [(f"p{pid}", p["items"]) for pid, p in self.players.items()]
            if where in ("", "dino", "structure"):
                places += [(a["id"], a.get("items", [])) for a in self.world.values()
                           if where in ("", a["kind"])]
            for owner, items in places:
                for it in items:
                    if it.get("id") == id_:
                        pod = {}
                        if self.version >= (0, 33) and args.get("pod") == "1":
                            from ._fakepod import pod_json
                            pod = {"pod": pod_json(it["dino"]) if it.get("dino") else None}
                        return [wire.reply_line(req_id, {**self._item_state(it), "owner": owner, **pod})]
            return nf
        if kind == "tribe":
            team = int(id_)
            members = {k: v for k, v in self.names.items() if v.get("team") == team}
            return [wire.reply_line(req_id, {"id": team, "kind": "tribe", "members": members,
                                             "tame_stats": self._counters(f"t{team}", TSTATS)})]
        return [wire.error_line(req_id, "bad_args", f"unknown kind {kind}")]


    def _breeding(self, d: Dict[str, Any], tamed: bool) -> Dict[str, Any]:
        """The raw numbers DinoBreed sends (v0.33): times on the game's clock, and a type of cuddle also when there is none to come."""
        said = dict(self.breed.get(d["id"], {}))
        taming = said.pop("taming", {"affinity": 0.0, "required": 1000.0})
        age = float(d.get("age", 1.0))
        return {"breeding": {"game_time": self.now, "dead": self._is_dead(d), "baby": age < 1, "baby_age": age, "mating_enabled": False, "next_mating_time": 0.0,
                             "next_cuddle_time": 0.0, "cuddle_type": 0, "cuddle_food": "", "pregnancy": None, **said}, "taming": None if tamed else taming}

    def _v_batch(self, req_id, args):
        cmds = [c for c in args.get("cmds", "").split("|") if c.strip()]
        out = []
        for n, cmd in enumerate(cmds, 1):
            sub_id, verb, sub_args = wire.parse_request(f"AB {req_id}.{n} {cmd}")
            self._deep += 1
            try:
                out += self._handle(sub_id, verb, sub_args)
            finally:
                self._deep -= 1
        return out + [wire.reply_line(req_id, {"n": len(cmds)})]

    def _v_deathcache(self, req_id, args):
        if "player" not in args:
            return [wire.error_line(req_id, "bad_args", "need player")]
        r, last = float(args.get("r", 1500)), int(args.get("last", 5))
        deaths = []
        for entry in self.death_log.get(f"p{args['player']}", [])[:last]:
            ts, x, y, z = (float(v) for v in entry.split(","))
            here = [x, y, z]
            bodies = [{"name": p["name"], "team": p["team"], "items": p["corpse"]["items"], "pos": p["corpse"]["pos"]}
                      for p in self.players.values() if p.get("corpse") and math.dist(p["corpse"]["pos"], here) < r]
            near = [a for a in self.world.values() if a["kind"] == "structure" and math.dist(a["pos"], here) < r]
            caches = [{"kind": "cache", "id": a["id"], "class": a["class"], "team": a.get("team", 0),
                       "items": len(a.get("items", [])), "pos": a["pos"]} for a in near if "Cache" in a["class"]]
            deaths.append({"ts": int(ts), "pos": [round(x), round(y), round(z)], "bodies": bodies, "caches": caches,
                           "structures": len(near), "structures_capped": False,
                           "tribes": sorted({a.get("team", 0) for a in near})})
        return [wire.reply_line(req_id, {"player": int(args["player"]), "deaths": deaths})]

    def _v_bag(self, req_id, args):
        """bag player= [bring=<id>]: the bodies and death bags of a player that have something in them; bring: into their inventory. The account's own
        skins ("initial", account_skins()) never come: every new body has them. v0.31 doesn't count them, and "free" says how many are skins or chibis."""
        if "player" not in args:
            return [wire.error_line(req_id, "bad_args", "need player")]
        pid = int(args["player"])
        new, me = self.version >= (0, 31), self.players.get(pid)
        name = lambda i: i["class"].rsplit(".", 1)[-1]
        skin = lambda i: new and any(s in name(i) for s in ("PrimalItemSkin", "PrimalItemCostume", "PrimalItemStructureSkin", "PrimalItemAccessory", "Chibi"))
        goods = lambda b: [i for i in b["goods"] if not (new and i.get("initial"))]
        free = lambda items: {"free": sum(map(skin, items))} if new else {}
        mine = [b for b in self.bags if b["player"] == pid and goods(b) and b["until"] > self.now]
        if "bring" not in args:
            cap = self.slot_limit.get(f"p{pid}")
            room = -1 if me is None or me.get("dead") else 10 ** 6 if cap is None else max(0, cap - len(me["items"]))      # v0.30
            return [wire.reply_line(req_id, {"player": pid, "bags": [
                {"id": b["id"], "kind": b["kind"], "items": len(goods(b)), **free(goods(b)), "fit": min(room, len(goods(b))), "left": round(b["until"] - self.now),
                 "pos": [round(v) for v in b["pos"]]} for b in mine]})]
        if pid not in self.players or self.players[pid].get("dead"):
            return [wire.error_line(req_id, "not_found", f"no living player {pid}")]
        bag = next((b for b in mine if b["id"] == args["bring"]), None)
        if bag is None:
            return [wire.error_line(req_id, "no_bag", args["bring"])]
        inv, cap, had = self.players[pid]["items"], self.slot_limit.get(f"p{pid}"), goods(bag)
        came = [i for i in had if not i.get("initial")][:None if cap is None else max(0, cap - len(inv))]
        inv += came
        bag["goods"] = [i for i in bag["goods"] if all(i is not c for c in came)]
        return [wire.reply_line(req_id, {"player": pid, "bag": bag["id"], "moved": len(came), "left": len(had) - len(came), **free(came)})]

    def _alive(self, req_id, args):
        p, err = self._player(req_id, args)
        if p is not None and p.get("dead"):
            return None, [wire.error_line(req_id, "not_found", f"no living player {args['player']}")]
        return p, err

    def _v_gear(self, req_id, args):
        """gear player= [repair=worn|all|<id>,<id>]. An item is as good as its "durability" of "durability_max" (100); "slot" 0 to 9 is on the hotbar."""
        if args.get("repair", "all") not in ("worn", "all") and "_" not in args["repair"]:
            return [wire.error_line(req_id, "bad_args", "repair=worn, repair=all or repair=<id>,<id>")]
        p, err = self._alive(req_id, args)
        if err:
            return err
        rows, done = [], 0
        for i in p["items"]:
            most, on_me = float(i.get("durability_max", 100.0)), i["equipped"] or 0 <= i.get("slot", -1) <= 9
            if i["bp"] or i.get("engram") or equipment_kind(i["class"]) is None or i["durability"] >= most:
                continue
            if "repair" not in args:
                rows.append({"id": i["id"], "class": i["class"], "q": i["quality"], "dur": i["durability"], "max": most, "worn": bool(on_me)})
            elif args["repair"] == "all" or (args["repair"] == "worn" and on_me) or i["id"] in args["repair"].split(","):
                i["durability"], done = most, done + 1
        return [wire.reply_line(req_id, {"player": int(args["player"]), "repaired": done, "items": rows})]

    def _v_statpoints(self, req_id, args):
        """statpoints player= [to=craft|back=1]. A player here has their level's points in health until `points` says otherwise.
        "now" (12 numbers), when a test sets it: how much health and so on they have; the switch keeps the number and gives back what it cut off."""
        base, per = (100, 100, 200, 150, 100, 100, 0, 100, 0, 0, 0, 0), (10, 10, 0, 20, 10, 10, 0, 10, .05, .015, 2, .1)
        top = lambda k: base[k] + per[k] * pts[k]
        p, err = self._alive(req_id, args)
        if err:
            return err
        pid = int(args["player"])
        pts = p.setdefault("points", [p["level"] - 1] + [0] * 11)
        if pid in self.craft and pts[11] < self.craft[pid]["n"] + self.craft[pid]["was"][11]:
            del self.craft[pid]
        row = self.craft.get(pid)
        if "to" in args and not row and sum(pts[:11]):
            if sum(pts) > 254:
                return [wire.error_line(req_id, "too_many", "over 254 points")]
            self.craft[pid] = row = {"was": pts[:], "n": sum(pts[:11]), "cut": [0] * 6}
            pts[:] = [0] * 11 + [sum(pts)]
            for k in (0, 1, 3, 4, 5) if "now" in p else ():
                row["cut"][k] = max(0, p["now"][k] - top(k))
                p["now"][k] = min(p["now"][k], top(k))
        elif args.get("back") == "1" and "to" not in args and row:
            pts[:] = [a + b for a, b in zip(pts[:11], row["was"])] + [pts[11] - row["n"]]
            for k in (0, 1, 3, 4, 5) if "now" in p else ():
                p["now"][k] = min(p["now"][k] + row["cut"][k], top(k))
            del self.craft[pid]
        return [wire.reply_line(req_id, {"player": pid, "on": pid in self.craft, "moved": self.craft.get(pid, {}).get("n", 0), "points": list(pts),
                                         "max": [round(b + k * n, 3) for b, k, n in zip(base, per, pts)], "per": list(per)})]

    def _v_char(self, req_id, args):
        """char player= [extra=] [points=<12 numbers>] [xp=] [epoints=] [hexagons=] [now=<stat>:<value>,..]"""
        base, per = (100, 100, 200, 100, 100, 100, 0, 100, 0, 0, 0, 0), (10, 10, 0, 20, 10, 10, 0, 10, .05, .015, 2, .1)
        p, err = self._alive(req_id, args)
        if err:
            return err
        pid, new = int(args["player"]), args.get("points")
        if new is not None and len([n for n in new.split(",") if n]) != 12:
            return [wire.error_line(req_id, "bad_args", "points are 12 numbers")]
        if new is not None and pid in self.craft:
            return [wire.error_line(req_id, "bad_args", "their points are in crafting now: statpoints back=1 first")]
        pts = p.setdefault("points", [p["level"] - 1] + [0] * 11)
        top = lambda k: base[k] + per[k] * pts[k]
        now = p.setdefault("now", [0 if k == 2 else top(k) for k in range(12)])
        if "extra" in args:
            p["level"] = int(args["extra"]) + 1
        if new is not None:
            pts[:] = [int(n) for n in new.split(",") if n]
        if "xp" in args:
            p["xp"] = float(args["xp"])
        if "epoints" in args:
            p["engram_points"] = int(args["epoints"])
        if "hexagons" in args:
            p["hexagons"] = int(args["hexagons"])
        for pair in [x for x in args.get("now", "").split(",") if x]:
            k, value = pair.split(":")
            now[int(k)] = float(value)
        now[:] = [min(max(v, 0), top(k)) for k, v in enumerate(now)]
        if "HEALTH" in p.get("stats", {}):
            p["stats"]["HEALTH"] = [now[0], top(0)]
        return [wire.reply_line(req_id, {"player": pid, "level": p["level"], "extra": p["level"] - 1, "spend": max(0, p["level"] - 1 - sum(pts)), "xp": p.get("xp", 0), "hexagons": p.get("hexagons", 0), "craft": pid in self.craft,
                                         "points": list(pts), "now": [round(v, 3) for v in now], "max": [round(top(k), 3) for k in range(12)], "per": list(per)})]

    def _v_engram(self, req_id, args):
        """engram player= [from=] | give=<path>[,<path>] [force=1] [quiet=1] | drop=<path>[,<path>] (0.38). "engrams" of a player is the list of class names; `engram_levels` (class name: level, a test
        sets it) is what the game asks for, 1 for all others. engram hide= | show= [more=1] | hidden=1: of the whole server, `engram_names` (a test sets it) are the ones the
        mod knows, None: any; `engrams_shown` is what the players see, None: what Game.ini says; `engrams_moved` (a test sets it): the game has another list by now, so others are hidden."""
        if self.version >= (0, 37) and {"hide", "show", "hidden"} & set(args):
            now, known, odd = self.__dict__.get("engrams_shown"), self.__dict__.get("engram_names"), []
            if "hidden" in args:
                return [wire.reply_line(req_id, {"hidden": list(now or []), "used": now is not None, **({"item": self.__dict__.get("engrams_moved") is None and args["item"].rsplit("PrimalItemStructure_", 1)[-1].rsplit("_C", 1)[0].split(".")[0] in (now or [])}
                                                                                                       if "item" in args else {})})]
            if args.get("more") == "1" and "set" not in args:
                return [wire.error_line(req_id, "bad_args", "more needs set")]
            if "set" in args and args.get("show") != "all":
                if self.__dict__.get("engrams_set") != args["set"]:
                    return [wire.error_line(req_id, "no_set", "the beginning of this list is missing")]
            else:
                self.engrams_set, self.engrams_work = args.get("set", ""), [] if args.get("show") == "all" else list(now or [])
            off = self.engrams_work
            for key in ("show", "hide"):
                for name in [n for n in args.get(key, "").split(",") if n and (key, n) != ("show", "all")]:
                    if known is not None and name not in known:
                        odd.append(name)
                    elif key == "hide" and name not in off:
                        off.append(name)
                    elif key == "show" and name in off:
                        off.remove(name)
            if args.get("more") != "1":
                if off != (now or []) or now is None and not odd:
                    self.engrams_shown = list(off)
            return [wire.reply_line(req_id, {"hidden": len(off), "unknown": odd})]
        p, err = self._player(req_id, args)
        if err:
            return err
        pid, mine = int(args["player"]), p.setdefault("engrams", [])
        if "drop" in args and self.version >= (0, 38):
            out = {"taken": [], "without": [], "refused": []}
            for path in filter(None, args["drop"].split(",")):
                name = path.rsplit(".", 1)[-1]
                fine = path.startswith("/") and name.endswith("_C") and "PrimalItem" in name
                out["refused" if not fine else "taken" if name in mine else "without"].append(name if fine else path)
                if fine and name in mine:
                    mine.remove(name)
            return [wire.reply_line(req_id, {"player": pid, **out, "left": len(mine)})]
        if "give" not in args:
            at = max(0, int(args.get("from", 0)))
            return [wire.reply_line(req_id, {"player": pid, "all": len(mine), "from": at, "has": mine[at:at + 200]})]
        done, had, refused = [], [], []
        for path in args["give"].split(","):
            name = path.rsplit(".", 1)[-1]
            if not (path.startswith("/") and name.endswith("_C") and "PrimalItem" in name):
                refused.append(path)
            elif name in mine:
                had.append(name)
            elif args.get("force") == "1" or p["level"] >= self.__dict__.setdefault("engram_levels", {}).get(name, 1):
                mine.append(name)
                done.append(name)
            else:
                refused.append(name)
        return [wire.reply_line(req_id, {"player": pid, "done": done, "had": had, "refused": refused})]

    def _v_loot(self, req_id, args):
        """loot begin= | items= | add= | commit= | chance= | reset= ; none: what is changed. `loot_tables` holds the tables as read back (test helper)."""
        from . import loot as lootlines
        known = lambda path: path.split(".")[0] + "." + path.split(".")[0].rsplit("/", 1)[-1] + "_C"
        tables, chances = self.__dict__.setdefault("loot_tables", {}), self.__dict__.setdefault("bag_chances", {})
        draft = self.__dict__.setdefault("_loot_draft", [])
        shared = lambda path: path.rsplit("/", 1)[-1].startswith("LootItemSets_")
        crate = lambda path: "DinoDropInventory" not in path and not shared(path)
        if "begin" in args:
            if len(args["sets"].split(":")) != 4:
                return [wire.error_line(req_id, "bad_args", "sets=min:max:power:norepeat")]
            if shared(args["begin"]) and self.version < (0, 38):
                return [wire.error_line(req_id, "bad_class", args["begin"])]
            draft[:] = [args]
            return [wire.reply_line(req_id, {"crate": crate(args["begin"]), **({"way": 1} if self.version >= (0, 39) else {})})]
        if "items" in args or "add" in args:
            if not draft:
                return [wire.error_line(req_id, "no_table", "begin= first")]
            draft.append(args)
            if "items" in args:
                n = sum(len(folder.split(":")[1].split(",")) for a in draft if "items" in a for folder in a["items"].split(";"))
                return [wire.reply_line(req_id, {"items": n, **({"late": 0} if self.version >= (0, 39) else {})})]
            return [wire.reply_line(req_id, {"pieces": 1})]
        if "commit" in args:
            if not draft or draft[0]["begin"] != args["commit"]:
                return [wire.error_line(req_id, "no_table", "not the one that was begun")]
            try:
                table = lootlines.read([*draft, args])
            except ValueError as e:
                return [wire.error_line(req_id, "incomplete", str(e))]
            draft.clear()
            tables[known(args["commit"])] = {"mark": args.get("mark", "1"), "table": table}
            return [wire.reply_line(req_id, {"class": known(args["commit"]), "mark": args.get("mark", "1")})]
        if "chance" in args:
            row = chances.setdefault(known(args["chance"]), {"was": 0.3})
            row["value"] = min(1.0, max(0.0, float(args["value"])))
            return [wire.reply_line(req_id, {"class": known(args["chance"]), "value": row["value"], "was": row["was"]})]
        if "reset" in args:
            gone = [(d, k) for d in (tables, chances) for k in d if args["reset"] in ("all", k, k.split(".")[0])]
            for d, k in gone:
                del d[k]
            return [wire.reply_line(req_id, {"reset": len(gone)})]
        return [wire.reply_line(req_id, {"tables": [{"class": k, "mark": v["mark"], "crate": crate(k)} for k, v in tables.items()],
                                         "chances": [{"class": k, **v} for k, v in chances.items()], "filled": 0})]

    def _v_chibi(self, req_id, args):
        """chibi player= [from= to= | id= xp= | mine= | back=1]. A chibi here keeps its XP under "chibi_xp" and its mark under "chibi_mark"."""
        table = (0, 30_000, 135_000, 540_000, 1_005_000, 2_025_000)
        given = {k for k in ("from", "to", "id", "xp") if k in args}
        if given and given != {"id", "xp"} and (given != {"from", "to"} or args["from"] == args["to"]):
            return [wire.error_line(req_id, "bad_args", "from= and to=, or id= and xp=")]
        p, err = self._alive(req_id, args)
        if err:
            return err
        pid = int(args["player"])
        self._chibi_look()
        own = lambda: {i["id"]: i for i in p["items"] if "ChibiDino" in i["class"] and not (i["bp"] or i.get("engram"))}
        mine, marked = own(), self.chibi_own.get(pid)
        if "mine" in args:
            it = mine.get(args["mine"])
            if it is None:
                return [wire.error_line(req_id, "no_item", "chibi")]
            whose = next((k for k, r in self.chibi_own.items() if r["mark"] == it.get("chibi_mark")), None)
            if whose not in (None, pid):
                return [wire.error_line(req_id, "taken", "chibi")]
            if whose is None:
                it["chibi_mark"] = f"{random.randint(1, 2147483000)}_{random.randint(1, 2147483000)}"
                self.chibi_own[pid] = {"mark": it["chibi_mark"]}
        elif args.get("back") == "1":
            cap = self.slot_limit.get(f"p{pid}")
            code = "none_marked" if marked is None else "with_you" if any(i.get("chibi_mark") == marked["mark"] for i in mine.values()) else \
                "full" if cap is not None and len(p["items"]) >= cap else None
            if code:
                return [wire.error_line(req_id, code, "chibi")]
            self.chibi_gone.add(marked["mark"])
            marked["mark"] = f"{random.randint(1, 2147483000)}_{random.randint(1, 2147483000)}"
            p["items"].append({**marked["item"], "id": _new_item_id(), "equipped": False, "chibi_mark": marked["mark"]})
            mine = own()
        if any(args[k] not in mine for k in given - {"xp"}):
            return [wire.error_line(req_id, "no_item", "no such chibi")]
        if "xp" in given:
            mine[args["id"]]["chibi_xp"] = min(max(float(args["xp"]), 0.0), float(table[-1]))
        elif given:
            a, b_ = mine[args["from"]], mine[args["to"]]
            if any(r["mark"] == a.get("chibi_mark") for k, r in self.chibi_own.items() if k != pid):
                return [wire.error_line(req_id, "taken", "chibi")]
            go = max(0.0, min(a.get("chibi_xp", 0.0), table[-1] - b_.get("chibi_xp", 0.0)))
            a["chibi_xp"], b_["chibi_xp"] = a.get("chibi_xp", 0.0) - go, b_.get("chibi_xp", 0.0) + go
        self._chibi_look()
        level, row = lambda i: sum(i.get("chibi_xp", 0.0) >= n for n in table[1:]), self.chibi_own.get(pid)
        return [wire.reply_line(req_id, {"player": pid, "mine": row and {"class": row["item"]["class"], "level": level(row["item"]), "xp": row["item"].get("chibi_xp", 0.0), "at": row["at"]}, "chibis": [
            {"id": k, "class": i["class"], "level": level(i), "xp": i.get("chibi_xp", 0.0), "worn": i["equipped"], "mine": bool(row) and i.get("chibi_mark") == row["mark"]} for k, i in mine.items()]})]

    def _chibi_look(self):
        """What the mod's round does: old copies of a chibi that came back are gone, and what is known of a marked one is renewed."""
        for p in self.players.values():
            p["items"][:] = [i for i in p["items"] if i.get("chibi_mark") not in self.chibi_gone]
            for i in p["items"]:
                for row in self.chibi_own.values():
                    if row["mark"] == i.get("chibi_mark"):
                        row["item"], row["at"] = dict(i), round(self.now)

    def _v_safe(self, req_id, args):
        """safe player= put=<item id> [n=] | safe player= give=<key> | safe [from=] [limit=] [gone=1]"""
        if "put" not in args and "give" not in args:
            start = int(args.get("from", 0))
            res = {"n": len(self.safe), "rows": [{k: r[k] for k in ("key", "who", "n", "at", "item")}
                                                 for r in self.safe[start:start + int(args.get("limit", 50))]]}
            if args.get("gone") == "1":
                res["gone"] = self.safe_gone or [""]
            return [wire.reply_line(req_id, res)]
        pid = int(args.get("player", -1))
        if pid not in self.players or self.players[pid].get("dead"):
            return [wire.error_line(req_id, "not_found", f"no living player {pid}")]
        self._chibi_look()
        inv = self.players[pid]["items"]
        if "put" in args:
            it = next((i for i in inv if i["id"] == args["put"] and not i["equipped"]), None)
            if it is None:
                return [wire.error_line(req_id, "no_item", "not among what the player carries")]
            n = int(args.get("n", it["qty"]))
            if not 0 < n <= it["qty"]:
                return [wire.error_line(req_id, "bad_amount", str(it["qty"]))]
            if "StartingNote" in it["class"] or it.get("spoils"):          # the real mod sees the item's spoiling time; tests set "spoils"
                return [wire.error_line(req_id, "spoils", "an implant, or it spoils")]
            whose = next((k for k, r in self.chibi_own.items() if r["mark"] == it.get("chibi_mark")), None)
            if whose not in (None, pid):
                return [wire.error_line(req_id, "taken", "somebody else's own chibi")]
            if whose == pid:
                del self.chibi_own[pid]                  # who buys it keeps it
            row = {"key": random.randint(1, 2147483000), "who": pid, "n": n, "at": round(self.now), "item": dict(it)}
            self.safe.append(row)
            it["qty"] -= n
            if not it["qty"]:
                inv.remove(it)
            return [wire.reply_line(req_id, {"player": pid, "key": row["key"], "n": n, "item": self._item_state(row["item"])})]
        row = next((r for r in self.safe if r["key"] == int(args["give"])), None)
        if row is None:
            return [wire.error_line(req_id, "no_key", args["give"])]
        cap = self.slot_limit.get(f"p{pid}")
        if cap is not None and len(inv) >= cap:
            return [wire.error_line(req_id, "full", "no free slot")]
        left, size, item = row["n"], self.stack_size or 10 ** 9, row["item"]          # onto the part stacks first, the rest beside them (PIE 2026-12-23)
        for i in inv:
            if left and i["class"] == item["class"] and equipment_kind(item["class"]) is None and not (i["bp"] or item["bp"] or i["equipped"]) and i["qty"] < size:
                n = min(left, size - i["qty"])
                i["qty"], left = i["qty"] + n, left - n
        if left:
            inv.append({**item, "qty": left, "id": _new_item_id()})
        self.safe.remove(row)
        self.safe_gone = (self.safe_gone + [f"{row['key']}:{pid}"])[-1000:]
        return [wire.reply_line(req_id, {"player": pid, "key": row["key"]})]

    def _v_history(self, req_id, args):
        seq = self.hist_seq
        oldest = max(1, seq - len(self.hist) + 1)
        start = max(oldest, int(args.get("since", 0)) + 1)
        limit = min(1000 if self.version >= (0, 29) else 10 ** 9, int(args.get("limit", 300)))
        rows, last = [], start - 1
        for i in range(start, seq + 1):
            if len(rows) >= limit:
                break
            last = i
            row = self.hist[(i - 1) % HIST_CAP]
            if "player" not in args or row.split(",")[1] == args["player"]:
                rows.append(row)
        return [wire.reply_line(req_id, {"seq": seq, "oldest": oldest, "next": last, "rows": rows})]

    def _v_stats(self, req_id, args):
        who = args.get("who")
        mine = [k for k in self.stats if who is None or k.startswith(who + "|")]
        if args.get("reset") == "1":
            for k in mine:
                self.stats.pop(k)
            return [wire.reply_line(req_id, {"reset": len(mine)})]
        return [wire.reply_line(req_id, {"stats": {k: round(self.stats[k]) for k in mine}, "names": self.names})]

    def _v_tp(self, req_id, args):
        p, err = self._player(req_id, args)
        if err:
            return err
        to, me = [float(v) for v in args["to"].split(":")], int(args["player"])
        if p["dead"]:                        # no body to move
            return [wire.reply_line(req_id, {"player": me, "moved": False})]
        if self.solid and any(pid != me and not o["dead"] and math.dist(o["pos"], to) < 60 for pid, o in self.players.items()):
            return [wire.reply_line(req_id, {"player": me, "moved": False})]
        p["pos"] = to
        return [wire.reply_line(req_id, {"player": me, "moved": True})]

    def _v_notify(self, req_id, args):
        at_place = "r" in args and self.version >= (0, 27)           # an older mod doesn't look at the place
        if at_place and not ("x" in args and "y" in args):
            return [wire.error_line(req_id, "bad_args", "r needs x and y")]
        who = list(self.players) if args.get("player", "all" if at_place else "") == "all" else \
            [int(args["player"])] if args.get("player", "").lstrip("-").isdigit() and int(args["player"]) in self.players else []
        if at_place:                         # flat, living players; the height only counts when it is given
            x, y, r, h = float(args["x"]), float(args["y"]), float(args["r"]), float(args.get("h", 1500))
            spot = {pid: self.players[pid]["pos"] for pid in who if not self.players[pid]["dead"]}
            who = [pid for pid, p in spot.items() if math.dist(p[:2], (x, y)) <= r and ("z" not in args or abs(p[2] - float(args["z"])) <= h)]
        for pid in who:
            self.players[pid]["notes"].append(args.get("text", ""))
        return [wire.reply_line(req_id, {"sent": len(who)})]

    def _v_hurt(self, req_id, args):       # v0.21: hurt player= damage=
        p, err = self._player(req_id, args)
        if err:
            return err
        damage = float(args.get("damage", 0))
        if damage <= 0:
            return [wire.error_line(req_id, "bad_args", "need damage above 0")]
        if p["dead"]:
            return [wire.error_line(req_id, "dead", "no living body")]
        left = p.get("hp", 200.0) - damage
        if left <= 0:
            self.kill_player(int(args["player"]))
        p["hp"] = left if left > 0 else 200.0      # full again for the next body
        return [wire.reply_line(req_id, {"player": int(args["player"]), "health": max(left, 0), "killed": left <= 0})]

    def _v_buff(self, req_id, args):
        p, err = self._player(req_id, args)
        if err:
            return err
        if "add" in args:
            p["buffs"].add(args["add"])
            return [wire.reply_line(req_id, {"added": True})]
        had = args.get("remove") in p["buffs"]
        p["buffs"].discard(args.get("remove"))
        return [wire.reply_line(req_id, {"removed": had})]

    def _v_cheat(self, req_id, args):
        if "as" not in args or "cmd" not in args:
            return [wire.error_line(req_id, "bad_args", "need as and cmd")]
        p = self.players.get(int(args["as"]))
        if p is None:
            return [wire.error_line(req_id, "not_found", f"no online player {args['as']}")]
        p["cmds"].append(args["cmd"])
        if args["cmd"].strip().lower() == "suicide":       # like the game: the player dies by their own hand
            self.kill_player(int(args["as"]), by=int(args["as"]))
        return [wire.reply_line(req_id, {"sent": True})]

    # -- foliage ------------------------------------------------------------------------------

    def _v_clear(self, req_id, args):
        if not all(k in args for k in ("x", "y", "z", "r")) and "r" not in args:
            return [wire.error_line(req_id, "bad_args", "need x y z r")]
        c = (float(args.get("x", 0)), float(args.get("y", 0)), float(args.get("z", 0)))
        r = float(args["r"])
        inside = [f for f in self.foliage if math.dist(f[:3], c) <= r]
        visible = [f for f in inside if f[3]]
        if args.get("dryrun") == "1":
            return [wire.reply_line(req_id, {"found": len(visible)})]
        if args.get("regrow") == "1":
            for f in inside:
                f[3] = True
            return [wire.reply_line(req_id, {"regrown": len(inside) - len(visible), "visible": len(inside)})]
        for f in visible[:1000]:
            f[3] = False
        left = sum(1 for f in inside if f[3])
        return [wire.reply_line(req_id, {"found": len(visible), "removed": len(visible) - left, "remaining": left})]

    # -- cryopods -------------------------------------------------------------------------------

    def _v_cryo(self, req_id, args):
        if "id" not in args or ("player" not in args and "into" not in args):
            return [wire.error_line(req_id, "bad_args", "need id and player or into")]
        d = self.world.get(args["id"])
        if d is None or d["kind"] != "dino":
            return [wire.error_line(req_id, "not_found", f"no dino {args['id']}")]
        wild = int(d.get("team") or 0) < 50000
        if "player" in args:
            p = self.players.get(int(args["player"]))
            if p is None:
                return [wire.error_line(req_id, "not_found", f"no player {args['player']}")]
            if p["dead"] and self.version >= (0, 35):
                return [wire.error_line(req_id, "no_inventory", f"p{args['player']}")]
            inv, label = p["items"], f"p{args['player']}"
        else:
            st = self.world.get(args["into"])
            if st is None:
                return [wire.error_line(req_id, "not_found", f"no structure {args['into']}")]
            inv, label = self._inventory_of(st), args["into"]
            if inv is None:
                return [wire.error_line(req_id, "no_inventory", args["into"])]
        if wild and self.version >= (0, 35):
            return [wire.error_line(req_id, "not_tamed", d["id"])]
        pod = args.get("pod", "/Game/Extinction/CoreBlueprints/Weapons/PrimalItem_WeaponEmptyCryopod.PrimalItem_WeaponEmptyCryopod_C")
        inv.append({"id": _new_item_id(), "name": "", "crafter": "", "crafter_tribe": "", "durability": 2_592_000.0,      # its charge in seconds: 30 days
                    "class": pod.rsplit(".", 1)[-1], "qty": 1, "bp": False, "quality": 0, "rating": 0.0,
                    "stats": [0] * 8, "equipped": False, **({} if wild else {"dino": self._podded(d)})})      # before 0.35 a wild one was lost: an empty pod
        self.world.pop(d["id"])
        return [wire.reply_line(req_id, {"id": d["id"], "target": label, "pod": pod.rsplit(".", 1)[-1]})]

    def _podded(self, d: Dict[str, Any]) -> Dict[str, Any]:
        """In a pod the wait for mating goes on in real time: it is kept in UTC there."""
        wait = self.breed.pop(d["id"], {}).get("next_mating_time", 0.0) - self.now
        return {**d, **self._dino_state(d), **({"mate_utc": time.time() + wait} if wait > 0 else {})}

    def _v_scanner(self, req_id, args):    # v0.20: scanner player= class= traits=Name[tier],..
        p = self.players.get(int(args.get("player", -1)))
        if p is None:
            return [wire.error_line(req_id, "not_found", f"no player {args.get('player')}")]
        traits = [t for t in args.get("traits", "").split(",") if t]
        if not 1 <= len(traits) <= 10:
            return [wire.error_line(req_id, "bad_args", "need 1 to 10 traits")]
        p["items"].append({"id": _new_item_id(), "name": "", "crafter": "", "crafter_tribe": "", "durability": 100.0,
                           "class": "PrimalItem_WeaponGeneScanner_C", "qty": 1, "bp": False, "quality": 0, "rating": 0.0,
                           "stats": [0] * 8, "equipped": False, "species": args["class"], "stored_traits": traits})
        return [wire.reply_line(req_id, {"player": int(args["player"]), "traits": len(traits)})]

    # -- watch ---------------------------------------------------------------------------------

    def _emit(self, actor_id: str, name: str, **extra) -> None:
        sub = self.watch_sub.get(actor_id)
        if sub is not None and name in self.watch_on.get(sub, []):
            self._out.append(wire.event_line(sub, name, {"id": actor_id, **extra}))
        if name == "destroyed":
            self.watch_sub.pop(actor_id, None)

    def _v_watch(self, req_id, args):
        if self.version >= (0, 29) and not any(k in args for k in ("id", "tag", "r")) and ("team" in args or "all" in args):
            on = args.get("on", "").split(",")
            if args.get("kind") != "structure" or not set(on) <= {"damaged", "broken"}:
                return [wire.error_line(req_id, "bad_args", "without a place: structures, on=damaged,broken")]
            key = "all" if "all" in args else args["team"]
            old = self.watch_wide.pop(key, None)
            if old:
                self._drop_watch(old["sub"])
            self.watch_on[req_id], self.watch_every[req_id] = on, min(60.0, max(1.0, float(args.get("every", 5))))
            w = self.watch_wide[key] = {"team": key, "sub": req_id, "n": None, "next": 0.0, "renew": max(60.0, float(args.get("renew", 300)))}
            return [wire.reply_line(req_id, {"sub": req_id, "on": ",".join(on), "ids": [], "pending": True, **({"replaced": old["sub"]} if old else {})}),
                    *self._look_wide(w)]
        if not any(k in args for k in ("id", "tag", "r")):
            return [wire.error_line(req_id, "bad_args", "need id, tag or x y r")]
        kind = "structure" if args.get("kind") == "structure" else "dino"
        try:
            targets = [a for a in self._targets(args) if a["kind"] == kind]
        except KeyError:
            targets = []
        on = args.get("on", "death,destroyed")
        self.watch_on[req_id] = on.split(",")
        self.watch_every[req_id] = min(60.0, max(1.0, float(args.get("every", 5))))
        for a in targets:
            self.watch_sub[a["id"]] = req_id
        return [wire.reply_line(req_id, {"sub": req_id, "on": on, "ids": [a["id"] for a in targets]})]

    def _v_unwatch(self, req_id, args):
        if "sub" not in args:
            return [wire.error_line(req_id, "bad_args", "need sub")]
        self.watch_wide = {k: w for k, w in self.watch_wide.items() if w["sub"] != args["sub"]}
        return [wire.reply_line(req_id, {"sub": args["sub"], "removed": self._drop_watch(args["sub"])})]

    def _drop_watch(self, sub: str) -> int:
        self.watch_on.pop(sub, None)
        self.watch_every.pop(sub, None)
        mine = [k for k, v in self.watch_sub.items() if v == sub]
        for k in mine:
            self.watch_sub.pop(k)
        self.hits = {k: h for k, h in self.hits.items() if k[0] not in mine}
        return len(mine)
