"""The game's own names of dinos (arkparse.classes.dino_names), and dinos that give them."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from arkparse import AsaSave
from arkparse.api.dino_api import DinoApi
from arkparse.classes import Classes, dino_name, dinos_named, game_name
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.object_model.dinos import Dino

BLOODSTALKER = "/Game/Genesis/Dinos/BogSpider/BogSpider_Character_BP.BogSpider_Character_BP_C"
OF_A_MOD = "/PA_EVO_Pack_01/Dinos/EVO_Rex/EVO_Rex_Character_BP.EVO_Rex_Character_BP_C"
# Not in the DevKit the names were read from.
WITHOUT_A_NAME = {"/Game/ASA/Dinos/CrystalWyvern/CrystalWyvern_Character_BP.CrystalWyvern_Character_BP_C"}


def test_every_dino_that_is_not_of_a_mod_has_a_name():
    without = {bp for bp in Classes.dinos.all_bps if game_name(bp) is None}
    print(f"{len(without)} of {len(set(Classes.dinos.all_bps))} dinos without a name:", *sorted(without), sep="\n  ")
    assert {bp for bp in without if bp.startswith("/Game/")} == WITHOUT_A_NAME


@pytest.mark.parametrize("dino", [BLOODSTALKER, BLOODSTALKER.lower(), BLOODSTALKER.split(".")[0],
                                  "BogSpider_Character_BP_C", "BogSpider_Character_BP"])
def test_a_name_by_path_or_class(dino: str):
    assert game_name(dino) == dino_name(dino) == "Bloodstalker"


def test_names_that_differ_from_the_class():
    assert dino_name("/Game/Extinction/Dinos/IceJumper/IceJumper_Character_BP.IceJumper_Character_BP_C") == "Managarmr"
    assert dino_name(Classes.dinos.flyers.wyverns.fire) == "Fire Wyvern"
    assert dino_name(Classes.dinos.magmasaur) == "Magmasaur"


def test_a_dino_without_a_known_name_goes_by_its_class():
    assert game_name(OF_A_MOD) is None
    assert dino_name(OF_A_MOD) == "EVO_Rex"
    # A mod's dino with the class name of one of the game is still the mod's.
    assert game_name("/SomeMod/Rex_Character_BP.Rex_Character_BP_C") is None


def test_classes_by_name():
    assert dinos_named("Bloodstalker") == dinos_named(" bloodSTALKER ") == [BLOODSTALKER]
    assert dinos_named("EVO_Rex") == []


def test_a_shared_name_gives_all_its_classes():
    nameless = dinos_named("Nameless")
    assert len(nameless) > 1 and nameless == sorted(set(nameless))
    assert Classes.dinos.abberant.nameless in nameless
    assert {dino_name(bp) for bp in nameless} == {"Nameless"}
    nameless.clear()
    assert dinos_named("Nameless"), "a caller's change to the list must not reach the next one"


@pytest.mark.parametrize("blueprint, name, short", [(BLOODSTALKER, "Bloodstalker", "BogSpider"), (OF_A_MOD, None, "EVO_Rex")])
def test_a_dino_gives_its_name(blueprint: str, name, short: str):
    dino = Dino()
    dino.object = SimpleNamespace(blueprint=blueprint, get_short_name=lambda: ArkGameObject.get_short_name(dino.object))
    assert dino.game_name == name
    assert dino.get_game_name() == (name or short)
    assert dino.get_short_name() == short


def test_dinos_of_a_save_give_their_names_in_json(rag_limited: AsaSave):
    dinos = DinoApi(rag_limited).get_all()
    assert dinos
    for dino in dinos.values():
        out = json.loads(dino.to_json_str())
        assert out["ShortName"] == dino.get_short_name()
        assert out["GameName"] == dino_name(dino.object.blueprint)
        assert out["IsGameNameKnown"] == (game_name(dino.object.blueprint) is not None)


def test_an_uploaded_dino_gives_its_name():
    """In cluster files the object has a class_name and no blueprint."""
    dino = Dino()
    dino.object = SimpleNamespace(class_name=BLOODSTALKER)
    assert dino.get_game_name() == "Bloodstalker"
