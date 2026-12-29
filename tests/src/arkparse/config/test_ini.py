import os
from pathlib import Path

import pytest

from arkparse.config import (GAME_INI, GAME_SECTION, GUS_INI, IniDocument, LocalFolderSource, MemorySource,
                             diff, read_config, split_index, write_config)
from arkparse.config.ue_struct import Atom, Quoted, Struct, Tuple_, class_name, parse_struct, write_struct
from arkparse.config.loot import CrateLoot, parse_game_ini, parse_override

from .fixtures import GAME_INI as GAME_TEXT, GUS_INI as GUS_TEXT, USER_CRATE


# ---------------------------------------------------------------- lossless round trip

@pytest.mark.parametrize("text", [GAME_TEXT, GUS_TEXT, "", "\n", "a=b", "﻿[S]\r\nk=v\r\n", "[S]\rk=v\r"])
def test_unchanged_document_round_trips_byte_for_byte(text):
    assert IniDocument.parse(text).to_text() == text
    assert IniDocument.parse(text.encode("utf-8")).to_bytes() == text.encode("utf-8")


def test_utf16_round_trip():
    data = "[S]\r\nk=v\r\n".encode("utf-16")
    assert IniDocument.parse(data).to_bytes() == data


LIVE = os.environ.get("ARKPARSE_LIVE_INI_DIR")


@pytest.mark.skipif(not LIVE, reason="set ARKPARSE_LIVE_INI_DIR to a folder with a server's real ini files")
@pytest.mark.parametrize("name", [GAME_INI, GUS_INI])
def test_live_files_round_trip(name):
    data = (Path(LIVE) / name).read_bytes()
    doc = IniDocument.parse(data)
    assert doc.to_bytes() == data
    # editing one key changes exactly one line
    sec, key, value = next((s, k, v) for s, k, v in doc.iter_keys() if s and not k.lower().endswith("password"))
    doc.set(sec, key, value + "1")
    before, after = data.decode("utf-8").splitlines(), doc.to_text().splitlines()
    assert len(before) == len(after)
    assert sum(a != b for a, b in zip(before, after)) == 1


# ---------------------------------------------------------------- reading

def test_sections_keys_and_case():
    doc = IniDocument.parse(GAME_TEXT)
    assert doc.section_names() == ["/script/shootergame.shootergamemode", "Beacon"]
    assert doc.get("/Script/ShooterGame.ShooterGameMode", "xpmultiplier") == "3"
    assert doc.get(GAME_SECTION, "KillXPMultiplier") == "2"  # not confused with XPMultiplier
    # a repeated section header is merged, as Unreal does
    assert doc.get(GAME_SECTION, "LimitReplicatorsPerSaddle") == "5"
    assert len(doc.get_all(GAME_SECTION, "ConfigOverrideItemMaxQuantity")) == 2
    assert doc.get(GAME_SECTION, "Missing", "x") == "x"


def test_split_index():
    assert split_index("PerLevelStatsMultiplier_Player[7]") == ("PerLevelStatsMultiplier_Player", 7)
    assert split_index("XPMultiplier") == ("XPMultiplier", None)


def test_odd_lines_are_kept():
    doc = IniDocument.parse(GUS_TEXT)
    assert doc.get("PaleoArk", "SomeModSetting") == "weird spacing ; and a comment-like tail"
    assert doc.get("ServerSettings", "ServerPassword") == ""
    assert doc.section_text("PaleoArk").startswith("[PaleoArk]\r\n")


# ---------------------------------------------------------------- editing

def test_set_changes_one_line_only():
    doc = IniDocument.parse(GAME_TEXT)
    doc.set(GAME_SECTION, "xpmultiplier", 4)
    a, b = GAME_TEXT.splitlines(), doc.to_text().splitlines()
    assert [i for i, (x, y) in enumerate(zip(a, b)) if x != y] == [a.index("XPMultiplier=3")]
    assert "XPMultiplier=4" in b  # the key keeps its original spelling


def test_set_new_key_goes_to_end_of_first_section_and_keeps_crlf():
    doc = IniDocument.parse(GUS_TEXT)
    doc.set("ServerSettings", "AllowFlyerCarryPvE", True)
    text = doc.to_text()
    assert "ActiveMods=928988,1234\r\nAllowFlyerCarryPvE=True\r\n\r\n[PaleoArk]" in text


def test_set_in_missing_section_and_file_without_final_newline():
    doc = IniDocument.parse(GUS_TEXT)
    doc.set("NewSection", "Key", 1.5)
    assert doc.to_text().endswith("Duration=20\r\n\r\n[NewSection]\r\nKey=1.5\r\n")


def test_repeated_keys():
    doc = IniDocument.parse(GAME_TEXT)
    vals = doc.get_all(GAME_SECTION, "ConfigOverrideItemMaxQuantity")
    doc.set_all(GAME_SECTION, "ConfigOverrideItemMaxQuantity", vals[:1])
    assert doc.get_all(GAME_SECTION, "ConfigOverrideItemMaxQuantity") == vals[:1]
    doc.set_all(GAME_SECTION, "ConfigOverrideItemMaxQuantity", vals + ["(x)"])
    assert doc.get_all(GAME_SECTION, "ConfigOverrideItemMaxQuantity") == vals + ["(x)"]
    lines = doc.to_text().splitlines()
    i = lines.index("ConfigOverrideItemMaxQuantity=(x)")
    assert lines[i - 1].startswith("ConfigOverrideItemMaxQuantity=")  # added after its siblings
    assert doc.remove(GAME_SECTION, "ConfigOverrideItemMaxQuantity") == 3


