"""Why a dedicated server is (not) up, read from its ShooterGame.log.

:func:`diagnose` looks at the tail of the log for the last start and reports one of:

* ``running``: the start finished ("Full Startup") and nothing fatal came after it.
* ``starting``: the start has not finished yet.
* ``failed``: the server shut itself down or crashed; ``reason`` says how.
* ``unknown``: the log holds no start at all.

Log times are UTC. ``last_line_at`` is the time of the newest stamped line; a log that
stopped long ago while the host says "started" points at a server that is not running.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from typing import List, Optional

_STAMP = re.compile(r"^\[(\d{4})\.(\d{2})\.(\d{2})-(\d{2})\.(\d{2})\.(\d{2}):(\d{3})\]")

# (needle, reason template). The first match after the last start wins; {line} is the
# matched line without its time stamp.
FATAL_SIGNATURES = [
    ("Handshake verify mods failed",
     "Mod check failed: the server could not verify its mods with CurseForge and shut down. {detail}"),
    ("Ran out of memory", "The server ran out of memory and crashed."),
    ("Fatal error", "The server crashed: {line}"),
    ("Unhandled Exception", "The server crashed: {line}"),
    ("Shutting down:", "The server shut down: {line}"),
]
_DETAILS = [
    ("Error querying server mods", "{line}"),
    ("Failed to download mod", "{line}"),
    ("Mod not found", "{line}"),
]


@dataclass
class ServerLogDiagnosis:
    state: str                          # running | starting | failed | unknown
    reason: str = ""
    last_line_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    map: str = ""
    mods: str = ""

    def to_dict(self) -> dict:
        d = asdict(self)
        for k in ("last_line_at", "started_at"):
            d[k] = d[k].timestamp() if d[k] else None
        return d


def _stamp(line: str) -> Optional[datetime]:
    m = _STAMP.match(line)
    if not m:
        return None
    y, mo, d, h, mi, s, ms = (int(x) for x in m.groups())
    return datetime(y, mo, d, h, mi, s, ms * 1000, tzinfo=timezone.utc)


def _strip(line: str) -> str:
    return re.sub(r"^(\[[^\]]*\])+", "", line).strip()


def diagnose(text: str) -> ServerLogDiagnosis:
    lines: List[str] = text.splitlines()
    last_at = None
    for line in reversed(lines):
        last_at = _stamp(line)
        if last_at:
            break

    # The log starts over on every launch, but a tail may hold only part of it.
    start = 0
    for i, line in enumerate(lines):
        if "LogInit: Command Line:" in line or "Log file open" in line:
            start = i
    run = lines[start:]

    started_at = None
    map_name = mods = ""
    for line in run:
        if "Full Startup" in line and started_at is None:
            started_at = _stamp(line)
        if "Commandline:" in line and not map_name:
            cmd = line.split("Commandline:", 1)[1].strip()
            map_name = cmd.split("?", 1)[0]
            m = re.search(r"-mods=([^\s]+)", cmd, re.IGNORECASE)
            mods = m.group(1) if m else ""

    detail = ""
    for line in run:
        for needle, template in _DETAILS:
            if needle in line:
                detail = template.format(line=_strip(line))
    for line in run:
        for needle, template in FATAL_SIGNATURES:
            if needle in line:
                reason = template.format(line=_strip(line)[:200], detail=detail).strip()
                return ServerLogDiagnosis("failed", reason, last_at, started_at, map_name, mods)

    if started_at is not None:
        return ServerLogDiagnosis("running", "", last_at, started_at, map_name, mods)
    if any(_stamp(l) for l in run):
        return ServerLogDiagnosis("starting", "The server is still starting.", last_at, None, map_name, mods)
    return ServerLogDiagnosis("unknown", "", last_at, None, map_name, mods)
