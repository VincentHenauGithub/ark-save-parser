from typing import Optional
from uuid import UUID
from pathlib import Path

from arkparse.saves.asa_save import AsaSave
from arkparse.object_model.misc.inventory import Inventory
from arkparse.object_model.ark_game_object import ArkGameObject

from .structure import Structure
from ...parsing import ArkBinaryParser

# Items CurrentItemCount leaves out.
_NOT_COUNTED_FLAGS = ("bIsEngram", "bHideFromInventoryDisplay")


class StructureWithInventory(Structure):
    inventory_uuid: UUID
    item_count: int
    max_item_count: int

    _inventory: Inventory
    _bps_in_inventory: Optional[set[str]] = None

    def __init__(self, uuid: UUID, save: AsaSave, bypass_inventory: bool = False):
        self._inventory = None
        super().__init__(uuid, save=save)
        self.save = save
        
        inv_uuid = self.object.get_property_value("MyInventoryComponent")
        self.inventory_uuid = UUID(inv_uuid.value) if inv_uuid is not None else None
        self.item_count = self.object.get_property_value("CurrentItemCount", default=0)
        self.max_item_count = self.object.get_property_value("MaxItemCount", default=1)

        if self.inventory_uuid is not None and not bypass_inventory:
            self._inventory = Inventory(self.inventory_uuid, save=self.save)

    @property
    def inventory(self) -> Inventory:
        if self._inventory is None and self.inventory_uuid is not None:
            self._inventory = Inventory(self.inventory_uuid, save=self.save)
        return self._inventory
    
    @property
    def open_slots(self) -> int:
        return self.max_item_count - self.item_count
    
    @property
    def is_empty(self) -> bool:
        return self.item_count == 0

    def set_item_quantity(self, quantity: int):
        if self.item_count is None:
            return
        current = self.object.find_property("CurrentItemCount")
        if current is None:
            self.__insert_item_count(quantity)
        else:
            self.binary.replace_u32(current, quantity)
        self.item_count = quantity
        self.update_binary()

    def __insert_item_count(self, quantity: int):
        """Give an empty structure its CurrentItemCount.

        ARK leaves the property out while the count is at its default of 0. In
        every structure that does carry it, it sits directly before MaxItemCount.
        """
        for name in ("CurrentItemCount", "IntProperty"):
            if self.save.save_context.get_name_id(name) is None:
                self.save.add_name_to_name_table(name)

        anchor = self.object.find_property("MaxItemCount")
        if anchor is None:
            raise ValueError(
                f"{self.object.blueprint} ({self.object.uuid}) has no MaxItemCount property "
                "to place CurrentItemCount before")
        self.binary.insert_int_property(anchor.name_position, "CurrentItemCount", quantity)
        self.update_object()

    def count_items(self) -> int:
        """The number of items CurrentItemCount stands for: everything in the
        inventory except engrams and hidden items.

        The stored counter isn't reliable - ARK lets it drift from the contents,
        even below zero - so writes set it from this instead of adjusting it.
        """
        inventory = self.inventory
        if inventory is None or inventory.object is None:
            return 0
        count = 0
        for item_uuid in inventory.item_classes:
            if not self.save.is_in_db(item_uuid):
                continue
            item = self.save.get_game_object_by_id(item_uuid, selected_property_names=_NOT_COUNTED_FLAGS)
            if item is not None and not any(item.get_property_value(flag, False) for flag in _NOT_COUNTED_FLAGS):
                count += 1
        return count

    def add_item(self, item: UUID):
        if self.inventory is None:
            raise ValueError(f"{self.object.blueprint} ({self.object.uuid}) has no inventory")

        if self.count_items() >= self.max_item_count:
            return False

        self.inventory.add_item(item)
        self.set_item_quantity(self.count_items())
        return True
    
    def update_binary(self):
        if self.inventory is not None:
            self.inventory.update_binary()
        super().update_binary()

    def remove_item(self, item: UUID):
        if self.inventory is None:
            return

        self.inventory.remove_item(item)
        self.save.remove_obj_from_db(item)
        self.set_item_quantity(self.count_items())

    def remove_from_save(self, save: AsaSave):
        self._refuse_if_hibernated("removed")
        inventory = self.inventory
        if inventory is not None and inventory.object is not None:
            # item_classes holds exactly the items present in the save.
            for key in list(inventory.item_classes):
                save.remove_obj_from_db(key)
            save.remove_obj_from_db(inventory.object.uuid)
        super().remove_from_save(save)

    def clear_items(self):
        self.set_item_quantity(0)

        for item in self.inventory.items:
            self.save.remove_obj_from_db(item)

        self.inventory.clear_items()
        self.inventory.update_binary()

    def reidentify(self, new_uuid: UUID = None):
        super().reidentify(new_uuid)
        if self.inventory is not None:
            self.inventory.renumber_name(new_number=self.object.get_name_number())
        uuid = new_uuid if new_uuid is not None else self.object.uuid
        self.object = ArkGameObject(uuid=uuid, blueprint=self.object.blueprint, binary_reader=self.binary)

    def store_binary(self, path: Path, prefix: str = "str_"):
        super().store_binary(path, prefix=prefix)
        if self.inventory is None:
            print(f"Structure {self.object.uuid} (class={self.object.blueprint}) has no inventory")
        self.inventory.store_binary(path)
