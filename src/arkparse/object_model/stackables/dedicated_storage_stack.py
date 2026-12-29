from typing import Optional
from uuid import UUID, uuid5

from arkparse import AsaSave
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.object_model.stackables.resource import Resource

_CLASS_PREFIX = "BlueprintGeneratedClass "


class DedicatedStorageStack(Resource):
    """What a dedicated storage box holds, as one stack.

    A box has no item objects for its contents: the class and the amount are
    properties of the box itself (SelectedResourceClass and ResourceCount). The
    game's own box and those of the CKF, Cybers Structures and QoL+ mods all
    do it this way.

    `owner_inv_uuid` is the inventory of the box, so its owner is found the same
    way as for any other stack. `uuid` is made up from the box's: there is no such
    object in the save, and removing it can't remove the box. The stack is read
    only; the box itself is `box_uuid`.
    """
    PROPERTY = "SelectedResourceClass"

    box_uuid: UUID

    def __init__(self, box: ArkGameObject, save: AsaSave):
        super().__init__(None, None)
        self.save = save
        self.box_uuid = box.uuid
        self.object = ArkGameObject(uuid=uuid5(box.uuid, self.PROPERTY), blueprint=self.held_class(box))
        self.id_ = None
        self.quantity = self.held_amount(box)
        inventory = box.get_property_value("MyInventoryComponent")
        self.owner_inv_uuid = UUID(inventory.value) if inventory is not None and inventory.value is not None else None

    @staticmethod
    def held_class(box: ArkGameObject) -> Optional[str]:
        """The item class the box is set to, None if it isn't set to any."""
        reference = box.get_property_value(DedicatedStorageStack.PROPERTY)
        value = getattr(reference, "value", None)
        return value.removeprefix(_CLASS_PREFIX) if isinstance(value, str) else None

    @staticmethod
    def held_amount(box: ArkGameObject) -> int:
        """The game leaves the amount out while the box is empty."""
        return box.get_property_value("ResourceCount", default=0)

    @property
    def binary(self):
        raise ValueError(f"The contents of dedicated storage {self.box_uuid} are part of the box: "
                         "they can be read as a stack, not edited")

    def set_quantity(self, quantity: int):
        self.binary  # raises, before the quantity is changed
