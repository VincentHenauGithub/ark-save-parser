"""ArkRconClient against a server that answers the way ARK does: long answers in one big packet or in
several, and never an echo for an empty packet."""
import socket
import struct
import threading
import time

import pytest

from arkparse.api.rcon_client import ArkRconClient


def packet(rid, kind, payload: bytes) -> bytes:
    body = struct.pack("<ii", rid, kind) + payload + b"\x00\x00"
    return struct.pack("<i", len(body)) + body


class ArkServer:
    """`answers` maps a command to a list of (delay, payload) packets. Empty packets get no answer."""

    def __init__(self, answers, password="pw"):
        self.answers, self.password = answers, password
        self.commands, self.logins = [], 0
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._talk, args=(conn,), daemon=True).start()

    def _talk(self, conn):
        def take(n):
            data = b""
            while len(data) < n:
                chunk = conn.recv(n - len(data))
                if not chunk:
                    raise ConnectionError
                data += chunk
            return data
        try:
            while True:
                size = struct.unpack("<i", take(4))[0]
                data = take(size)
                rid, kind = struct.unpack("<ii", data[:8])
                text = data[8:-2].decode()
                if kind == 3:
                    self.logins += 1
                    conn.sendall(packet(rid if text == self.password else -1, 2, b""))
                elif kind == 2:
                    self.commands.append(text)
                    for delay, payload in self.answers.get(text, [(0, b"ok " + text.encode())]):
                        time.sleep(delay)
                        conn.sendall(packet(rid, 0, payload))
        except OSError:
            pass

    def close(self):
        self.sock.close()


LINES = "\n".join(f"2026.12.19_11.00.{i % 60:02d}: [AB] x.{i} ok " + "é" * 300 for i in range(40)).encode()


def ask(answers, *commands, **kw):
    server = ArkServer(answers)
    try:
        with ArkRconClient("127.0.0.1", server.port, passwd="pw", timeout=2, **kw) as client:
            return [client.run(c) for c in commands], server
    finally:
        server.close()


def test_a_long_answer_in_one_packet_arrives_at_once():
    assert len(LINES) > 20_000
    t = time.monotonic()
    (log, after), server = ask({"getgamelog": [(0, LINES)]}, "getgamelog", "listplayers", more=0.1)
    assert log == LINES.decode() and after == "ok listplayers"
    assert time.monotonic() - t < 1.0 and server.logins == 1          # no timeout, no new connection


def test_a_long_answer_in_several_packets_is_joined_also_inside_a_character():
    pieces = [(0.0 if i == 0 else 0.05, LINES[i:i + 4096]) for i in range(0, len(LINES), 4096)]
    (log, after), server = ask({"getgamelog": pieces}, "getgamelog", "listplayers")
    assert log == LINES.decode() and after == "ok listplayers"
    assert server.logins == 1


def test_a_piece_that_comes_late_is_given_with_the_next_log_read():
    pieces = [(0, LINES[:4096]), (0.6, LINES[4096:4500])]
    server = ArkServer({"getgamelog": pieces, "again": [(0, b"")]})
    try:
        with ArkRconClient("127.0.0.1", server.port, passwd="pw", timeout=2, more=0.1) as client:
            first = client.run("getgamelog")
            server.answers["getgamelog"] = [(0, b"new line")]
            second = client.run("getgamelog")                         # sent while the piece is still on its way
            assert first.encode("utf-8", "ignore").startswith(LINES[:4000])
            assert second.endswith("new line") and len(second) > 100
    finally:
        server.close()


def test_the_rest_of_an_earlier_answer_never_ends_up_in_another_command():
    (first, players), _ = ask({"getgamelog": [(0, LINES[:4096]), (0.4, b"rest")]}, "getgamelog", "listplayers", more=0.1)
    assert players == "ok listplayers"


def test_wrong_password_and_silence_raise():
    from rcon.exceptions import WrongPassword
    server = ArkServer({"quiet": []})
    try:
        with pytest.raises(WrongPassword):
            ArkRconClient("127.0.0.1", server.port, passwd="nope", timeout=1).connect(login=True)
        with ArkRconClient("127.0.0.1", server.port, passwd="pw", timeout=0.3) as client:
            with pytest.raises(TimeoutError):
                client.run("quiet")
    finally:
        server.close()


def test_the_rcon_package_alone_loses_long_answers():
    """Why this class exists: kept as a test, so an rcon update that fixes it shows up."""
    from rcon import source
    server = ArkServer({"getgamelog": [(0, LINES)]})
    try:
        with source.Client("127.0.0.1", server.port, passwd="pw", timeout=0.5) as client:
            with pytest.raises(OSError):
                client.run("getgamelog")
    finally:
        server.close()


def test_rcon_api_hands_out_every_line_of_a_long_log():
    from arkparse.api.rcon_api import RconApi
    server = ArkServer({"getgamelog": [(0, LINES)]})
    try:
        api = RconApi("127.0.0.1", server.port, "pw")
        handle = api.subscribe()
        assert len(api.get_new_entries(handle)) == 40
    finally:
        server.close()
