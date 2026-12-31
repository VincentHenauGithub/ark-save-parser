"""ArkparseBridge wire format, protocol version 1.

Requests are console lines::

    ScriptCommand AB <id> <verb> key=value key=value ...

`<id>` is ``<session>.<n>``: a random session tag per client plus a counter. The very same line again
within two minutes is a resend: the mod (0.24 and later, ``"once"`` in hello) gives the first answer
again and does nothing. Older mods run it again.
Values are percent-encoded: space, ``=``, ``%``, ``"``, control and non-ASCII characters.

Replies and events are lines in the reply channel (game log or chat)::

    [AB] <id> ok {json}
    [AB] <id> err <code> <message>
    [AB] <id> part <i>/<n> <text>          # a long reply in pieces; joined, it is "ok {json}"
    [AB] ev <sub> <event> {json}

A command that doesn't fit one line has to be sent as several; there is no other way in.
Every command, answer and event: ``asyncapi.md`` next to this file.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple
from urllib.parse import quote, unquote

PROTOCOL = 1
PREFIX = "AB"
REPLY_TAG = "[AB]"
MAX_LINE = 466          # characters per request: at ~500 over RCON a Nitrado server drops the connection without an
                        # answer, so 480 with "ScriptCommand " in front (the console itself takes more)
_SAFE = '!#$&()*+,-./0123456789:;<>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_`abcdefghijklmnopqrstuvwxyz{}~'   # not '|': the console splits commands on it (PIE 2026-12-12)

# Every code of an ``err`` line of the bridge; asyncapi.yaml says what each means. A newer mod may have more.
ERROR_CODES = ("unknown_verb", "bad_args", "bad_class", "not_found", "unsupported", "disabled", "denied", "limit", "dead",
               "no_inventory", "spawn_failed", "exists", "expired", "short", "no_bag", "no_item", "bad_amount", "spoils",
               "kept", "taken", "no_key", "full", "refused", "too_many", "none_marked", "with_you", "no_table", "incomplete", "not_tamed", "empty_pod", "no_data", "no_set")


class WireError(ValueError):
    pass


def enc(value: Any) -> str:
    """Percent-encode one value for a console line."""
    if isinstance(value, bool):
        value = "1" if value else "0"
    return quote(str(value), safe=_SAFE)


def dec(value: str) -> str:
    return unquote(value)


def request(command: str, req_id: str, verb: str, args: Optional[Mapping[str, Any]] = None,
            prefix: str = PREFIX) -> str:
    """One request line, e.g. ``ScriptCommand AB k3f9.12 spawn kind=dino bp=...``
    (`command` empty: without the console command; the transport adds it)."""
    if not re.fullmatch(r"[a-z][a-z0-9_]*", verb):
        raise WireError(f"Bad verb {verb!r}")
    parts = ([command] if command else []) + [prefix, req_id, verb]
    for k, v in (args or {}).items():
        if v is None:
            continue
        if not re.fullmatch(r"[a-z][a-z0-9_]*", k):
            raise WireError(f"Bad argument name {k!r}")
        parts.append(f"{k}={enc(v)}")
    line = " ".join(parts)
    if len(line) > MAX_LINE:
        raise WireError(f"Request is {len(line)} characters; the limit is {MAX_LINE}. "
                        f"Send it as several commands.")
    return line


def parse_request(line: str, prefix: str = PREFIX) -> Tuple[str, str, Dict[str, str]]:
    """Inverse of `request` without the console command: ``AB id verb k=v...`` ->
    (id, verb, args). Used by tests and the fake mod."""
    words = line.split()
    if words and words[0] != prefix:
        words = words[1:]  # drop ScriptCommand / GameCommand
    if len(words) < 3 or words[0] != prefix:
        raise WireError(f"Not an ArkparseBridge request: {line!r}")
    args = {}
    for w in words[3:]:
        k, sep, v = w.partition("=")
        if not sep:
            raise WireError(f"Argument without '=': {w!r}")
        args[k] = dec(v)
    return words[1], words[2], args


# --- replies and events -----------------------------------------------------------------

@dataclass
class Reply:
    req_id: str
    kind: str                      # ok | err | part
    data: Any = None               # ok: parsed JSON; part: text
    code: Optional[str] = None     # err
    message: str = ""              # err
    index: Tuple[int, int] = (1, 1)  # part


@dataclass
class Event:
    sub: str
    name: str
    data: Dict[str, Any] = field(default_factory=dict)


# A mod's own line starts with its tag; only the log's timestamp may stand before it. Player chat is in the same
# log as "<platform name> (<survivor>): <text>", so a tag further on is something a player typed: never the mod.
_TAG = re.compile(r"^\s*(?:\d{4}[.-]\d\d[.-]\d\d[_ T]\d\d[.:]\d\d[.:]\d\d(?:\.\d+)?:?\s+)?\[([A-Z]{2})\]\s+(?=\S)")
_BODY = re.compile(r"(\S+)\s+(\S+)\s?(.*)$")
# ... and a player may be *called* "[SH] ev * order {..": the chat's own " (<survivor>): " soon after the start gives it away
_NAMED = re.compile(r"\[[A-Z]{2}\]\s+ev\s.{0,64}\s\(.{0,64}?\):\s")


def tag_of(line: str) -> Optional[str]:
    """The tag ("AB", "SH") of the mod that wrote this log line; None for every other line, chat with a tag in it included."""
    m = _TAG.match(line)
    if not m or _NAMED.match(line, m.start(1) - 1):
        return None
    return m.group(1)


def _json(text: str) -> Any:
    text = text.strip()
    if not text:
        return {}
    try:
        return json.loads(text, strict=False)      # the mod escapes line breaks and tabs, but a name may hold any other control character
    except json.JSONDecodeError as e:
        raise WireError(f"Bad JSON in reply: {text[:80]!r}") from e


def _int(text: Any) -> int:
    try:
        return int(text)
    except ValueError as e:
        raise WireError(f"Bad number in reply: {str(text)[:20]!r}") from e


def parse_line(line: str, prefix: str = PREFIX) -> Optional[Any]:
    """A Reply, an Event, or None for lines that aren't ArkparseBridge output.

    The tag stands at the start, or right behind the log's timestamp (`tag_of`): anywhere
    else a player may have typed it. Raises WireError for a mod line that can't be read."""
    if tag_of(line) != prefix:
        return None
    m = _BODY.match(line, _TAG.match(line).end())
    if not m:
        return None
    first, kind, rest = m.groups()
    if first == "ev":            # [AB] ev <sub> <event> {json}
        name, _, body = rest.partition(" ")
        return Event(sub=kind, name=name, data=_json(body))
    if kind == "ok":
        return Reply(first, "ok", _json(rest))
    if kind == "err":
        code, _, msg = rest.partition(" ")
        return Reply(first, "err", code=code or "failed", message=msg)
    if kind == "part":
        idx, _, text = rest.partition(" ")
        i, _, n = idx.partition("/")
        return Reply(first, "part", text, index=(_int(i), _int(n)))
    return None


