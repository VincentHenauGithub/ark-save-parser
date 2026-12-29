"""Replacing the server's save in steps, over a real (small) FTP server on this PC."""
import ftplib
import socket
import threading
from datetime import datetime, timezone

import pytest

from arkparse.enums import ArkMap
from arkparse.ftp.ark_ftp_client import ArkFtpClient

FOLDER = "/arksa/ShooterGame/Saved/SavedArks/Ragnarok_WP"
SAVE = "Ragnarok_WP.ark"
CURRENT, NEW, BEFORE = ArkFtpClient.CURRENT, ArkFtpClient.NEW, ArkFtpClient.BEFORE


class SmallFtp(threading.Thread):
    """One folder, the commands the client uses, one connection after another."""

    def __init__(self):
        super().__init__(daemon=True)
        self.files, self.cwd = {}, "/"
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        self.line = None

    def run(self):
        while True:
            try:
                self.line, _ = self.listener.accept()
            except OSError:
                return
            try:
                self.talk(self.line)
            except OSError:
                pass

    def talk(self, line):
        say = lambda text: line.sendall((text + "\r\n").encode())
        reader, binary, passive, source = line.makefile("rb"), False, None, None
        say("220 hello")
        while raw := reader.readline():
            word, _, rest = raw.decode().strip().partition(" ")
            if word == "TYPE":
                binary = rest == "I"
                say("200 ok")
            elif word == "CWD":
                self.cwd = rest if rest.startswith("/") else f"{self.cwd.rstrip('/')}/{rest}"
                say("250 ok" if FOLDER.startswith(self.cwd) else "550 no such folder")
            elif word == "PWD":
                say(f'257 "{self.cwd}"')
            elif word == "EPSV" or word == "PASV":
                passive = socket.create_server(("127.0.0.1", 0))
                port = passive.getsockname()[1]
                say(f"227 ok (127,0,0,1,{port // 256},{port % 256})" if word == "PASV" else f"229 ok (|||{port}|)")
            elif word in ("NLST", "RETR", "STOR"):
                if word == "RETR" and rest not in self.files:
                    say("550 no such file")
                    continue
                say("150 here it comes")
                data, _ = passive.accept()
                if word == "STOR":
                    got = b""
                    while chunk := data.recv(65536):
                        got += chunk
                    self.files[rest] = (got, datetime(2026, 12, 25, 1, 2, 3))
                else:
                    data.sendall("".join(f"{n}\r\n" for n in self.files).encode() if word == "NLST" else self.files[rest][0])
                data.close()
                passive.close()
                say("226 done")
            elif word in ("SIZE", "MDTM", "DELE", "RNFR") and rest not in self.files:
                say("550 no such file")
            elif word == "SIZE":
                say(f"213 {len(self.files[rest][0])}" if binary else "550 SIZE not allowed in ASCII mode")
            elif word == "MDTM":
                say(f"213 {self.files[rest][1]:%Y%m%d%H%M%S}")
            elif word == "DELE":
                del self.files[rest]
                say("250 gone")
            elif word == "RNFR":
                source = rest
                say("350 to what")
            elif word == "RNTO":
                self.files[rest] = self.files.pop(source)
                say("250 renamed")
            elif word == "QUIT":
                say("221 bye")
                return
            else:
                say("331 more" if word == "USER" else "230 ok")


@pytest.fixture
def server():
    server = SmallFtp()
    server.start()
    yield server
    server.listener.close()


@pytest.fixture
def client(server):
    client = ArkFtpClient("127.0.0.1", server.port, "someone", "secret")
    client.set_map(ArkMap.RAGNAROK)
    yield client
    client.close()


def test_a_save_goes_up_beside_the_old_one_and_they_trade_places(server, client):
    old, new = bytes(range(256)) * 300, b"\r\n\x00new" * 40_000
    server.files = {SAVE: (old, datetime(2026, 12, 25, 0, 30)), "someone.arkprofile": (b"x", datetime(2026, 12, 1))}
    there = client.save_files(ArkMap.RAGNAROK)
    assert list(there) == [CURRENT] and there[CURRENT].size == len(old)
    assert there[CURRENT].last_modified == datetime(2026, 12, 25, 0, 30, tzinfo=timezone.utc)

    client.upload_new_save(new)
    assert client.download_beside_save(CURRENT) == old and client.download_beside_save(NEW) == new
    assert [f.name for f in client.check_save_file()] == [SAVE]         # what is beside it is no save to anybody else

    client.rename_beside_save(CURRENT, BEFORE)
    assert set(client.save_files()) == {NEW, BEFORE} and client.check_save_file() == []
    client.rename_beside_save(NEW, CURRENT)
    there = client.save_files()
    assert set(there) == {CURRENT, BEFORE} and there[CURRENT].size == len(new)
    assert client.download_save_file() == new and client.download_beside_save(BEFORE) == old
    client.remove_beside_save(BEFORE)
    assert set(server.files) == {SAVE, "someone.arkprofile"}


def test_the_save_itself_is_not_removed_by_mistake(server, client):
    server.files = {SAVE: (b"save", datetime(2026, 12, 25))}
    with pytest.raises(ValueError):
        client.remove_beside_save(CURRENT)
    with pytest.raises(ValueError):
        client.rename_beside_save(".gz", CURRENT)
    with pytest.raises(ftplib.error_perm):
        client.rename_beside_save(NEW, BEFORE)
    assert client.save_files()[CURRENT].size == 4


def test_a_line_that_dropped_can_still_be_closed(server, client):
    client.save_files()
    server.line.shutdown(socket.SHUT_RDWR)
    client.close()
    assert not client.connected
