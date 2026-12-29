import copy
from typing import Dict, List, Optional
from uuid import UUID, uuid4
from pathlib import Path
import json
import struct
from importlib.resources import files

from arkparse import Classes
from arkparse import AsaSave
import arkparse.parsing.struct as structs
from arkparse.object_model.stackables import Ammo, Resource
from arkparse.object_model.stackables._stackable import Stackable
from arkparse.object_model.structures import Structure, StructureWithInventory
from arkparse.parsing.struct.actor_transform import ActorTransform
from arkparse.object_model.misc.object_owner import ObjectOwner
from arkparse.logging import ArkSaveLogger
import random

class Base:
    structures: Dict[UUID, Structure]
    location: ActorTransform
    keystone: Structure
    owner: ObjectOwner
    nr_of_turrets: int

    class TurretType:
        AUTO = Classes.structures.placed.turrets.auto
        HEAVY = Classes.structures.placed.turrets.heavy
        TEK = Classes.structures.placed.turrets.tek
        ALL = [AUTO, HEAVY, TEK]

    class GeneratorType:
        TEK = Classes.structures.placed.tek.generator
        ELECTRIC = Classes.structures.placed.metal.generator
        ALL = [TEK, ELECTRIC]

    stack_sizes = {
        Classes.resources.Crafted.gasoline: 100,
        Classes.resources.Basic.element: 100,
        Classes.equipment.ammo.advanced_rifle_bullet: 100,
        Classes.resources.Basic.element_shard: 1000
    }

    def __determine_location(self):
        average_x = 0
        average_y = 0
        average_z = 0
        located = 0

        for _, structure in self.structures.items():
            if structure.location is None:
                ArkSaveLogger.warning_log(f"Structure {structure.uuid} has no location: {structure.location}")
                continue
            located += 1
            average_x += structure.location.x
            average_y += structure.location.y
            average_z += structure.location.z

        if located == 0:
            self.location = None
            return

        average_x /= located
        average_y /= located
        average_z /= located

        self.location = structs.ActorTransform(vector=structs.ArkVector(x=average_x, y=average_y, z=average_z))

    def __init__(self, keystone: UUID = None, structures: Dict[UUID, Structure] = None):
        self.structures = structures
        if self.structures is not None:
            self.__determine_location()
        self.set_keystone(keystone)
        self.__count_turrets()

    def __serialize(self):
        return {
            "location": self.location.as_json(),
            "keystone": str(self.keystone.object.uuid),
            "owner": self.owner.serialize(),
            "nr_of_turrets": self.nr_of_turrets,
        }
    
    def __str__(self):
        return f"Base(keystone={self.keystone.object.uuid}, owner={self.owner}, nr_of_structures={len(self.structures)}, nr_of_turrets={self.nr_of_turrets})"
    
    def __count_turrets(self):
        count = 0
        for _, structure in self.structures.items():
            if structure.object.blueprint in [Classes.structures.placed.turrets.heavy,
                                              Classes.structures.placed.turrets.tek]:
                count += 1
            elif structure.object.blueprint == Classes.structures.placed.turrets.auto:
                count += 0.25
        self.nr_of_turrets = count

    def set_keystone(self, keystone: UUID):
        if keystone is not None:
            self.keystone = self.structures[keystone]
            self.location = self.keystone.location
            self.owner = self.keystone.owner
        else:
            self.keystone = None
            self.owner = None

    def _refuse_if_hibernated(self, action: str):
        hibernated = [uuid for uuid, structure in self.structures.items() if structure.is_hibernated]
        if hibernated:
            # Checked first, so that the base is not left half changed.
            raise ValueError(f"Cannot {action}: {len(hibernated)} of its structures are in the hibernation store "
                             f"(read only), e.g. {hibernated[0]}")

    def move_to(self, new_location: ActorTransform, save: AsaSave = None, yaw: float = None):
        """Move the base so its keystone (or centre) lands on `new_location`. With `yaw`
        (degrees), it is also turned about that point until the keystone faces that way;
        without it, it keeps its heading."""
        from arkparse.basegen.geometry import Quat

        if save is not None:
            self._refuse_if_hibernated("move the base in the save")

        turn = None
        if yaw is not None:
            current = Quat.of(self.keystone.location).yaw if self.keystone is not None else 0.0
            turn = Quat.from_yaw(yaw - current)
        pivot = (self.location.x, self.location.y, self.location.z)

        for _, structure in self.structures.items():
            if structure.location is None:
                continue
            # A new transform: the old one is shared with the save context (and,
            # after a reparse, possibly with the previous save).
            moved = copy.copy(structure.location)
            offset = (moved.x - pivot[0], moved.y - pivot[1], moved.z - pivot[2])
            if turn is not None:
                offset = turn.rotate(offset)
                rotated = turn * Quat.of(moved)
                moved.pitch, moved.roll, moved.yaw = rotated.x, rotated.y, rotated.z
            moved.update(new_location.x + offset[0], new_location.y + offset[1], new_location.z + offset[2])
            structure.location = moved

        if save is not None:
            for _, structure in self.structures.items():
                if structure.location is not None:
                    save.modify_actor_transform(structure.object.uuid, structure.location.to_bytes())

        if self.keystone is not None:
            self.location = self.keystone.location
        else:
            self.__determine_location()

    def set_owner(self, new_owner: ObjectOwner):
        self._refuse_if_hibernated("change the owner of the base")
        for uuid, structure in self.structures.items():
            # print(f"Setting owner {new_owner} for structure {structure.object.uuid}")
            structure.owner.replace_self_with(new_owner, structure.binary)
            structure.update_binary()

    def store_binary(self, path: Path):
        self._refuse_if_hibernated("export the base")
        path.mkdir(parents=True, exist_ok=True)
        with open(path / "base.json", "w") as f:
            json.dump(self.__serialize(), f, indent=4)
        for _, structure in self.structures.items():
            structure.store_binary(path)

    def set_turret_ammo(self, save: AsaSave, bullets_in_heavy: int = 1, bullets_in_auto: int = 1, shards_in_tek: int = 1):
        amount = 0
        bullet = ""
        turrets = self.get_turrets()
    
        for turret in turrets:
            inventory = turret.inventory
            
            if inventory is None:
                raise Exception(f"{turret.get_short_name()} {turret.object.uuid} has no inventory")
            
            if turret.object.blueprint == Classes.structures.placed.turrets.heavy:
                bullet = Classes.equipment.ammo.advanced_rifle_bullet
                amount = bullets_in_heavy
            elif turret.object.blueprint == Classes.structures.placed.turrets.auto:
                bullet = Classes.equipment.ammo.advanced_rifle_bullet
                amount = bullets_in_auto
            elif turret.object.blueprint == Classes.structures.placed.turrets.tek:
                bullet = Classes.resources.Basic.element_shard
                amount = shards_in_tek

           
            ArkSaveLogger.objects_log(f"Padding {turret.get_short_name()} ({turret.object.uuid}) to {amount} bullets")
            self.__set_new_inventory(save, turret, bullet, amount)

            # Correct NumBullets prop
            prop = turret.object.find_property("NumBullets")
            if prop is not None:
                turret.binary.replace_u32(prop, amount)

            ArkSaveLogger.objects_log(f"Updating {turret.get_short_name()} and inventory in database")
            turret.update_binary()

        return len(turrets)
    
    def set_fuel_in_generators(self, save: AsaSave, nr_of_element: int = 1, nr_of_gasoline: int = 1) -> int:
        amount = 0
        generators: List[StructureWithInventory] = self.get_generators()

        for generator in generators:
            if not generator.inventory:
                raise Exception(f"Generators must have inventory!")
            
            # Reset the generators last checked fuel time to the current game time to prevent them from running out of fuel instantly
            generator.binary.replace_double(generator.object.find_property("LastCheckedFuelTime"), save.save_context.game_time)
            item_class = None
            if generator.object.blueprint == Classes.structures.placed.metal.generator:
                item_class = Classes.resources.Crafted.gasoline
                amount = nr_of_gasoline
            elif generator.object.blueprint == Classes.structures.placed.tek.generator:
                item_class = Classes.resources.Basic.element
                amount = nr_of_element

            ArkSaveLogger.objects_log(f"Adding fuel to generator {generator.object.uuid} (type={generator.get_short_name()})")
            self.__set_new_inventory(save, generator, item_class, amount)

            ArkSaveLogger.objects_log(f"Updating generator and inventory {generator.object.uuid} in database")
            generator.update_binary()
            generator.inventory.update_binary()

            ArkSaveLogger.objects_log("\n")

        return len(generators)
    
    def get_forcefields(self) -> list[StructureWithInventory]:
        """The base's Tek forcefields (StorageBox_TekShield)."""
        return [s for s in self.structures.values() if s.object.blueprint.endswith("StorageBox_TekShield_C")]

    def set_fuel_in_forcefields(self, save: AsaSave, nr_of_element: int = 50, radius: Optional[int] = None) -> int:
        """Fill every Tek forcefield with `nr_of_element` element and, with `radius`, set its
        shield radius (UserShieldRadiusUnits, the in-game slider). Returns how many."""
        from arkparse.parsing.object_properties import set_properties
        shields = self.get_forcefields()
        for shield in shields:
            if shield.inventory is None:
                raise Exception("Forcefields must have an inventory!")
            self.__set_new_inventory(save, shield, Classes.resources.Basic.element, nr_of_element)
            shield.update_binary()
            shield.inventory.update_binary()
            if radius is not None:
                set_properties(save, shield.object.uuid, UserShieldRadiusUnits=int(radius))
                shield._binary = None
                shield.object = save.get_game_object_by_id(shield.object.uuid)
        return len(shields)

    def switch_on(self, save: AsaSave) -> int:
        """Make the base's turrets, generators and Tek forcefields work from the moment the save loads, whatever
        state the pieces they were made from were in: switched on, turrets on their default targeting and range with
        their bullets counted, and no clock ahead of the save's (a turret that last fired in the future, or fuel
        last checked there). Call it after the ammo and fuel are in. Returns how many it set."""
        from arkparse.parsing.object_properties import encode_property, property_editor
        now = save.save_context.game_time
        turrets = {t.object.uuid for t in self.get_turrets()}
        per_gun = {Classes.structures.placed.turrets.heavy, Classes.structures.placed.turrets.auto,
                   Classes.structures.placed.turrets.tek}
        devices = self.get_turrets() + self.get_generators() + self.get_forcefields() \
            + [s for s in self.structures.values() if s.object.blueprint.endswith("StructureTurretPlant_C")]
        for device in {d.object.uuid: d for d in devices}.values():
            uuid = device.object.uuid
            obj = save.get_game_object_by_id(uuid)
            editor = property_editor(save, save.get_parser_for_game_object(uuid).byte_buffer)
            props = {"bContainerActivated": True}
            if uuid in turrets and obj.blueprint in per_gun and getattr(device, "inventory", None) is not None:
                props["NumBullets"] = sum(i.quantity for i in device.inventory.items.values())
            elif "TurretPlant" not in obj.blueprint:
                props["bHasFuel"] = True
            for name in ("LastCheckedFuelTime", "LastActivatedTime", "LastDeactivatedTime", "LastEnterStasisTime",
                         "LastFireTime", "LastLongReloadStartTime"):
                value = obj.get_property_value(name)
                if isinstance(value, float) and value > now:
                    props[name] = ("DoubleProperty", struct.pack("<d", now))
            for name, value in props.items():
                editor.put(name, encode_property(editor, name, value))
            if uuid in turrets:
                for name in ("AISetting", "RangeSetting"):
                    editor.remove(name)
            save.modify_game_obj(uuid, editor.data)
            device._binary = None
            device.object = save.get_game_object_by_id(uuid)
        return len(devices)

    def get_turrets(self, types: TurretType = TurretType.ALL) -> list[StructureWithInventory]:
        turrets = []
        for _, structure in self.structures.items():
            if structure.object.blueprint in types:
                turrets.append(structure)
        return turrets

    def get_generators(self, types: GeneratorType = GeneratorType.ALL) -> list[StructureWithInventory]:
        generators = []
        for _, structure in self.structures.items():
            if structure.object.blueprint in types:
                generators.append(structure)
        return generators
    
    def set_stack_sizes(self, advanced_rifle_bullet: int = 100, element: int = 100, element_shard: int = 1000, gasoline: int = 100):
        self.stack_sizes[Classes.resources.Crafted.gasoline] = gasoline
        self.stack_sizes[Classes.resources.Basic.element] = element
        self.stack_sizes[Classes.equipment.ammo.advanced_rifle_bullet] = advanced_rifle_bullet
        self.stack_sizes[Classes.resources.Basic.element_shard] = element_shard

    def __create_stack_item(self, save: AsaSave, item_class: str, quantity: int, parent_uuid: UUID) -> Stackable:
        """
        Creates a fuel item of the specified class and quantity.
        """
        stack: Stackable = None
        if item_class == Classes.resources.Crafted.gasoline:
            stack = Resource.generate_from_template(Classes.resources.Crafted.gasoline, save, parent_uuid)
        elif item_class == Classes.resources.Basic.element:
            stack = Resource.generate_from_template(Classes.resources.Basic.element, save, parent_uuid)
        elif item_class == Classes.equipment.ammo.advanced_rifle_bullet:
            stack = Ammo.generate_from_template(Classes.equipment.ammo.advanced_rifle_bullet, save, parent_uuid)
        elif item_class == Classes.resources.Basic.element_shard:
            stack = Resource.generate_from_template(Classes.resources.Basic.element_shard, save, parent_uuid)
        elif "/Resources/PrimalItemResource_" in item_class:
            # Any other resource (sparkpowder for torches, say): the resource template fits them all.
            stack = Resource.generate_from_template(item_class, save, parent_uuid)
        else:
            raise ValueError(f"Unknown fuel item class: {item_class}")

        stack.set_quantity(quantity)
        stack.update_binary()

        return stack
    
    def __set_new_inventory(self, save: AsaSave, structure: StructureWithInventory, item_class: str, quantity: int):
        stack_size = self.stack_sizes.get(item_class)
        space_available = True

        if not stack_size:
            raise ValueError(f"Unknown item class: {item_class}")
        
        previous_items = structure.inventory.items.copy()
        # New stacks belong to the inventory (an item's OwnerInventory), not the structure.
        inventory_uuid = structure.inventory.object.uuid

        # An empty inventory just gets new stacks; otherwise one item is kept to reuse.
        keep = list(previous_items.keys())[0] if previous_items else None
        keep_item = previous_items[keep] if keep is not None else None
        if keep is not None:
            ArkSaveLogger.objects_log(f"Keeping item {keep} in inventory {structure.object.uuid} while adding new items, total original items: {len(previous_items)}")

        try:
            for key, _ in previous_items.items():
                if key != keep:
                    ArkSaveLogger.objects_log(f"Removing item {key} from inventory {structure.object.uuid} to make space for new items")
                    structure.inventory.remove_item(key)
                    save.remove_obj_from_db(key)

            num_full_stacks = quantity // stack_size
            remainder = quantity % stack_size
            keep_reused = False
            if remainder == 0:
                remainder = stack_size
                num_full_stacks = num_full_stacks - 1

            ArkSaveLogger.objects_log(f"Adding {num_full_stacks} full stacks of {item_class} ({stack_size} each) and remainder {remainder} to inventory {structure.object.uuid}")

            if keep_item is not None and keep_item.object.blueprint == item_class:
                ArkSaveLogger.objects_log(f"Reusing kept item {keep_item.object.uuid} for one of the full stacks")
                keep_item: Resource = keep_item
                if keep_item.object.find_property("ItemQuantity") is not None:
                    keep_item.set_quantity(remainder)
                    keep_reused = True

            if remainder > 0 and not keep_reused:
                stack = self.__create_stack_item(save, item_class, remainder, inventory_uuid)
                structure.add_item(stack.object.uuid)

            if keep is not None and not keep_reused:
                ArkSaveLogger.objects_log(f"Removing last original item {keep} in inventory {structure.object.uuid}")
                structure.inventory.remove_item(keep)
                save.remove_obj_from_db(keep)

            for _ in range(num_full_stacks):
                stack = self.__create_stack_item(save, item_class, stack_size, inventory_uuid)
                space_available = structure.add_item(stack.object.uuid)

                if not space_available:
                    break

            if not space_available:
                ArkSaveLogger.objects_log(f"Inventory of {structure.object.uuid} is full at {structure.max_item_count} items, cannot add more ammo")
        except Exception as e:
            ArkSaveLogger.error_log(f"Error while setting new inventory for {structure.get_short_name()} ({structure.object.uuid}): {e}")
            raise e
