"""StackableApi counts what dedicated storage boxes hold (AP-205)."""
import shutil
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from arkparse import AsaSave
from arkparse.api import StackableApi, StructureApi
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.object_model.stackables import Ammo, DedicatedStorageStack, Resource
from arkparse.parsing import GameObjectReaderConfiguration
from arkparse.parsing.ark_property import ArkProperty
from arkparse.parsing.struct.object_reference import ObjectReference

LARGE_SAVE = Path(__file__).parents[3] / "test_data" / "set_1" / "Ragnarok_WP" / "Ragnarok_WP.ark"

RESOURCE = StackableApi.Classes.RESOURCE
AMMO = StackableApi.Classes.AMMO
RESOURCES = "/Game/PrimalEarth/CoreBlueprints/Resources/"
HIDE = RESOURCES + "PrimalItemResource_Hide.PrimalItemResource_Hide_C"
WOOD = RESOURCES + "PrimalItemResource_Wood.PrimalItemResource_Wood_C"
TRAP = "/Game/ScorchedEarth/WeaponPlantSpeciesY/PrimalItemStructure_PlantSpeciesYTrap.PrimalItemStructure_PlantSpeciesYTrap_C"
ARROW = "/Game/PrimalEarth/CoreBlueprints/Weapons/PrimalItemAmmo_ArrowStone.PrimalItemAmmo_ArrowStone_C"
BOX = "/Game/PrimalEarth/StructuresPlus/Misc/DedicatedStorage/BP_DedicatedStorage.BP_DedicatedStorage_C"


def _reference(value) -> ObjectReference:
    reference = ObjectReference()
    reference.type = ObjectReference.TYPE_UUID if isinstance(value, UUID) else ObjectReference.TYPE_PATH
    reference.value = str(value)
    return reference


class MadeUpSave:
    """The few parts of a save that StackableApi reads."""

    def __init__(self, names=("SelectedResourceClass",)):
        self.objects = {}
        self.save_context = SimpleNamespace(get_name_id=lambda name: 1 if name in names else None)

    def add(self, blueprint: str, **properties) -> ArkGameObject:
        obj = ArkGameObject(uuid=uuid4(), blueprint=blueprint)
        obj.properties = [ArkProperty(name, "", 0, 0, value) for name, value in properties.items()]
        self.objects[obj.uuid] = obj
        return obj

    def add_item(self, blueprint: str, quantity: int, inventory: UUID) -> ArkGameObject:
        return self.add(blueprint, ItemQuantity=quantity, OwnerInventory=_reference(inventory))

    def add_box(self, held: str = None, amount: int = None, inventory: UUID = None, blueprint: str = BOX) -> ArkGameObject:
        properties = {"MyInventoryComponent": _reference(inventory or uuid4())}
        if held is not None:
            properties["SelectedResourceClass"] = _reference("BlueprintGeneratedClass " + held)
        if amount is not None:
            properties["ResourceCount"] = amount
        return self.add(blueprint, **properties)

    def get_game_objects(self, config: GameObjectReaderConfiguration):
        return {key: obj for key, obj in self.objects.items()
                if (config.uuid_filter is None or config.uuid_filter(key))
                and (config.blueprint_name_filter is None or config.blueprint_name_filter(obj.blueprint))
                and (not config.property_names or any(obj.has_property(n) for n in config.property_names))}

    def get_game_object_by_id(self, uuid, **_):
        return self.objects[uuid]

    def is_in_db(self, uuid):
        return uuid in self.objects


def _count(save, blueprint: str) -> int:
    api = StackableApi(save)
    return api.get_count(api.get_by_class(RESOURCE, [blueprint]))


@pytest.mark.parametrize("box", [
    BOX,
    "/CKF_Structures/Content/Game_Structures/Utility/DediStorage/CKF_Utility_DedicatedStorage.CKF_Utility_DedicatedStorage_C",
    "/CybersStructures/Misc/DedicatedStorage/DedicatedStorage_CS.DedicatedStorage_CS_C",
    "/QoLPlus/Misc/DedicatedStorage/BP_DedicatedStorage_QoLPlus.BP_DedicatedStorage_QoLPlus_C",
])
def test_boxes_count_next_to_items(box):
    save = MadeUpSave()
    save.add_item(HIDE, 200, uuid4())
    save.add_box(HIDE, 5000, blueprint=box)
    save.add_box(WOOD, 70, blueprint=box)
    assert _count(save, HIDE) == 5200
    assert _count(save, WOOD) == 70
    api = StackableApi(save)
    assert api.get_count(api.get_all(RESOURCE)) == 5270


def test_empty_boxes_count_nothing():
    save = MadeUpSave()
    save.add_box()
    save.add_box(HIDE)
    save.add_box(HIDE, 0)
    assert StackableApi(save).get_all(RESOURCE) == {}


def test_the_filter_looks_at_what_the_box_holds():
    save = MadeUpSave()
    save.add_box(TRAP, 30)
    api = StackableApi(save)
    assert api.get_all(RESOURCE) == {}      # as for a trap in a normal box
    assert _count(save, TRAP) == 30


