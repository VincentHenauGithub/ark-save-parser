import os
from pathlib import Path

import pytest

from arkparse.config import GAME_SECTION, IniDocument
from arkparse.config.catalog import default_catalog
from arkparse.config.typed import (AutoUnlock, ClassMultiplier, CraftingCost, EngramOverride, ExperienceRamp,
                                   MaxQuantity, Replacement, SpawnContainerEdit, SpawnWeight, class_list, int_list,
                                   model_for, parse_line_value, read_lines, set_class_list, set_int_list, value_text,
                                   write_lines)
from arkparse.config.ue_struct import parse_struct

from .fixtures import GAME_INI as GAME_TEXT, USER_CRATE

EXAMPLES = [
    'ConfigOverrideItemMaxQuantity=(ItemClassString="PrimalItemConsumable_Honey_C",Quantity=(MaxItemQuantity=50,bIgnoreMultiplier=true))',
    'ConfigOverrideItemMaxQuantity=(ItemClassString="PrimalItemConsumable_RawPrimeMeat_C",Quantity=(MaxItemQuantity=1000,bIgnoreMultiplier=true))',
    'ConfigOverrideItemCraftingCosts=(ItemClassString="PrimalItem_WeaponBow_C",BaseCraftingResourceRequirements=((ResourceItemTypeString="PrimalItemResource_Wood_C",BaseResourceRequirement=10.0,bCraftingRequireExactResourceType=false),(ResourceItemTypeString="PrimalItemResource_Fibers_C",BaseResourceRequirement=40.0,bCraftingRequireExactResourceType=false)))',
    'ConfigAddNPCSpawnEntriesContainer=(NPCSpawnEntriesContainerClassString="DinoSpawnEntriesBeach_C",NPCSpawnEntries=((AnEntryName="BeachRex",EntryWeight=0.1,NPCsToSpawnStrings=("Rex_Character_BP_C"))),NPCSpawnLimits=((NPCClassString="Rex_Character_BP_C",MaxPercentageOfDesiredNumToAllow=0.1)))',
    'ConfigSubtractNPCSpawnEntriesContainer=(NPCSpawnEntriesContainerClassString="DinoSpawnEntriesBeach_C",NPCSpawnEntries=((NPCsToSpawnStrings=("Dodo_Character_BP_C"))))',
    'NPCReplacements=(FromClassName="MegaRaptor_Character_BP_C",ToClassName="")',
    'OverrideNamedEngramEntries=(EngramClassName="EngramEntry_Campfire_C",EngramHidden=false,EngramPointsCost=3,EngramLevelRequirement=2,RemoveEngramPreReq=false)',
    'OverrideEngramEntries=(EngramIndex=0,EngramHidden=true)',
    'EngramEntryAutoUnlocks=(EngramClassName="EngramEntry_Campfire_C",LevelToAutoUnlock=0)',
    'LevelExperienceRampOverrides=(ExperiencePointsForLevel[0]=5,ExperiencePointsForLevel[1]=20,ExperiencePointsForLevel[2]=40)',
    'DinoClassDamageMultipliers=(ClassName="Rex_Character_BP_C",Multiplier=2.0)',
    'HarvestResourceItemAmountClassMultipliers=(ClassName="PrimalItemResource_Stone_C",Multiplier=2.5)',
    'DinoSpawnWeightMultipliers=(DinoNameTag=Rex,SpawnWeightMultiplier=0.5,OverrideSpawnLimitPercentage=true,SpawnLimitPercentage=0.1)',
    USER_CRATE,
]


@pytest.mark.parametrize("line", EXAMPLES)
def test_examples_round_trip(line):
    key, value = line.split("=", 1)
    obj = parse_line_value(key, value)
    text = value_text(obj)
    assert " " not in text
    again = parse_line_value(key, text)
    assert value_text(again) == text
    # nothing the line said is lost: the canonical struct holds every key/value of the original
    assert _flat(parse_struct(text)) >= _flat(parse_struct(value))


def _flat(v, prefix=""):
    out = set()
    if isinstance(v, dict):
        for k, x in v.items():
            out |= _flat(x, prefix + "/" + k.lower())
    elif isinstance(v, list):
        for i, x in enumerate(v):
            out |= _flat(x, f"{prefix}[{i}]")
    else:
        val = v
        if isinstance(v, bool):
            val = str(v).lower()
        elif isinstance(v, (int, float)):
            val = float(v)
        out.add((prefix, val if not isinstance(val, str) else str(val)))
    return out