def join_parts(parts: Iterable[Reply], prefix: str = PREFIX) -> Reply:
    """Rebuild the reply a list of ``part`` lines carried (in any order)."""
    parts = sorted(parts, key=lambda p: p.index[0])
    if not parts:
        raise WireError("No parts")
    n = parts[0].index[1]
    if [p.index[0] for p in parts] != list(range(1, n + 1)):
        raise WireError(f"Missing parts: have {[p.index[0] for p in parts]} of {n}")
    joined = parse_line(f"[{prefix}] {parts[0].req_id} " + "".join(p.data for p in parts), prefix)
    if not isinstance(joined, Reply) or joined.kind not in ("ok", "err"):
        raise WireError("Joined parts don't form a reply")
    return joined


def reply_line(req_id: str, data: Any, prefix: str = PREFIX) -> str:
    """An ``ok`` line (for tests and the fake mod)."""
    return f"[{prefix}] {req_id} ok {json.dumps(data, separators=(',', ':'))}"


def error_line(req_id: str, code: str, message: str = "", prefix: str = PREFIX) -> str:
    return f"[{prefix}] {req_id} err {code} {message}".rstrip()


def event_line(sub: str, name: str, data: Mapping[str, Any], prefix: str = PREFIX) -> str:
    return f"[{prefix}] ev {sub} {name} {json.dumps(dict(data), separators=(',', ':'))}"
