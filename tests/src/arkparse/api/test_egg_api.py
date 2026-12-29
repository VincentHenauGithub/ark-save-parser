"""Fertilized eggs: what hatches, whose they are and where (AP-207)."""
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from arkparse import AsaSave
from arkparse.api import DinoApi, EggApi
from arkparse.api.json_api import JsonApi
from arkparse.classes import Classes
from arkparse.classes.consumables import FertilizedEggs
from arkparse.classes.egg_species import EGG_SPECIES, dino_of_egg
from arkparse.enums import ArkStat
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.object_model.misc.fertilized_egg import FertilizedEgg
from arkparse.parsing.ark_property import ArkProperty

SAVE = Path(__file__).parents[3] / "test_data" / "set_1" / "Ragnarok_WP" / "Ragnarok_WP.ark"
REX_EGG = FertilizedEggs.rex


@pytest.fixture(scope="module")
def eggs():
    if not SAVE.is_file():
        pytest.skip(f"{SAVE.name} is not available")
    save = AsaSave(SAVE, read_only=True)
    yield EggApi(save)
    save.close()


def _made_up(blueprint=REX_EGG, points=None, mutated=None, game_time=1000.0, **properties):
    obj = ArkGameObject(uuid=uuid4(), blueprint=blueprint)
    obj.properties = [ArkProperty(name, "", 0, 0, value) for name, value in properties.items()]
    for name, values in (("EggNumberOfLevelUpPointsApplied", points), ("EggNumberMutationsApplied", mutated)):
        obj.properties += [ArkProperty(name, "", stat.value, 0, value) for stat, value in (values or {}).items()]
    return FertilizedEgg.from_object(obj, SimpleNamespace(save_context=SimpleNamespace(game_time=game_time, actor_transforms={})))


def test_what_an_egg_says():
    egg = _made_up(points={ArkStat.HEALTH: 40, ArkStat.WEIGHT: 10}, mutated={ArkStat.HEALTH: 4}, EggGenderOverride=1,
                   EggRandomMutationsMale=2, EggDinoGeneTraits=["InheritStaminaMutable[1]"], NextSpoilingTime=1060.0)
    assert egg.dino_class == Classes.dinos.rex and egg.species == "Rex" and not egg.is_embryo
    assert egg.level == 55                                      # the first level, 50 points, 4 of mutations
    assert egg.get_stat(ArkStat.HEALTH) == 44
    assert egg.get_stat(ArkStat.HEALTH, mutated=False) == 40 and egg.get_stat(ArkStat.HEALTH, base=False) == 4
    assert egg.is_female is True and egg.mutations_paternal == 2 and egg.mutations_maternal == 0
    assert [str(t) for t in egg.gene_traits] == ["InheritStaminaMutable[1]"]
    assert egg.spoils_in() == 60


def test_what_an_egg_does_not_say_stays_unknown():
    egg = _made_up(blueprint="/SomeMod/Egg_Thing.Egg_Thing_C", NextSpoilingTime=float("nan"))
    assert egg.dino_class is None and egg.species is None and egg.is_female is None
    assert egg.next_spoiling_time is None and egg.spoils_in() is None
    assert not egg.is_bred and egg.mother is None and egg.father is None
    assert egg.container is None and egg.location is None and egg.tribe_id is None and egg.owner_name is None
    assert _made_up(EggGenderOverride=2).is_female is False
    json.dumps(egg.to_json_obj())


def test_an_embryo_names_its_dino_itself():
    sheep = "/Game/PrimalEarth/Dinos/Sheep/Sheep_Character_BP.Sheep_Character_BP_C"
    data = [SimpleNamespace(classes=[]), SimpleNamespace(classes=[SimpleNamespace(value="BlueprintGeneratedClass " + sheep)])]
    egg = _made_up("/Game/PrimalItemConsumable_Embryo_Base.PrimalItemConsumable_Embryo_Base_C", CustomItemDatas=data)
    assert egg.dino_class == sheep and egg.is_embryo


