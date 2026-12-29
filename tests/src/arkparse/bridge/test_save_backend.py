"""What `SaveBackend` writes, compared with what a stored copy of the save reads back.

Everything is placed in a copy of the small Ragnarok save; the structures are cloned from the
exported bases in the test data.
"""
import struct
from pathlib import Path

import pytest

from arkparse import AsaSave, Classes
from arkparse.api.structure_api import StructureApi
from arkparse.basegen import read_export
from arkparse.basegen.emit import templates_from_exports
from arkparse.bridge import (BaseSpec, DinoSpec, ItemSpec, Owner, Placer, SaveBackend, StructureSpec, Transform)
from arkparse.object_model.cryopods.cryopod import Cryopod
from arkparse.object_model.dinos.tamed_baby import TamedBaby
from arkparse.object_model.dinos.tamed_dino import TamedDino
from arkparse.object_model.misc.inventory_item import InventoryItem

RAPTOR = "/Game/PrimalEarth/Dinos/Raptor/Raptor_Character_BP.Raptor_Character_BP_C"
RAFT = "/Game/PrimalEarth/Dinos/Raft/Raft_BP.Raft_BP_C"
SADDLE = "/Game/PrimalEarth/CoreBlueprints/Items/Armor/Saddles/PrimalItemArmor_RaptorSaddle.PrimalItemArmor_RaptorSaddle_C"
CRYOPOD = "/Game/Extinction/CoreBlueprints/Weapons/PrimalItem_WeaponEmptyCryopod.PrimalItem_WeaponEmptyCryopod_C"
RIFLE = Classes.equipment.weapons.advanced.longneck
WOOD = Classes.resources.Basic.wood
HERE = Transform.at(1000, 2000, 300, yaw=90)
OWNER = Owner(1_400_000_001, 55, "Placer", "Placer Tribe")
BASES = Path(__file__).parents[3] / "test_data" / "bases"


@pytest.fixture(scope="module")
def save(rag_limited: AsaSave, temp_file_folder: Path) -> AsaSave:
    copy = temp_file_folder / "save_backend.db"
    rag_limited.store_db(copy)
    return AsaSave(path=copy)


@pytest.fixture(scope="module")
def placer(save: AsaSave, temp_file_folder: Path) -> Placer:
    return Placer(SaveBackend(save, templates=templates_from_exports(BASES, temp_file_folder / "save_backend_templates")))


@pytest.fixture(scope="module")
def classes() -> dict:
    """Class name -> blueprint of every structure there is a template of."""
    pieces = [p for base in ("mixed_6", "loothouse") for p in read_export(BASES / base).pieces.values()]
    return {p.blueprint.rsplit(".", 1)[-1]: p.blueprint for p in pieces}


@pytest.fixture
def stored(save: AsaSave, temp_file_folder: Path, request):
    def store() -> AsaSave:
        path = temp_file_folder / f"{request.node.name}.db"
        save.store_db(path)
        return AsaSave(path=path)
    return store


def _values(obj) -> dict:
    """The properties of an item that say something, without its ids and clocks."""
    return {(p.name, p.position) if p.name == "ItemStatValues" else p.name: p.value for p in obj.properties
            if p.name not in ("ItemID", "OwnerInventory", "LastAutoDurabilityDecreaseTime", "ItemVersion")}


def test_a_dino_with_everything(placer: Placer, stored):
    spec = DinoSpec(RAPTOR, HERE, base_points={"HEALTH": 12, "MELEE_DAMAGE": 7}, tamed_points={"STAMINA": 3},
                    mutated_points={"HEALTH": 4, "WEIGHT": 20}, owner=OWNER, name="Full", is_female=True,
                    imprint_pct=62.5, imprinter_name="Somebody", neutered=True,
                    gene_traits=["InheritHealthRobust[2]", "Swimmer[0]"], mutations_male=3, mutations_female=9,
                    inventory=[ItemSpec(WOOD, 100), ItemSpec(SADDLE, raw_stats={1: 5000}, equipped=True,
                                                             quality_index=4, rating=7.5)])
    result = placer.place(spec)
    assert result.ok
    save = stored()
    dino = TamedDino(result.placed[0].uuid, save=save)
    stats = dino.stats
    assert stats.current_level == spec.total_level == 1 + 19 + 3 + 24
    assert stats.object.get_property_value("BaseCharacterLevel") == 1 + 19 + 24
    assert (stats.mutated_stat_points.health, stats.mutated_stat_points.weight) == (4, 20)
    assert dino.percentage_imprinted == pytest.approx(62.5)
    assert dino.object.get_property_value("ImprinterName") == "Somebody"
    assert [str(t) for t in dino.gene_traits] == spec.gene_traits
    assert dino.object.get_property_value("RandomMutationsMale") == 3
    assert dino.object.get_property_value("RandomMutationsFemale") == 9
    assert dino.neutered and dino.tamed_name == "Full" and dino.owning_team == OWNER.team

    wood, = dino.inventory.items.values()
    assert wood.object.blueprint == WOOD and wood.quantity == 100
    saddle = InventoryItem(dino.inventory.equipped_items[0], save)
    assert saddle.object.blueprint == SADDLE and saddle.owner_inv_uuid == dino.inv_uuid
    assert _values(saddle.object) == {"bEquippedItem": True, ("ItemStatValues", 1): 5000, "ItemQualityIndex": 4,
                                      "ItemRating": 7.5, "SavedDurability": 1.0}


