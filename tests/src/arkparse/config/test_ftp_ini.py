"""ArkFtpClient.change_ini_setting on top of IniDocument (no network: read_ini/write_ini are replaced)."""
from arkparse.ftp.ark_ftp_client import INI, ArkFtpClient


class FakeFtp(ArkFtpClient):
    def __init__(self, files):  # noqa: D401 - no FTP connection
        self.files = dict(files)
        self.writes = []
        self.connected = False

    def read_ini(self, file_name):
        return self.files[file_name], None

    def write_ini(self, file_name, contents):
        self.writes.append(file_name)
        self.files[file_name] = contents


GUS = (b"\xef\xbb\xbf[ServerSettings]\r\nServerAdminPassword=adm\r\nServerPassword=old\r\nXPMultiplier=2\r\n"
       b"[Beacon]\r\nManagedKeys=(Section=\"ServerSettings\",Keys=\"ServerPassword,XPMultiplier\")\r\n")


def test_change_sets_exact_key_and_keeps_bytes():
    f = FakeFtp({INI.GAME_USER_SETTINGS: GUS})
    assert f.change_ini_setting("ServerPassword", "new", INI.GAME_USER_SETTINGS)
    assert f.files[INI.GAME_USER_SETTINGS] == GUS.replace(b"ServerPassword=old", b"ServerPassword=new")


def test_unchanged_value_is_not_uploaded():
    f = FakeFtp({INI.GAME_USER_SETTINGS: GUS})
    assert not f.change_ini_setting("serverpassword", "old", INI.GAME_USER_SETTINGS)
    assert f.writes == []


def test_new_key_goes_to_the_default_section():
    f = FakeFtp({INI.GAME: b"[/script/shootergame.shootergamemode]\nbAllowFlyerSpeedLeveling=True\n"})
    assert f.change_ini_setting("MaxTamedDinos", "5000", INI.GAME)
    assert f.files[INI.GAME].endswith(b"bAllowFlyerSpeedLeveling=True\nMaxTamedDinos=5000\n")