def test_species_by_egg_class():
    assert all(dino_of_egg(blueprint) for blueprint in FertilizedEggs.all_bps)
    assert all(path.startswith("/") and "_BP" in path for path in EGG_SPECIES.values())
    assert dino_of_egg(FertilizedEggs.gigant_bionic + "_2143649232") == dino_of_egg(FertilizedEggs.gigant_bionic)
    assert dino_of_egg(FertilizedEggs.shoulder_dragon_autumn).endswith("_Autumn_C")


def test_all_eggs_of_a_save(eggs):
    found = eggs.get_all()
    assert len(found) == 306
    assert all(egg.species and egg.location is not None and egg.tribe_id is not None for egg in found.values())
    assert sum(egg.is_embryo for egg in found.values()) == 8
    assert sum(eggs.count_by_species().values()) >= 306


def test_eggs_on_the_ground(eggs):
    ground = eggs.get_all_filtered(is_on_ground=True)
    assert len(ground) == 9
    for egg in ground.values():
        assert egg.container is None and egg.owner_name is None and egg.location is not None


def test_best_rex_egg_and_where_it_is(eggs):
    egg, points, stat = eggs.get_best_egg_for_stat(Classes.dinos.rex, ArkStat.HEALTH)
    rexes = eggs.get_all_filtered(Classes.dinos.rex)
    assert egg.species == "Rex" and stat == ArkStat.HEALTH
    assert points == max(e.get_stat(ArkStat.HEALTH) for e in rexes.values()) == 41
    assert "IceBox" in egg.container.blueprint and egg.location is not None and egg.tribe_id >= 50000 and egg.owner_name
    assert egg.uuid in eggs.get_all_filtered(container_uuid=egg.container.uuid)
    assert eggs.get_best_egg_for_stat("/No/Such.Dino_C", ArkStat.HEALTH) == (None, None, None)
    with pytest.raises(ValueError):
        eggs.get_best_egg_for_stat(base_stat=True, mutated_stat=True)


def test_filters(eggs):
    everything = eggs.get_all()
    female, male = eggs.get_all_filtered(is_female=True), eggs.get_all_filtered(is_female=False)
    assert female and male and not set(female) & set(male)
    assert len(female) + len(male) + sum(e.is_female is None for e in everything.values()) == len(everything)
    high = eggs.get_all_filtered(level_lower_bound=200, level_upper_bound=250)
    assert high and all(200 <= e.level <= 250 for e in high.values())
    strong = eggs.get_all_filtered(stat_minimum=40, stats=[ArkStat.HEALTH])
    assert strong and all(e.get_stat(ArkStat.HEALTH) >= 40 for e in strong.values())
    trait = next(e.gene_traits[0].trait for e in everything.values() if e.gene_traits)
    assert all(trait in [t.trait for t in e.gene_traits] for e in eggs.get_all_filtered(traits=[trait]).values())


def test_parents_and_species_agree_with_the_dinos_of_the_save(eggs):
    """The mother, where she is still in the save, is a female of the species that hatches."""
    dinos = {(d.id_.id1, d.id_.id2): d for d in DinoApi(eggs.save).get_all_tamed().values()}
    checked = 0
    for egg in eggs.get_all_filtered(is_bred=True).values():
        assert egg.description.replace("\r", "").split("\n")[1:] == [egg.mother.name, egg.father.name]
        mother = dinos.get((egg.mother.id_.id1, egg.mother.id_.id2))
        if mother is None or "ShoulderDragon" in egg.dino_class:           # those breed across their seasons
            continue
        checked += 1
        assert mother.is_female and mother.object.blueprint == egg.dino_class
    assert checked > 50


def test_export(eggs, tmp_path):
    JsonApi(eggs.save).export_eggs(eggs, tmp_path)
    exported = json.loads((tmp_path / "eggs.json").read_text())
    assert len(exported) == 306
    best = max((e for e in exported if e["DinoClass"] == Classes.dinos.rex), key=lambda e: e["BaseStatPoints"].get("health", 0))
    assert best["Location"] and best["OwnerName"] and best["Mother"] and best["TribeID"]