def test_a_baby(placer: Placer, stored):
    result = placer.place(DinoSpec(RAPTOR, HERE, level=10, owner=OWNER, baby_age=0.3, imprint_pct=20,
                                   mutated_points={"FOOD": 2}))
    assert result.ok and type(result.placed[0]) is TamedBaby
    baby = TamedBaby(result.placed[0].uuid, save=stored())
    assert baby.percentage_matured == pytest.approx(30) and baby.percentage_imprinted == pytest.approx(20)
    assert baby.stats.current_level == 12
    grown = placer.place(DinoSpec(RAPTOR, HERE, level=10, owner=OWNER, baby_age=1)).placed[0]
    assert type(grown) is TamedDino and not grown.object.has_property("bIsBaby")


def test_items_locks_and_switches(placer: Placer, classes: dict, stored):
    items = [ItemSpec(WOOD), ItemSpec(RIFLE), ItemSpec(SADDLE, is_blueprint=True, durability_pct=50),
             ItemSpec(WOOD, 7, is_blueprint=True), ItemSpec(RIFLE, custom_name="Named", raw_stats={2: 1, 3: 65535})]
    box, generator = classes["StorageBox_Huge_C"], classes["ElectricGenerator_C"]
    result = placer.place([
        StructureSpec(box, HERE, owner=OWNER, items=items, locked=True, max_health=5000, health_pct=50),
        StructureSpec(generator, HERE, owner=OWNER, powered=False, locked=False),
        StructureSpec(generator, HERE, owner=OWNER, powered=True)])
    assert result.ok
    api = StructureApi(stored())
    box, off, on = (api.get_by_id(s.object.uuid) for s in result.placed)
    assert box.is_locked is True and off.is_locked is False
    assert (off.is_activated, on.is_activated) == (False, True)
    assert box.owner.tribe_id == OWNER.team and (box.max_health, box.current_health) == (5000, 2500)
    assert box.item_count == len(items)
    assert [(i.object.blueprint, _values(i.object)) for i in box.inventory.items.values()] == [
        (WOOD, {}),
        (RIFLE, {"SavedDurability": 1.0}),
        (SADDLE, {"SavedDurability": 0.5, "bIsBlueprint": True, "bAllowEquppingItem": False}),
        (WOOD, {"ItemQuantity": 7, "bIsBlueprint": True}),
        (RIFLE, {"SavedDurability": 1.0, "CustomItemName": "Named",
                 ("ItemStatValues", 2): 1, ("ItemStatValues", 3): 65535})]


def test_a_sign(placer: Placer, classes: dict, stored):
    result = placer.place(StructureSpec(classes["Sign_Wall_Metal_C"], HERE, owner=OWNER, sign_text="Welcome, é"))
    assert result.ok
    assert StructureApi(stored()).get_by_id(result.placed[0].object.uuid).text == "Welcome, é"


def test_raw_properties_keep_their_type(placer: Placer, classes: dict, stored):
    box = classes["StorageBox_Huge_C"]
    result = placer.place(StructureSpec(box, HERE, properties={
        "BoxName": "Vault", "MaxHealth": 1234, "StructureID": 7, "Extra": ("UInt32Property", struct.pack("<I", 9)),
        "MyInventoryComponent": 5, "Nothing": None}))
    assert result.skipped == {0: ["properties.MyInventoryComponent", "properties.Nothing"]}
    obj = stored().get_game_object_by_id(result.placed[0].object.uuid)
    assert obj.get_property_value("BoxName") == "Vault" and obj.get_property_value("Extra") == 9
    assert obj.get_property_value("MaxHealth") == 1234.0
    types = {p.name: p.type for p in obj.properties}
    assert (types["MaxHealth"], types["StructureID"]) == ("Float", "UInt32")
    assert obj.get_property_value("StructureID") == 7
    assert obj.get_property_value("MyInventoryComponent").value