def test_remove_and_replace_section():
    doc = IniDocument.parse(GAME_TEXT)
    assert doc.remove_section("beacon")
    assert "[Beacon]" not in doc.to_text()
    assert "\n\n\n" not in doc.to_text()
    doc.replace_section_text("PaleoArk", "[PaleoArk]\nA = 1\n")
    assert doc.get("PaleoArk", "A") == "1"


def test_diff():
    old = IniDocument.parse(GAME_TEXT)
    new = old.copy()
    new.set(GAME_SECTION, "XPMultiplier", 4)
    new.set(GAME_SECTION, "bDisableDinoDecayClaiming", "false")
    new.remove(GAME_SECTION, "KillXPMultiplier")
    new.set(GAME_SECTION, "NewKey", 1)
    changes = {c.key: c for c in diff(old, new, ignore_case_of_values=True)}
    assert changes["XPMultiplier"].kind == "changed" and changes["XPMultiplier"].new == ["4"]
    assert changes["KillXPMultiplier"].kind == "removed"
    assert changes["NewKey"].kind == "added"
    assert "bDisableDinoDecayClaiming" not in changes
    assert "bDisableDinoDecayClaiming" in {c.key for c in diff(old, new)}


# ---------------------------------------------------------------- UE struct text

def test_struct_round_trip_and_types():
    s = parse_struct('(ItemClassString="PrimalItemConsumable_Honey_C",Quantity=(MaxItemQuantity=50,bIgnoreMultiplier=true))')
    assert isinstance(s, Struct) and isinstance(s["ItemClassString"], Quoted)
    assert s["Quantity"]["MaxItemQuantity"] == 50 and s["Quantity"]["bIgnoreMultiplier"] is True
    assert write_struct(s) == '(ItemClassString="PrimalItemConsumable_Honey_C",Quantity=(MaxItemQuantity=50,bIgnoreMultiplier=True))'


def test_struct_devkit_spellings():
    text = ("(ItemEntries=,SetName=\"Empty\",Items=(BlueprintGeneratedClass'/Game/X/PrimalItem_A.PrimalItem_A_C',"
            "/Script/Engine.BlueprintGeneratedClass'\"/Game/X/PrimalItem_B.PrimalItem_B_C\"'),"
            "Name=NSLOCTEXT(\"ns\",\"k\",\"A, b\"),Ref=None,F=0.004166667,Neg=-1.5)")
    s = parse_struct(text)
    assert s["ItemEntries"] is None
    assert [class_name(x) for x in s["Items"]] == ["PrimalItem_A_C", "PrimalItem_B_C"]
    assert isinstance(s["Name"], Atom) and s["Name"].startswith("NSLOCTEXT(")
    assert s["Ref"] == "None" and s["F"] == 0.004166667 and s["Neg"] == -1.5
    assert parse_struct(write_struct(s)) == s


def test_struct_empty_and_trailing_comma_and_spaces():
    assert parse_struct("()") == Tuple_()
    assert parse_struct("( A = 1 , B = (1, 2,) )") == {"A": 1, "B": [1, 2]}


def test_class_name():
    assert class_name("PrimalItem_X") == "PrimalItem_X_C"
    assert class_name('"/Game/A/PrimalItem_X.PrimalItem_X_C"') == "PrimalItem_X_C"
    assert class_name("None") == ""


# ---------------------------------------------------------------- loot model (moved prototype)

def test_user_crate_line_round_trips():
    crate = parse_override(USER_CRATE)
    assert crate.crate == "SupplyCrate_Level03_C"
    assert crate.sets[0].entries[0].items == ["PrimalItemSkin_AberrantGhillieBoots_C", "PrimalItemSkin_AberrantGhillieChest_C"]
    again = parse_override(crate.to_ini())
    assert again == crate
    assert " " not in crate.to_ini()


def test_crate_dict_round_trip_with_extra():
    crate = parse_override(USER_CRATE.replace("MinItemSets=1,", "MinItemSets=1,Unknown=(A=1),"))
    assert crate.extra == {"Unknown": {"A": 1}}
    assert CrateLoot.from_dict(crate.to_dict()) == crate


def test_parse_game_ini_finds_crates():
    crates, other = parse_game_ini(GAME_TEXT)
    assert len(crates) == 1 and all("ConfigOverrideSupplyCrateItems" not in x for x in other)


# ---------------------------------------------------------------- sources

def test_memory_source_round_trip_writes_only_changes():
    src = MemorySource({GAME_INI: GAME_TEXT.encode(), GUS_INI: GUS_TEXT.encode()})
    files = read_config(src)
    assert write_config(src, files) == {}
    files.game.set(GAME_SECTION, "XPMultiplier", 9)
    assert list(write_config(src, files)) == [GAME_INI]
    assert read_config(src).game.get(GAME_SECTION, "XPMultiplier") == "9"


def test_local_folder_source(tmp_path):
    src = LocalFolderSource(tmp_path)
    files = read_config(src)  # both missing -> empty documents
    files.gus.set("ServerSettings", "DifficultyOffset", 1)
    write_config(src, files)
    assert (tmp_path / GUS_INI).read_text() == "[ServerSettings]\nDifficultyOffset=1\n"
    assert not (tmp_path / GAME_INI).exists()
    assert read_config(src).modified[GUS_INI] is not None
