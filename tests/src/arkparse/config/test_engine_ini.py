"""Engine.ini: the third config file (often missing on a server)."""
from arkparse.config import ENGINE_INI, FILES, GAME_INI, GUS_INI, MemorySource, ServerConfig, read_config, write_config
from arkparse.config.catalog import default_catalog

from .fixtures import GAME_INI as GAME_TEXT, GUS_INI as GUS_TEXT

ENGINE = (b"[/Script/OnlineSubsystemUtils.IpNetDriver]\r\nNetServerMaxTickRate=60\r\n"
          b"[ConsoleVariables]\r\nr.SomeCvar=1\r\n")


def _src(engine=None):
    files = {GAME_INI: GAME_TEXT.encode(), GUS_INI: GUS_TEXT.encode()}
    if engine is not None:
        files[ENGINE_INI] = engine
    return MemorySource(files)


def test_missing_engine_ini_is_empty_and_never_written():
    src = _src()
    files = read_config(src)
    assert ENGINE_INI in FILES and files.engine.to_bytes() == b""
    cfg = ServerConfig(files)
    cfg.set("XPMultiplier", 2)
    cfg.stamp(__import__("datetime").datetime(2026, 1, 1), "x")
    write_config(src, cfg.files)
    assert ENGINE_INI not in src.files


def test_engine_keys_are_typed_and_other_sections_pass_through():
    cfg = ServerConfig(read_config(_src(ENGINE)))
    assert cfg.get("NetServerMaxTickRate") == 60
    kinds = {c.key: c.kind for c in cfg.classify() if c.file == ENGINE_INI}
    assert kinds == {"NetServerMaxTickRate": "known", "r.SomeCvar": "engine"}
    cfg.set("NetServerMaxTickRate", 30)
    assert cfg.render()[ENGINE_INI] == ENGINE.replace(b"=60", b"=30")
    changes = cfg.diff(ServerConfig(read_config(_src(ENGINE))))
    assert [(c.file, c.key) for c in changes] == [(ENGINE_INI, "NetServerMaxTickRate")]


def test_new_engine_key_creates_the_file():
    src = _src()
    cfg = ServerConfig(read_config(src))
    cfg.set("TotalNetBandwidth", 500000)
    write_config(src, cfg.files)
    assert src.files[ENGINE_INI].decode().splitlines() == ["[/Script/Engine.GameNetworkManager]", "TotalNetBandwidth=500000"]
    assert default_catalog().get(ENGINE_INI, "/script/engine.gamenetworkmanager", "TotalNetBandwidth").group == "Engine (network)"


def test_diff_leaves_out_the_workbench_stamp():
    import datetime
    a = ServerConfig(read_config(_src()))
    b = a.copy()
    b.stamp(datetime.datetime(2026, 1, 1), "x")
    assert b.diff(a) == []
    assert [c.key for c in b.diff(a, ignore_sections=())] == ["LastDeploy", "DeployId"] * 2
