"""Mutation points, imprint, mutation counters, gene traits, age, neutering and inventories of dinos.

The tests write to a copy of the small Ragnarok save and check what a stored copy of that reads back.
"""
from pathlib import Path

import pytest

from arkparse import AsaSave, Classes
from arkparse.enums import ArkDinoTrait, ArkStat
from arkparse.object_model.dinos.baby import Baby
from arkparse.object_model.cryopods.cryopod import Cryopod
from arkparse.object_model.dinos.dino import Dino, GeneTrait
from arkparse.object_model.dinos.dino_factory import DinoSpecies, generate
from arkparse.object_model.dinos.tamed_baby import TamedBaby
from arkparse.object_model.dinos.tamed_dino import TamedDino
from arkparse.object_model.misc.dino_owner import DinoOwner
from arkparse.object_model.misc.inventory_item import InventoryItem
from arkparse.object_model.misc.item_factory import generate as generate_item
from arkparse.parsing.struct.actor_transform import ActorTransform
from arkparse.parsing.struct.ark_vector import ArkVector

RAPTOR = "/Game/PrimalEarth/Dinos/Raptor/Raptor_Character_BP.Raptor_Character_BP_C"


@pytest.fixture(scope="module")
def save(rag_limited: AsaSave, temp_file_folder: Path) -> AsaSave:
    copy = temp_file_folder / "dino_edits.db"
    rag_limited.store_db(copy)
    return AsaSave(path=copy)


def _tame(save: AsaSave, **kwargs) -> TamedDino:
    owner = DinoOwner()
    owner.set_tribe(1234567890, "Test Tribe")
    return generate(save, RAPTOR, ActorTransform(vector=ArkVector(x=100, y=200, z=300)), owner=owner,
                    stat_points={ArkStat.HEALTH: 10, ArkStat.WEIGHT: 5}, **kwargs)


def _stored(save: AsaSave, folder: Path, name: str) -> AsaSave:
    save.store_db(folder / name)
    return AsaSave(path=folder / name)


def _tail(save: AsaSave, uuid) -> bytes:
    return save.get_parser_for_game_object(uuid).byte_buffer[-28:]


def test_mutations_imprint_and_neutering(save: AsaSave, temp_file_folder: Path):
    dino = _tame(save, tamed_points={ArkStat.HEALTH: 3})
    dino.stats.set_mutated_points({ArkStat.HEALTH: 4, ArkStat.MELEE_DAMAGE: 20, ArkStat.FOOD: 0})
    dino.set_mutation_counts(male=5, female=7)
    dino.set_imprint(62.5, "Somebody")
    dino.set_neutered(True)
    assert dino.neutered and dino.stats.base_level == 16 + 24 and dino.stats.current_level == 16 + 24 + 3

    read = TamedDino(dino.uuid, save=_stored(save, temp_file_folder, "dino_edits_mutated.db"))
    stats = read.stats
    assert (stats.base_level, stats.current_level) == (40, 43)
    assert (stats.mutated_stat_points.health, stats.mutated_stat_points.melee_damage) == (4, 20)
    assert (stats.base_stat_points.health, stats.base_stat_points.weight, stats.added_stat_points.health) == (10, 5, 3)
    assert stats.get_total_mutations() == 12
    assert read.percentage_imprinted == pytest.approx(62.5)
    assert read.object.get_property_value("ImprinterName") == "Somebody"
    assert read.object.get_property_value("RandomMutationsMale") == 5
    assert read.object.get_property_value("RandomMutationsFemale") == 7
    assert read.neutered and read.owning_team == 1234567890


def test_mutated_points_replace_the_ones_before(save: AsaSave):
    dino = _tame(save)
    dino.stats.set_mutated_points({ArkStat.HEALTH: 4, ArkStat.FOOD: 2})
    dino.stats.set_mutated_points({ArkStat.STAMINA: 6})
    dino.stats.modify_stat_points(ArkStat.HEALTH, 12)
    read = TamedDino(dino.uuid, save=save).stats
    assert read.mutated_stat_points.health == 0 and read.mutated_stat_points.stamina == 6
    assert read.object.get_property_value("BaseCharacterLevel") == 1 + 12 + 5 + 6
    dino.stats.set_mutated_points({})
    assert not dino.stats.object.has_property("NumberOfMutationsAppliedTamed") and dino.stats.base_level == 18
    with pytest.raises(ValueError, match="255"):
        dino.stats.set_mutated_points({ArkStat.HEALTH: 256})


def test_a_new_imprinter_drops_the_account_of_the_old_one(save: AsaSave):
    dino = _tame(save)
    dino.set_properties(ImprinterName="Before", ImprinterPlayerUniqueNetId="made-up-id")
    dino.set_imprint(50, "Before")
    assert dino.object.get_property_value("ImprinterPlayerUniqueNetId") == "made-up-id"
    dino.set_imprint(50, "After")
    assert dino.object.get_property_value("ImprinterName") == "After"
    assert not dino.object.has_property("ImprinterPlayerUniqueNetId")
    dino.set_imprint(0)
    assert not dino.stats.object.has_property("DinoImprintingQuality") and dino.percentage_imprinted == 0