def test_a_dino_in_a_cryopod(placer: Placer, classes: dict, stored):
    pod = ItemSpec(CRYOPOD, cryopod=DinoSpec(RAPTOR, level=30, mutated_points={"HEALTH": 6}, name="Podded",
                                             owner=OWNER, gene_traits=["Swimmer[1]"]))
    result = placer.place(StructureSpec(classes["StorageBox_Huge_C"], HERE, owner=OWNER, items=[pod]))
    assert result.ok
    save = stored()
    item, = StructureApi(save).get_by_id(result.placed[0].object.uuid).inventory.items.values()
    dino = Cryopod(item.object.uuid, save).dino
    assert (dino.tamed_name, dino.stats.current_level) == ("Podded", 36)
    assert [str(t) for t in dino.gene_traits] == ["Swimmer[1]"]
    assert not save.is_in_db(dino.uuid), "it is in the pod, not in the world too"


def test_a_base_with_items_and_a_dino(placer: Placer, classes: dict, stored):
    base = BaseSpec([StructureSpec(classes["Floor_Metal_C"], HERE, key="floor"),
                     StructureSpec(classes["StorageBox_Huge_C"], HERE, key="box", items=[ItemSpec(WOOD, 5)], locked=True)],
                    keystone="floor", owner=OWNER,
                    dinos=[DinoSpec(RAPTOR, HERE, level=5, inventory=[ItemSpec(WOOD, 3)])])
    result = placer.place(base)
    assert result.ok
    save = stored()
    box = StructureApi(save).get_by_id(result.keys[0]["box"])
    assert box.is_locked and box.owner.tribe_id == OWNER.team
    assert [i.quantity for i in box.inventory.items.values()] == [5]


def test_what_a_save_cannot_take_is_named(placer: Placer, classes: dict):
    box, floor = classes["StorageBox_Huge_C"], classes["Floor_Metal_C"]
    egg = "/Game/PrimalEarth/Test/PrimalItemConsumable_Egg_Raptor_Fertilized.PrimalItemConsumable_Egg_Raptor_Fertilized_C"
    turret = classes["StructureTurretTek_C"]
    assert placer.check([
        StructureSpec(floor, HERE, items=[ItemSpec(WOOD)], locked=True, powered=False, sign_text="hi"),
        StructureSpec(box, HERE, items=[ItemSpec(RIFLE, quality=5), ItemSpec(SADDLE, equipped=True), ItemSpec(egg)]),
        StructureSpec(turret, HERE, items=[ItemSpec(WOOD)] * 6),
        DinoSpec(RAPTOR, HERE, owner=OWNER, passive=True, inventory=[
            ItemSpec(SADDLE, equipped=True), ItemSpec(SADDLE, equipped=True), ItemSpec(RIFLE, equipped=True)]),
        DinoSpec(RAFT, HERE, owner=OWNER, inventory=[ItemSpec(WOOD)]),
        StructureSpec(box, HERE, items=[ItemSpec(CRYOPOD, 2, cryopod=DinoSpec(
            RAPTOR, owner=OWNER, inventory=[ItemSpec(WOOD)]))]),
    ]) == {
        0: ["items (no inventory)", "locked (no lock)", "powered (no switch)", "sign_text (not a sign)"],
        1: ["items.blueprint (fertilized egg)", "items.equipped", "items.quality"],
        2: ["items (only 5 fit)"],
        3: ["passive", "inventory.equipped"],
        4: ["inventory (not known for this species)"],
        5: ["items.cryopod.inventory", "items.quantity"],
    }


def test_what_was_named_is_left_out_and_the_rest_is_placed(placer: Placer, classes: dict):
    result = placer.place([
        StructureSpec(classes["Floor_Metal_C"], HERE, items=[ItemSpec(WOOD)], locked=True),
        StructureSpec(classes["StructureTurretTek_C"], HERE, items=[ItemSpec(WOOD)] * 6),
        DinoSpec(RAPTOR, HERE, owner=OWNER, inventory=[ItemSpec(SADDLE, equipped=True), ItemSpec(SADDLE, equipped=True)])])
    floor, turret, dino = result.placed
    assert floor.is_locked is None and turret.item_count == 5
    assert len(dino.inventory.equipped_items) == 1 and len(dino.inventory.items) == 1


@pytest.mark.parametrize("spec, message", [
    (DinoSpec(RAPTOR, HERE, inventory=[ItemSpec(WOOD)]), "needs an owner"),
    (DinoSpec(RAPTOR, HERE, gene_traits=["Nonsense[1]"]), "Nonsense"),
    (DinoSpec(RAPTOR, HERE, mutated_points={"HEALTH": 256}), "255"),
    (DinoSpec(RAPTOR, HERE, owner=OWNER, inventory=[ItemSpec(WOOD, 0)]), "quantity"),
    (DinoSpec(RAPTOR, HERE, owner=OWNER, inventory=[ItemSpec(RIFLE, raw_stats={2: 70000})]), "65535"),
])
def test_a_wrong_spec_writes_nothing(placer: Placer, save: AsaSave, spec: DinoSpec, message: str):
    before = len(save.save_context.actor_transforms)
    with pytest.raises(ValueError, match=message):
        placer.place(spec)
    assert len(save.save_context.actor_transforms) == before
