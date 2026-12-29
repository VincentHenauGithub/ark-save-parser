from typing import Dict, List, Optional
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
    
    @staticmethod
    def _kind_of(blueprint: str) -> type:
        return Ammo if "PrimalItemAmmo" in blueprint else Resource

    def get_all(self, cls: Optional["StackableApi.Classes"] = None, config = None, max_workers: int = 4) -> Dict[UUID, InventoryItem]:
        """The stacks of one kind: AMMO gives the ammunition, RESOURCE everything else
        (resources and consumables). Without `cls` all stacks, each as its own kind.

        The contents of each dedicated storage box come as one stack, a
        DedicatedStorageStack, and go by the class of what is in the box.
        """
        return self._get_stacks(cls, config, max_workers, only_kind=cls if cls in (Ammo, Resource) else None)

    def _get_stacks(self, cls, config, max_workers: int = 4, only_kind: Optional[type] = None) -> Dict[UUID, InventoryItem]:
        types: Dict[UUID, type] = {}

        def is_valid(obj: ArkGameObject):
            if obj.get_property_value("bIsBlueprint") or obj.get_property_value("bIsEngram"):
                return False
            kind = self._kind_of(obj.blueprint)
            if only_kind is not None and kind is not only_kind:
                return False
            types[obj.uuid] = cls or kind
            if type(self.parsed_objects.get(obj.uuid)) is not types[obj.uuid]:
                self.parsed_objects.pop(obj.uuid, None)     # an earlier call asked for it as another type
            return True

        stacks = super().get_all(lambda uuid, save: types[uuid](uuid, save), valid_filter=is_valid, config=config, max_workers=max_workers)
        return self._with_dedicated_storage(stacks, self.config if config is None else config, only_kind)

    def _with_dedicated_storage(self, stacks: Dict[UUID, InventoryItem], config: GameObjectReaderConfiguration,
                                only_kind: Optional[type] = None) -> Dict[UUID, InventoryItem]:
        boxes = {key: box for key, box in self._get_dedicated_storage(config).items()
                 if only_kind is None or self._kind_of(box.blueprint) is only_kind}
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
        """The stacks of these classes, each as a `cls`, also when a class is of the other kind."""
        config = GameObjectReaderConfiguration(
            blueprint_name_filter=lambda name: name is not None and name in classes
        )

        return self._get_stacks(cls, config)
    
    def get_count(self, items: Dict[UUID, InventoryItem]) -> int:
        count = 0
        for item in items.values():
            count += item.quantity
        return count

    