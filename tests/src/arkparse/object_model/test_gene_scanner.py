"""Gene scanners holding traits, generated into a save (arkparse.object_model.misc.gene_scanner)."""
from pathlib import Path

import pytest

from arkparse import AsaSave
from arkparse.object_model.misc.gene_scanner import (GENE_SCANNER, MAX_TRAITS, dino_entry, generate_gene_scanner,
                                                     stored_traits)
from arkparse.object_model.misc.inventory_item import InventoryItem

WYVERN = "/Game/ScorchedEarth/CoreBlueprints/DinoEntries/DinoEntry_Wyvern.DinoEntry_Wyvern_C"
TRAITS = ["InheritHealthRobust[2]", "Angry[0]", "Swimmer[1]"]


@pytest.fixture(scope="module")
def save(rag_limited: AsaSave, temp_file_folder: Path) -> AsaSave:
    copy = temp_file_folder / "gene_scanner.db"
    rag_limited.store_db(copy)
    return AsaSave(path=copy)


def _stored(item):
    return next(c for c in item.object.get_property_value("CustomItemDatas") if c.custom_data_name == "StoredTraits")


def test_a_scanner_holds_its_traits_through_a_reload(save: AsaSave, temp_file_folder: Path):
    item = generate_gene_scanner(save, TRAITS, entry=WYVERN)
    path = temp_file_folder / "gene_scanner_reload.db"
    save.store_db(path)
    again = InventoryItem(item.object.uuid, AsaSave(path=path))
    assert again.object.blueprint == GENE_SCANNER
    assert stored_traits(again) == TRAITS
    data = _stored(again)
    assert data.floats == [0.0, 1.0, 2.0]
    assert [c.value for c in data.classes] == [f"BlueprintGeneratedClass {WYVERN}"] * 3


def test_each_scanner_is_its_own_item_and_carries_no_crafter(save: AsaSave):
    a = generate_gene_scanner(save, TRAITS[:1], entry=WYVERN)
    b = generate_gene_scanner(save, TRAITS[1:], entry=WYVERN)
    assert a.object.uuid != b.object.uuid and a.id_ != b.id_
    assert not a.object.has_property("CrafterCharacterName") and not a.object.has_property("CrafterTribeName")
    assert stored_traits(b) == TRAITS[1:]


def test_it_goes_into_an_inventory(save: AsaSave):
    from arkparse.api.structure_api import StructureApi
    from arkparse.object_model.structures.structure_with_inventory import StructureWithInventory
    box = next(s for s in StructureApi(save).get_all().values()
               if isinstance(s, StructureWithInventory) and s.inventory is not None)
    item = generate_gene_scanner(save, TRAITS, entry=WYVERN, owner_inventory_uuid=box.inventory.object.uuid)
    box.inventory.add_item(item.object.uuid)
    assert item.owner_inv_uuid == box.inventory.object.uuid
    assert item.object.uuid in box.inventory.items


@pytest.mark.parametrize("traits", [[], [f"Angry[0]"] * (MAX_TRAITS + 1), ["Angry"], ["Angry[10]"]])
def test_wrong_traits_are_refused(save: AsaSave, traits):
    with pytest.raises(ValueError):
        generate_gene_scanner(save, traits, entry=WYVERN)


def test_a_species_needs_a_known_entry(save: AsaSave):
    unknown = "/Game/Nope/Nope_Character_BP.Nope_Character_BP_C"
    assert dino_entry(unknown) is None
    with pytest.raises(ValueError):
        generate_gene_scanner(save, TRAITS, species=unknown)
    with pytest.raises(ValueError):
        generate_gene_scanner(save, TRAITS)


def test_species_resolve_to_their_dino_entry(save: AsaSave, temp_file_folder: Path):
    from arkparse.classes import Classes
    assert dino_entry(Classes.dinos.raptor).endswith("DinoEntry_Raptor.DinoEntry_Raptor_C")
    item = generate_gene_scanner(save, TRAITS[:2], species=Classes.dinos.raptor)
    assert {c.value for c in _stored(item).classes} == {f"BlueprintGeneratedClass {dino_entry(Classes.dinos.raptor)}"}
