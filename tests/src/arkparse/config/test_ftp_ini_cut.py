"""Replacing a config file over a line that breaks: the server keeps a whole file, or gets it back. The FTP server here is made up."""
import ftplib

import pytest

from arkparse.ftp.ark_ftp_client import INI, ArkFtpClient, IniNotWhole, IniShrunk

GUS = INI.GAME_USER_SETTINGS
OLD = (b"[ServerSettings]\r\nServerPassword=old\r\nXPMultiplier=3\r\n" + b"\r\n".join(b"Key%d=1" % i for i in range(200))
       + b"\r\n[SessionSettings]\r\nSessionName=x\r\n")
NEW = OLD.replace(b"=old", b"=new")


class Line:
    """ftplib.FTP as far as it is used. ``breaks``: at which command the line goes, ``half`` of an upload stays."""

    def __init__(self, files, rename=True, beside=True):
        self.files, self.rename_ok, self.beside, self.breaks, self.n, self.half, self.cmds = files, rename, beside, None, 0, True, []

    def _tick(self, what):
        self.n += 1
        self.cmds.append(what)
        if self.breaks is not None and self.n >= self.breaks:
            raise ConnectionResetError("line gone")

    def cwd(self, _):
        pass

    def sendcmd(self, _):
        return "213 20261225080000"

    def storbinary(self, cmd, f):
        name, data = cmd.split(" ", 1)[1], f.read()
        if name != GUS and not self.beside:
            raise ftplib.error_perm("553 not that name")
        try:
            self._tick("stor " + name)
        except ConnectionResetError:
            if self.half and self.n == self.breaks:
                self.files[name] = data[:len(data) // 3]
            raise
        self.files[name] = data

    def retrbinary(self, cmd, take, **_):
        name = cmd.split(" ", 1)[1]
        self._tick("retr " + name)
        if name not in self.files:
            raise ftplib.error_perm("550 not there")
        take(self.files[name])

    def rename(self, a, b):
        self._tick("rename")
        if not self.rename_ok:
            raise ftplib.error_perm("550 exists")
        self.files[b] = self.files.pop(a)

    def delete(self, name):
        self._tick("delete")
        self.files.pop(name, None)

    def close(self):
        pass


def client(files, keep=None, **how):
    c = object.__new__(ArkFtpClient)
    c.ftp, c.connected, c.keep_ini_in = Line(files, **how), False, keep
    return c


HOSTS = [{}, {"rename": False}, {"beside": False}]


@pytest.mark.parametrize("how", HOSTS)
def test_the_file_is_replaced_and_nothing_is_left_beside_it(how, tmp_path):
    files = {GUS: OLD}
    c = client(files, tmp_path, **how)
    assert c.change_ini_setting("ServerPassword", "new", GUS)
    assert files == {GUS: NEW} and not c.ini_in_doubt(GUS)
    assert not c.change_ini_setting("ServerPassword", "new", GUS)
    assert b"old" not in b"".join(p.read_bytes() for p in tmp_path.iterdir())       # no password is left lying about


@pytest.mark.parametrize("how", HOSTS)
@pytest.mark.parametrize("half", [True, False])
def test_a_line_that_breaks_anywhere_never_loses_the_settings(how, half, tmp_path):
    doubts = 0
    for breaks in range(1, 12):
        files, keep = {GUS: OLD}, tmp_path / str(breaks)
        c = client(files, keep, **how)
        c.ftp.breaks, c.ftp.half = breaks, half
        try:
            c.change_ini_setting("ServerPassword", "new", GUS)
        except ConnectionResetError:
            pass
        else:
            break
        again = client(files, keep, **how)                          # also when the program was started again
        whole = files.get(GUS) in (OLD, NEW)
        assert whole or again.ini_in_doubt(GUS), breaks
        doubts += not whole
        if breaks % 2:                                              # either go on with the change, or only put it right
            again.mend_ini(GUS)
            assert files[GUS] in (OLD, NEW)
        client(files, keep, **how).change_ini_setting("ServerPassword", "other", GUS)
        assert files[GUS] == OLD.replace(b"=old", b"=other") and not again.ini_in_doubt(GUS), breaks
    assert breaks > 3 and (doubts > 0) == (bool(how) and half)      # with a swap by name the file is never cut


def test_without_a_folder_it_is_put_back_at_once():
    files = {GUS: OLD}
    c = client(files, rename=False)
    put, first = c.write_file_contents, [1]

    def cut(name, data):
        if name == GUS and first:
            first.pop()
            files[name] = data[:50]
            raise ConnectionResetError
        put(name, data)
    c.write_file_contents = cut
    with pytest.raises(ConnectionResetError):
        c.change_ini_setting("ServerPassword", "new", GUS)
    assert files[GUS] == OLD


@pytest.mark.parametrize("there", [b"", b"[Serv", b"[SessionSettings]\r\nSessionName=x\r\n" * 100])
def test_a_file_that_is_clearly_cut_is_not_gone_on_with(there, tmp_path):
    files = {GUS: OLD}
    client(files, tmp_path).change_ini_setting("ServerPassword", "new", GUS)
    c = client(files, tmp_path)
    c._keep_ini(GUS, OLD, NEW)
    files[GUS] = there
    if NEW.startswith(there):
        c._forget_ini(GUS)                                          # else it is ours, and put right
    with pytest.raises(IniNotWhole) as e:
        c.change_ini_setting("ServerPassword", "old", GUS)
    assert c.ini_in_doubt(GUS) == (not NEW.startswith(there))       # the good copy isn't thrown away
    assert files == {GUS: there} and "=" not in str(e.value)


SHORT = b"[ServerSettings]\r\nServerPassword=old\r\n"


@pytest.mark.parametrize("doubt", [False, True])
def test_a_file_somebody_made_much_shorter_is_no_broken_upload(tmp_path, doubt):
    """The settings deploy, Nitrado's panel or a reset may have done that: it isn't touched, and it is told apart from a cut one."""
    files = {GUS: OLD}
    c = client(files, tmp_path)
    c.change_ini_setting("ServerPassword", "new", GUS)
    if doubt:
        c._keep_ini(GUS, OLD, NEW)                                  # ours broke off, and then somebody wrote this one
    files[GUS] = SHORT
    with pytest.raises(IniShrunk) as e:
        client(files, tmp_path).change_ini_setting("ServerPassword", "x", GUS)
    assert files == {GUS: SHORT} and not c.ini_in_doubt(GUS)
    c.accept_ini_size(GUS, e.value.size)
    assert client(files, tmp_path).change_ini_setting("ServerPassword", "new", GUS) and files[GUS] == SHORT.replace(b"=old", b"=new")


def test_what_somebody_else_wrote_meanwhile_is_kept(tmp_path):
    files = {GUS: OLD}
    c = client(files, tmp_path, rename=False)
    c._keep_ini(GUS, OLD, NEW)
    files[GUS] = OLD.replace(b"XPMultiplier=3", b"XPMultiplier=9")
    client(files, tmp_path).change_ini_setting("ServerPassword", "new", GUS)
    assert files[GUS] == NEW.replace(b"XPMultiplier=3", b"XPMultiplier=9")


def test_no_room_on_the_server_leaves_the_old_file(tmp_path):
    files = {GUS: OLD}
    c = client(files, tmp_path)
    c.write_file_contents = lambda name, data: (_ for _ in ()).throw(ftplib.error_perm("552 no room"))
    with pytest.raises(ftplib.error_perm):
        c.change_ini_setting("ServerPassword", "new", GUS)
    assert files == {GUS: OLD} and not c.ini_in_doubt(GUS)


def test_a_file_that_is_gone_counts_as_cut(tmp_path):
    files = {INI.GAME: b"x"}
    with pytest.raises(IniNotWhole, match="gone"):
        client(files, tmp_path).change_ini_setting("ServerPassword", "x", GUS)


def test_a_host_that_drops_the_old_name_and_then_the_line(tmp_path):
    files = {GUS: OLD}
    c = client(files, tmp_path)

    def rename(a, b):
        files.pop(b)
        raise ConnectionResetError
    c.ftp.rename = rename
    with pytest.raises(ConnectionResetError):
        c.change_ini_setting("ServerPassword", "new", GUS)
    assert GUS not in files and c.ini_in_doubt(GUS)
    client(files, tmp_path).change_ini_setting("ServerPassword", "other", GUS)
    assert files[GUS] == OLD.replace(b"=old", b"=other") and not c.ini_in_doubt(GUS)


def test_whoever_writes_a_file_leaves_the_note_and_its_size(tmp_path):
    """The settings page sends whole files with write_ini; the restart manager comes by before that is finished."""
    more = OLD + b"[Mod]\r\n" + b"Fill=1\r\n" * 300
    files = {GUS: more}
    page = client(files, tmp_path, rename=False)
    put = page.write_file_contents

    def cut(name, data):
        if name == GUS:
            files[name] = data[:int(len(data) * 0.7)]
            raise ConnectionResetError
        put(name, data)
    page.write_file_contents = cut
    with pytest.raises(ConnectionResetError):
        page.write_ini(GUS, more.replace(b"XPMultiplier=3", b"XPMultiplier=4"))
    client(files, tmp_path, rename=False).change_ini_setting("ServerPassword", "new", GUS)
    assert files[GUS] == more.replace(b"=old", b"=new")                # nothing of it is lost
    client(files, tmp_path).write_ini(GUS, SHORT)
    assert client(files, tmp_path).change_ini_setting("ServerPassword", "x", GUS)       # made shorter by ourselves: no alarm


@pytest.mark.parametrize("how", [{"rename": False}, {"beside": False}])
def test_a_second_try_that_breaks_too_still_knows_the_piece(how, tmp_path):
    """The piece on the server is the beginning of the first text, not of the second one."""
    for breaks in range(1, 14):
        files, keep = {GUS: OLD}, tmp_path / str(breaks)
        first = client(files, keep, **how)
        first._keep_ini(GUS, OLD, NEW)
        files[GUS] = NEW[:900]
        again = client(files, keep, **how)
        again.ftp.breaks = breaks
        again.ftp.half = False
        try:
            again.change_ini_setting("ServerPassword", "third", GUS)
        except ConnectionResetError:
            pass
        client(files, keep, **how).change_ini_setting("ServerPassword", "last", GUS)
        assert files[GUS] == OLD.replace(b"=old", b"=last"), breaks


@pytest.mark.parametrize("there", [OLD.decode().encode("utf-16"), OLD.replace(b"[ServerSettings]", b"[serversettings]"),
                                   OLD.replace(b"[ServerSettings]", b"[ ServerSettings ]")])
def test_a_file_written_in_another_way_is_no_cut_one(there, tmp_path):
    files = {GUS: there}
    assert client(files, tmp_path).change_ini_setting("XPMultiplier", "8", GUS)
    assert len(files[GUS]) > len(there) / 2 - 10


def test_a_rename_that_says_done_and_did_nothing_leaves_no_doubt(tmp_path, monkeypatch):
    files = {GUS: OLD}
    monkeypatch.setattr(Line, "rename", lambda self, a, b: None)
    c = client(files, tmp_path)
    with pytest.raises(OSError, match="not as it was sent"):
        c.change_ini_setting("ServerPassword", "new", GUS)
    assert files[GUS] == OLD and not c.ini_in_doubt(GUS) and not list(tmp_path.glob(GUS + "*"))


@pytest.mark.parametrize("full", [".sent.part", ".before.part"])
def test_no_room_for_the_note_leaves_the_file_alone_and_no_doubt(tmp_path, monkeypatch, full):
    import pathlib
    files, write = {GUS: OLD}, pathlib.Path.write_bytes

    def no_room(self, data):
        if self.name.endswith(full):
            write(self, data[:9])
            raise OSError(28, "No space left")
        return write(self, data)
    monkeypatch.setattr(pathlib.Path, "write_bytes", no_room)
    c = client(files, tmp_path, rename=False)
    with pytest.raises(OSError, match="No space"):
        c.change_ini_setting("ServerPassword", "new", GUS)
    assert files[GUS] == OLD and not c.ini_in_doubt(GUS) and not list(tmp_path.glob(GUS + "*"))