def test_items_inside_a_box_are_not_counted_twice():
    save = MadeUpSave()
    inventory = uuid4()
    save.add_box(HIDE, 5000, inventory)
    save.add_item(HIDE, 200, inventory)     # part of the 5000
    save.add_item(WOOD, 10, inventory)      # the amount doesn't cover it
    save.add_item(HIDE, 1, uuid4())
    assert _count(save, HIDE) == 5001
    assert _count(save, WOOD) == 10


def test_items_count_when_the_box_has_no_amount():
    save = MadeUpSave()
    inventory = uuid4()
    save.add_box(HIDE, None, inventory)
    save.add_item(HIDE, 200, inventory)
    assert _count(save, HIDE) == 200


def test_a_save_without_boxes_is_not_searched_for_them():
    save = MadeUpSave(names=())
    save.add_item(HIDE, 200, uuid4())
    assert _count(save, HIDE) == 200


def test_a_box_stack_can_be_read_but_not_edited():
    save = MadeUpSave()
    inventory = uuid4()
    box = save.add_box(HIDE, 5000, inventory)
    (key, stack), = StackableApi(save).get_all(RESOURCE).items()
    assert key == stack.uuid
    assert stack.box_uuid == box.uuid
    assert stack.owner_inv_uuid == inventory
    assert stack.uuid not in save.objects   # so removing the stack can't remove the box
    assert stack.to_json_obj()["ItemQuantity"] == 5000
    assert "Hide" in str(stack)
    with pytest.raises(ValueError, match="not edited"):
        stack.set_quantity(1)
    assert stack.quantity == 5000


def _kinds(stacks) -> dict:
    return {stack.blueprint: type(stack) for stack in stacks.values()}


@pytest.mark.parametrize("first", [RESOURCE, AMMO, None])
def test_each_kind_gives_only_its_own_whatever_was_asked_first(first):
    save = MadeUpSave()
    save.add_item(HIDE, 200, uuid4())
    save.add_item(ARROW, 50, uuid4())
    api = StackableApi(save)
    api.get_all(first)
    assert _kinds(api.get_all(RESOURCE)) == {HIDE: Resource}
    assert _kinds(api.get_all(AMMO)) == {ARROW: Ammo}
    assert _kinds(api.get_all()) == {HIDE: Resource, ARROW: Ammo}


def test_a_box_goes_by_the_kind_of_what_it_holds():
    save = MadeUpSave()
    save.add_box(HIDE, 5000)
    save.add_box(ARROW, 300)
    api = StackableApi(save)
    assert _kinds(api.get_all(RESOURCE)) == {HIDE: DedicatedStorageStack}
    assert _kinds(api.get_all(AMMO)) == {ARROW: DedicatedStorageStack}
    assert api.get_count(api.get_all()) == 5300


def test_by_class_gives_what_was_named_also_of_the_other_kind():
    save = MadeUpSave()
    save.add_item(ARROW, 50, uuid4())
    save.add_box(ARROW, 300)
    api = StackableApi(save)
    named = api.get_by_class(RESOURCE, [ARROW])
    assert api.get_count(named) == 350
    assert {type(s) for s in named.values()} == {Resource, DedicatedStorageStack}
    assert {type(s) for s in api.get_all(AMMO).values()} == {Ammo, DedicatedStorageStack}


@pytest.fixture(scope="module")
def save(temp_file_folder: Path):
    path = temp_file_folder / "stackables" / LARGE_SAVE.name
    path.parent.mkdir()
    shutil.copy(LARGE_SAVE, path)
    save = AsaSave(path)
    yield save
    save.close()


def test_a_real_save_counts_its_boxes(save: AsaSave):
    api = StackableApi(save)
    hide = api.get_by_class(RESOURCE, [HIDE])
    in_boxes = {key: s for key, s in hide.items() if isinstance(s, DedicatedStorageStack)}
    assert api.get_count(in_boxes) == 548_559
    assert api.get_count(hide) == 838_499


def test_the_kinds_of_a_real_save_add_up(save: AsaSave):
    api = StackableApi(save)
    ammo, rest, everything = api.get_all(AMMO), api.get_all(RESOURCE), api.get_all()
    assert ammo and rest
    assert not ammo.keys() & rest.keys()
    assert ammo.keys() | rest.keys() == everything.keys()
    assert all("PrimalItemAmmo" in s.blueprint for s in ammo.values())


def test_boxes_are_found_by_owner(save: AsaSave):
    """The way to a total per tribe or player: from the stack to its container."""
    structures = StructureApi(save).get_all_with_inventory()
    containers = {s.inventory_uuid: s for s in structures.values()}
    boxes = {key: s for key, s in StackableApi(save).get_all().items() if isinstance(s, DedicatedStorageStack)}
    assert len(boxes) == 143

    per_tribe, expected = {}, {}
    for stack in boxes.values():
        container = containers[stack.owner_inv_uuid]
        assert container.uuid == stack.box_uuid
        per_tribe[container.owner.tribe_id] = per_tribe.get(container.owner.tribe_id, 0) + stack.quantity
    for structure in structures.values():
        if structure.object.has_property("SelectedResourceClass"):
            tribe = structure.owner.tribe_id
            expected[tribe] = expected.get(tribe, 0) + structure.object.get_property_value("ResourceCount", 0)
    assert per_tribe == expected
    assert len(per_tribe) > 1
