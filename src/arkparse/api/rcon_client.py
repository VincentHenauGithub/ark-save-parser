"""An RCON connection that reads long answers the way ARK sends them.

The `rcon` package looks for the end of a long answer (4096 bytes and up) by sending an empty
packet and waiting for the server's echo. ARK never echoes it, so the package waited until its
timeout, raised, and the answer was gone. For `GetGameLog` that meant losing log lines for good,
because the server hands out each line once.

`ArkRconClient` needs no echo: a packet says how long it is, whatever its size, and after a full
packet it waits a moment for another one with the same id. Pieces that arrive later still are
not lost either: the next `GetGameLog` returns them first.
"""
from __future__ import annotations

import time
from typing import Optional, Tuple

from rcon import source
from rcon.exceptions import WrongPassword
from rcon.source.proto import Packet

HEADER = 4                  # bytes: the length in front of every packet
FULL = 4000                 # a payload shorter than this is the last one of its answer
MORE = 0.25                 # seconds to wait for the next packet after a full one
BIGGEST = 64 * 1024 * 1024  # more than this is not a length: the stream is out of step
AUTH_RESPONSE = 2


class ArkRconClient(source.Client):
    """`rcon.source.Client` with its own reading; `run`, `connect` and `close` work as before."""

    def __init__(self, *args, more: float = MORE, **kwargs):
        super().__init__(*args, **kwargs)
        self.more = more
        self._buffer = bytearray()

    # -- packets ------------------------------------------------------------------------------------
    def _pull(self, size: int, wait: Optional[float]) -> bool:
        """Read until `size` bytes are here; False when they are not within `wait` seconds. What
        did arrive stays in the buffer."""
        end = None if wait is None else time.monotonic() + wait
        normal = self._socket.gettimeout()
        try:
            while len(self._buffer) < size:
                left = None if end is None else end - time.monotonic()
                if left is not None and left <= 0:
                    return False
                self._socket.settimeout(left)
                try:
                    chunk = self._socket.recv(65536)
                except TimeoutError:
                    return False
                if not chunk:
                    raise ConnectionError("The RCON connection was closed")
                self._buffer += chunk
            return True
        finally:
            self._socket.settimeout(normal)

    def _next(self, wait: Optional[float]) -> Optional[Tuple[int, int, bytes]]:
        """(id, type, payload) of the next packet, or None when none starts within `wait` seconds."""
        if not self._pull(HEADER, wait):
            return None
        size = int.from_bytes(self._buffer[:HEADER], "little", signed=True)
        if not 10 <= size <= BIGGEST:
            raise ConnectionError(f"Not an RCON packet (length {size})")
        if not self._pull(HEADER + size, self.timeout):
            raise TimeoutError("The server stopped in the middle of an answer")
        data = bytes(self._buffer[HEADER:HEADER + size])
        del self._buffer[:HEADER + size]
        return (int.from_bytes(data[0:4], "little", signed=True),
                int.from_bytes(data[4:8], "little", signed=True), data[8:-2])

    # -- the client's calls -------------------------------------------------------------------------
    def login(self, passwd: str, *, encoding: str = "utf-8") -> bool:
        self.send(Packet.make_login(passwd, encoding=encoding))
        while True:
            got = self._next(self.timeout)
            if got is None:
                raise TimeoutError("No answer to the RCON login")
            if got[1] == AUTH_RESPONSE:
                if got[0] == -1:
                    raise WrongPassword()
                return True

    def run(self, command: str, *args: str, encoding: str = "utf-8", enforce_id: bool = True,
            raise_unexpected_terminator: bool = False) -> str:
        """Run a command and return its whole answer."""
        request = Packet.make_command(command, *args, encoding=encoding)
        self.send(request)
        late = []                                      # the rest of an earlier answer
        while True:
            got = self._next(self.timeout)
            if got is None:
                raise TimeoutError(f"No answer to {command.split(' ', 1)[0]}")
            if got[0] == request.id or not enforce_id:
                break
            late.append(got[2])
        parts = [got[2]]
        while len(parts[-1]) >= FULL:
            got = self._next(self.more)
            if got is None:
                break
            parts.append(got[2])
        if late and command.strip().lower() == "getgamelog":
            parts = late + parts
        return b"".join(parts).decode(encoding, errors="replace")
