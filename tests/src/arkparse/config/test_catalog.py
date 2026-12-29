import pytest

from arkparse.config import GAME_INI, GAME_SECTION, GUS_INI, MemorySource, read_config
from arkparse.config.catalog import Catalog, default_catalog, parse_value
from arkparse.config.server_config import ServerConfig

from .fixtures import GAME_INI as GAME_TEXT, GUS_INI as GUS_TEXT


@pytest.fixture
def cfg():
    return ServerConfig(read_config(MemorySource({GAME_INI: GAME_TEXT.encode(), GUS_INI: GUS_TEXT.encode()})))


def test_catalog_loads_and_has_core_keys():
    c = default_catalog()
    assert len(c) > 400
    xp = c.get(GUS_INI, "ServerSettings", "XPMultiplier")
    assert xp.type == "float" and xp.default == "1" and xp.group == "Experience"
    crate = c.get(GAME_INI, GAME_SECTION, "ConfigOverrideSupplyCrateItems")
    assert crate.type == "struct" and crate.repeat and crate.model == "CrateLoot" and crate.group == "Loot"
    stats = c.get(GAME_INI, GAME_SECTION, "PerLevelStatsMultiplier_Player[7]")
    assert stats.type == "indexed" and c.index_names(stats)[7] == "Weight"
    assert c.get(GUS_INI, "ServerSettings", "ServerAdminPassword").secret
    mods = c.get(GUS_INI, "ServerSettings", "ActiveMods")
    assert mods.nitrado_path == "config.active-mods"
    assert {k.key for k in c.deploy_both()} >= {"ActiveMods", "NoBattlEye", "DestroyTamesOverLevelClamp"}
    assert all(k.group in c.groups for k in c)


def test_every_key_type_parses_its_default():
    for k in default_catalog():
        if k.default is not None:
            assert k.check(k.default) is None, k.key


def test_parse_value():
    assert parse_value("bool", "false") is False and parse_value("bool", "True") is True
    assert parse_value("int", "5.0") == 5
    assert parse_value("float", "0.004166667") == pytest.approx(0.004166667)
    with pytest.raises(ValueError):
        parse_value("bool", "maybe")
    with pytest.raises(ValueError):
        parse_value("int", "2.5")


def test_classify_tags_every_key(cfg):
    kinds = {(c.section, c.key): c.kind for c in cfg.classify()}
    assert kinds[(GAME_SECTION, "KillXPMultiplier")] == "known"
    misplaced = next(c for c in cfg.classify() if c.key == "XPMultiplier")
    assert misplaced.kind == "unknown" and "GameUserSettings.ini" in misplaced.problem
    assert kinds[("Beacon", "InitialHash")] == "tool"
    assert kinds[("PaleoArk", "SomeModSetting")] == "mod"
    assert kinds[("/Script/Engine.GameUserSettings", "bUseVSync")] == "client"
    assert [p["key"] for p in cfg.validate()] == ["XPMultiplier"]


def test_typed_get_set(cfg):
    assert cfg.get("BabyMatureSpeedMultiplier") == 30.0
    assert cfg.get("bDisableDinoDecayClaiming") is False
    assert cfg.get("TamingSpeedMultiplier") == 5.0  # GameUserSettings
    assert cfg.get_indexed("PerLevelStatsMultiplier_Player") == {0: 2.0, 7: 5.0}
    cfg.set("TamingSpeedMultiplier", 6)
    assert "TamingSpeedMultiplier=6\r\n" in cfg.gus.to_text()
    cfg.set_indexed("PerLevelStatsMultiplier_Player", 7, None)
    cfg.set_indexed("PerLevelStatsMultiplier_Player", 8, 1.5)
    assert cfg.get_indexed("PerLevelStatsMultiplier_Player") == {0: 2.0, 8: 1.5}
    with pytest.raises(ValueError):
        cfg.set("bAllowCustomRecipes", "maybe")
    with pytest.raises(KeyError):
        cfg.get("NotAKey")


def test_diff_between_configs(cfg):
    live = cfg.copy()
    cfg.set("TamingSpeedMultiplier", 6)
    changes = cfg.diff(live)
    assert [(c.file, c.key, c.old, c.new) for c in changes] == [(GUS_INI, "TamingSpeedMultiplier", ["5"], ["6"])]


def test_beacon_stamp_and_strip(cfg):
    b = cfg.beacon()
    assert b.present and b.manages(GAME_SECTION, "xpmultiplier") and not b.manages(GAME_SECTION, "KillXPMultiplier")
    assert cfg.strip_beacon()
    assert not cfg.beacon().present
    assert cfg.get("LimitReplicatorsPerSaddle") == 5  # the section after [Beacon] survives
