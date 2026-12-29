from typing import Dict, List
from uuid import UUID

from arkparse.object_model.stackables import Resource, Ammo, DedicatedStorageStack
from arkparse.object_model.misc.inventory_item import InventoryItem
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.saves.asa_save import AsaSave
from arkparse.parsing import GameObjectReaderConfiguration

from .general_api import GeneralApi
class StackableApi(GeneralApi):
    class Classes:
        RESOURCE = Resource
        AMMO = Ammo

    _DEFAULT_CONFIG = GameObjectReaderConfiguration(
            blueprint_name_filter=lambda name: name is not None and ("Resources/PrimalItemResource" in name or "/PrimalItemConsumable" in name or "PrimalItemAmmo" in name)
    )

    @staticmethod
    def is_applicable_bp(blueprint: str) -> bool:
        return StackableApi._DEFAULT_CONFIG.blueprint_name_filter(blueprint)

    def __init__(self, save: AsaSave):
        config = StackableApi._DEFAULT_CONFIG
        super().__init__(save, config)
    
    def get_all(self, cls: "StackableApi.Classes", config = None, max_workers: int = 4) -> Dict[UUID, InventoryItem]:
        """All stacks, with the contents of each dedicated storage box as one stack
        (a DedicatedStorageStack, whatever `cls` is)."""
        def is_valid(obj: ArkGameObject):
            is_bp = obj.get_property_value("bIsBlueprint")
            is_engram = obj.get_property_value("bIsEngram")
            return not (is_bp or is_engram)

        stacks = super().get_all(cls, valid_filter=is_valid, config=config, max_workers=max_workers)
        return self._with_dedicated_storage(stacks, self.config if config is None else config)

    def _with_dedicated_storage(self, stacks: Dict[UUID, InventoryItem], config: GameObjectReaderConfiguration) -> Dict[UUID, InventoryItem]:
        boxes = self._get_dedicated_storage(config)
        if not boxes:
            return stacks

        # The amount on the box is what the game keeps for it. Should its inventory
        # also hold items of that class, then those are taken to be part of it.
        counted = {(box.owner_inv_uuid, box.blueprint) for box in boxes.values() if box.owner_inv_uuid is not None}
        result = {key: stack for key, stack in stacks.items()
                  if (stack.owner_inv_uuid, stack.blueprint) not in counted}
        result.update(boxes)
        return result

    def _get_dedicated_storage(self, config: GameObjectReaderConfiguration) -> Dict[UUID, DedicatedStorageStack]:
        """The filled boxes whose contents pass the class filter of `config`.

        A config that selects on item properties leaves the boxes out: their
        contents have none.
        """
        if config.property_names or self.save.save_context.get_name_id(DedicatedStorageStack.PROPERTY) is None:
            # Without that name in the save there are no boxes, and the reader
            # would take the unknown property for "no filter".
            return {}

        boxes = self.save.get_game_objects(GameObjectReaderConfiguration(
            uuid_filter=config.uuid_filter,
            property_names=[DedicatedStorageStack.PROPERTY],
            include_hibernated=config.include_hibernated,
        ))
        result = {}
        for box in boxes.values():
            held = DedicatedStorageStack.held_class(box)
            if held is None or DedicatedStorageStack.held_amount(box) <= 0:
                continue
            if config.blueprint_name_filter is not None and not config.blueprint_name_filter(held):
                continue
            stack = DedicatedStorageStack(box, self.save)
            result[stack.uuid] = stack
        return result
    
    def get_by_class(self, cls: "StackableApi.Classes", classes: List[str]) -> Dict[UUID, InventoryItem]:
        config = GameObjectReaderConfiguration(
            blueprint_name_filter=lambda name: name is not None and name in classes
        )

        return self.get_all(cls, config)
    
    def get_count(self, items: Dict[UUID, InventoryItem]) -> int:
        count = 0
        for item in items.values():
            count += item.quantity
        return count

    