def test_model_fields():
    m = MaxQuantity.parse(EXAMPLES[0].split("=", 1)[1])
    assert (m.item, m.quantity, m.ignore_multiplier) == ("PrimalItemConsumable_Honey_C", 50, True)
    c = CraftingCost.parse(EXAMPLES[2])
    assert [(r.item, r.amount) for r in c.resources] == [("PrimalItemResource_Wood_C", 10.0), ("PrimalItemResource_Fibers_C", 40.0)]
    s = SpawnContainerEdit.parse(EXAMPLES[3])
    assert s.entries[0].npcs == ["Rex_Character_BP_C"] and s.limits[0].max_percentage == 0.1
    r = ExperienceRamp.parse(EXAMPLES[9])
    assert r.levels == [5, 20, 40] and r.max_level == 4 and r.validate() == []
    assert ExperienceRamp([5, 3]).validate()
    e = EngramOverride.parse(EXAMPLES[7])
    assert e.index == 0 and e.hidden and e.engram is None
    assert e.to_ini() == "(EngramIndex=0,EngramHidden=True,RemoveEngramPreReq=False)"
    w = SpawnWeight.parse(EXAMPLES[12])
    assert w.tag == "Rex" and w.override_limit and w.limit == 0.1
    assert Replacement.parse(EXAMPLES[5]).to == ""


def test_dict_round_trip():
    for line in EXAMPLES[:-1]:
        key, value = line.split("=", 1)
        obj = parse_line_value(key, value)
        assert type(obj).from_dict(obj.to_dict()) == obj, key


def test_unknown_fields_survive():
    m = ClassMultiplier.parse('(ClassName="X_C",Multiplier=2,NewField=(A=1))')
    assert m.extra == {"NewField": {"A": 1}} and "NewField=(A=1)" in m.to_ini()


def test_every_catalog_model_exists():
    for k in default_catalog():
        if k.model:
            assert model_for(k.key) is not None, k.key


def test_read_and_write_lines_on_a_document():
    doc = IniDocument.parse(GAME_TEXT)
    stacks = read_lines(doc, GAME_SECTION, "ConfigOverrideItemMaxQuantity")
    assert [s.quantity for s in stacks] == [50, 300]
    stacks[1].quantity = 500
    stacks.append(MaxQuantity("PrimalItemResource_Wood_C", 1000, True))
    write_lines(doc, GAME_SECTION, "ConfigOverrideItemMaxQuantity", stacks)
    assert [s.quantity for s in read_lines(doc, GAME_SECTION, "ConfigOverrideItemMaxQuantity")] == [50, 500, 1000]
    # the untouched first line keeps its original spelling (bIgnoreMultiplier=true)
    assert doc.get_all(GAME_SECTION, "ConfigOverrideItemMaxQuantity")[0].endswith("bIgnoreMultiplier=true))")


def test_class_and_int_lists():
    doc = IniDocument.parse("[S]\n")
    set_class_list(doc, "S", "PreventDinoTameClassNames", ["Argent_Character_BP_C", '"Rex_Character_BP_C"'])
    assert doc.to_text() == '[S]\nPreventDinoTameClassNames="Argent_Character_BP_C"\nPreventDinoTameClassNames="Rex_Character_BP_C"\n'
    assert class_list(doc, "S", "PreventDinoTameClassNames") == ["Argent_Character_BP_C", "Rex_Character_BP_C"]
    set_int_list(doc, "S", "OverridePlayerLevelEngramPoints", [0, 8, 8])
    assert int_list(doc, "S", "OverridePlayerLevelEngramPoints") == [0, 8, 8]


LIVE = os.environ.get("ARKPARSE_LIVE_INI_DIR")


@pytest.mark.skipif(not LIVE, reason="set ARKPARSE_LIVE_INI_DIR to a folder with a server's real ini files")
def test_live_structured_lines_parse():
    doc = IniDocument.read(Path(LIVE) / "Game.ini")
    n = 0
    for section, key, value in doc.iter_keys():
        if model_for(key):
            obj = parse_line_value(key, value)
            assert value_text(parse_line_value(key, value_text(obj))) == value_text(obj)
            n += 1
    assert n > 0