def test_gene_traits_of_a_dino_read_from_a_save(save: AsaSave):
    uuid = _tame(save).uuid
    Dino(uuid, save=save).add_gene_trait(ArkDinoTrait.SWIMMER, 2, save)
    dino = TamedDino(uuid, save=save)
    dino.add_gene_trait(ArkDinoTrait.INHERIT_HEALTH_ROBUST, 1, save)
    assert [str(t) for t in TamedDino(uuid, save=save).gene_traits] == ["Swimmer[2]", "InheritHealthRobust[1]"]
    # Written as the game does: [array of 1 kind][names, no inner kind][size][no flags][count], 8 bytes each.
    written = dino.object.find_property("GeneTraits").bytes
    assert written[16:20] == b"\x01\0\0\0" and written[28:41] == bytes(4) + b"\x14\0\0\0\0" + b"\x02\0\0\0"
    dino.remove_gene_trait(ArkDinoTrait.SWIMMER, save)
    assert [str(t) for t in TamedDino(uuid, save=save).gene_traits] == ["InheritHealthRobust[1]"]


@pytest.mark.parametrize("tamed", [True, False])
def test_baby(save: AsaSave, temp_file_folder: Path, tamed: bool):
    dino = _tame(save) if tamed else generate(save, RAPTOR, ActorTransform(vector=ArkVector(x=1, y=2, z=3)), level=20)
    baby = dino.make_baby(0.25)
    assert type(baby) is (TamedBaby if tamed else Baby)
    stored = _stored(save, temp_file_folder, f"dino_edits_baby_{tamed}.db")
    read = type(baby)(dino.uuid, save=stored)
    assert read.object.get_property_value("bIsBaby") is True and read.percentage_matured == pytest.approx(25)
    assert read.object.get_property_value("LastUpdatedBabyAgeAtTime") == pytest.approx(stored.save_context.game_time)
    with pytest.raises(ValueError, match="grown up"):
        dino.make_baby(1)


def test_an_inventory_for_a_dino_without_one(save: AsaSave, temp_file_folder: Path):
    dino = _tame(save)
    assert dino.inventory is None
    dino.create_inventory()
    wood = generate_item(save, Classes.resources.Basic.wood)
    dino.add_item(wood.object.uuid)
    assert dino.create_inventory().object.uuid == dino.inv_uuid

    stored = _stored(save, temp_file_folder, "dino_edits_inventory.db")
    read = TamedDino(dino.uuid, save=stored)
    inventory = read.inventory.object
    assert inventory.blueprint.endswith(".DinoTamedInventoryComponent_Raptor_C")
    assert inventory.names[0].startswith("DinoTamedInventoryComponent_Raptor_C_")
    assert inventory.names[1] == read.object.names[0]
    assert [i.object.blueprint for i in read.inventory.items.values()] == [Classes.resources.Basic.wood]
    assert InventoryItem(wood.object.uuid, stored).owner_inv_uuid == read.inv_uuid
    # An object ends on [1][its own uuid][0], as every inventory in a real save does.
    assert _tail(stored, read.inv_uuid)[4:] == b"\x01\0\0\0" + read.inv_uuid.bytes + bytes(4)


def test_no_inventory_for_a_species_nobody_saw_one_of(save: AsaSave, monkeypatch):
    from arkparse.object_model.dinos import dino_factory
    dino = _tame(save)
    monkeypatch.setattr(dino_factory, "species_of", lambda blueprint: None)
    with pytest.raises(ValueError, match="not known"):
        dino.create_inventory()


def test_a_gene_trait_arkparse_does_not_know(save: AsaSave):
    trait = GeneTrait("MadeUpByAMod[2]")
    assert (trait.trait, trait.name, trait.level, str(trait)) == (None, "MadeUpByAMod", 2, "MadeUpByAMod[2]")
    assert GeneTrait("Swimmer[1]").trait is ArkDinoTrait.SWIMMER and GeneTrait("Swimmer[1]") != trait

    dino = _tame(save)
    dino.add_gene_trait(ArkDinoTrait.SWIMMER, 1, save)
    editor_name = save.save_context.get_name_id("Swimmer[1]").to_bytes(4, "little")
    save.add_name_to_name_table("MadeUpByAMod[2]")
    unknown = save.save_context.get_name_id("MadeUpByAMod[2]").to_bytes(4, "little")
    save.modify_game_obj(dino.uuid, dino.binary.byte_buffer.replace(editor_name, unknown))
    dino.reload()
    dino.add_gene_trait(ArkDinoTrait.ANGRY, 0, save)
    assert [str(t) for t in TamedDino(dino.uuid, save=save).gene_traits] == ["MadeUpByAMod[2]", "Angry[0]"]


def test_an_inventory_the_save_has_lost(save: AsaSave):
    dino = _tame(save)
    lost = dino.create_inventory().object.uuid
    save.remove_obj_from_db(lost)
    dino = TamedDino(dino.uuid, save=save)
    assert dino.inventory.items == {} and dino.inventory.equipped_items == []
    assert DinoSpecies.of(dino).inventory is None
    assert dino.create_inventory().object.uuid == dino.inv_uuid != lost


def test_a_dino_in_a_cryopod_is_not_edited_as_one_in_the_world(save: AsaSave):
    dino = _tame(save)
    dino.create_inventory()
    inside = Cryopod.from_dino(dino).dino
    assert DinoSpecies.of(inside).status_component == DinoSpecies.of(_tame(save)).status_component
    for edit in (lambda: inside.set_neutered(True), lambda: inside.make_baby(0.5), lambda: inside.set_imprint(10),
                 lambda: inside.stats.set_mutated_points({ArkStat.HEALTH: 2}), inside.create_inventory):
        with pytest.raises(ValueError, match="cryopod"):
            edit()
