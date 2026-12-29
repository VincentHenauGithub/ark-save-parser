import json
from uuid import UUID

from arkparse import AsaSave
from arkparse.logging.ark_save_logger import ArkSaveLogger
from arkparse.enums import ArkEquipmentStat
from arkparse.classes.equipment import Armor as ArmorBps, Shields as ShieldBps, Saddles as SaddleBps, Weapons, Tools, Mek, ArmaDoggoGear as Arma

from .__equipment import Equipment
from .__game_stats import game_base, game_scale, raw_value
from ...utils.json_utils import DefaultJsonEncoder

_LOGGED_WARNINGS = set()

# Durability gained per internal stat point, as a fraction of the base durability. Only for classes missing from the
# game's own table (__game_stats).
DURABILITY_SCALE = 0.00025
# Tek armor scales less (cursed tek gloves at 3947 show 462 durability, tek
# pants at 2316 show 395, both from a base of 300).
TEK_ARMOR_DURABILITY_SCALE = 0.000137


class EquipmentWithDurability(Equipment):
    durability: float = 0

    @staticmethod
    def durability_scale(bp: str) -> float:
        known = game_scale(bp, ArkEquipmentStat.DURABILITY.value)
        if known is not None:
            return known
        if bp in ArmorBps.tek.all_bps or bp in ArmorBps.cursed_tek.all_bps:
            return TEK_ARMOR_DURABILITY_SCALE
        return DURABILITY_SCALE

    @staticmethod
    def get_default_dura(bp: str) -> float:
        known = game_base(bp, ArkEquipmentStat.DURABILITY.value)
        if known:
            return known
        if bp in ArmorBps.chitin.all_bps:
            return 50
        elif bp in ArmorBps.ghillie.all_bps or bp in ArmorBps.leather.all_bps or bp in ArmorBps.desert.all_bps:
            return 45
        elif bp in ArmorBps.fur.all_bps or bp in ArmorBps.arctic.all_bps:
            return 125
        elif bp in ArmorBps.cloth.all_bps:
            return 25
        elif bp in ArmorBps.riot.all_bps or bp in ArmorBps.cursed_riot.all_bps  or bp in ArmorBps.flak.all_bps or bp in ArmorBps.cursed_flak.all_bps:
            return 120
        elif bp in ArmorBps.tek.all_bps or bp in ArmorBps.cursed_tek.all_bps:
                    return 300
        elif bp in [ArmorBps.scuba.pants, Mek.transformer]:
            return 50
        elif bp in [ArmorBps.scuba.chest, ArmorBps.scuba.flippers, ArmorBps.scuba.goggles]:
            return 45
        elif bp in ArmorBps.hazard.all_bps:
            return 85.5
        elif bp == ShieldBps.metal:
            return 1250
        elif bp in [ShieldBps.riot, ShieldBps.tek]:
            return 2300
        elif bp == ShieldBps.wood:
            return 350
        elif bp == ArmorBps.misc.gas_mask:
            return 50
        elif bp == ArmorBps.misc.miners_helmet:
            return 120
        elif bp == ArmorBps.misc.night_vision_goggles:
            return 45
        elif bp in [SaddleBps.tapejara_tek, SaddleBps.rex_tek, SaddleBps.mosa_tek, SaddleBps.megalodon_tek,
                    SaddleBps.rock_drake_tek]:
            return 120
        elif bp == SaddleBps.mole_rat:
            return 500
        elif bp in SaddleBps.all_bps:
            return 100
        elif bp in [Weapons.advanced.compound_bow, Weapons.cursed.compound_bow]:
            return 55
        elif bp in [Weapons.primitive.sword, Weapons.cursed.sword]:
            return 70
        elif bp == Tools.prod:
            return 10
        elif bp == Weapons.primitive.bow:
            return 50
        elif bp in [Weapons.primitive.crossbow, Weapons.advanced.fabricated_crossbow, Weapons.cursed.crossbow]:
            return 100
        elif bp in [Tools.harpoon, Weapons.cursed.harpoon]:
            return 100
        elif bp == Weapons.advanced.mining_drill:
            return 700
        elif bp in [Weapons.advanced.tek_claws, Weapons.advanced.tek_sword, Weapons.advanced.tek_grenade_launcher,
                    Weapons.advanced.tek_spear]:
            return 140
        elif bp in [Weapons.advanced.charge_lantern, Weapons.primitive.shotgun, Weapons.advanced.fabricated_shotgun, Weapons.cursed.fabricated_shotgun]:
            return 300
        elif bp in [Weapons.advanced.longneck, Weapons.cursed.longneck, Weapons.advanced.fabricated_sniper, Weapons.cursed.fabricated_sniper]:
            return 70
        elif bp in [Weapons.advanced.chainsaw, Weapons.cursed.chainsaw]:
            return 80
        elif bp in [Weapons.primitive.simple_pistol, Weapons.advanced.fabricated_pistol, Weapons.cursed.fabricated_pistol, Weapons.advanced.hand_cannon]:
            return 60
        elif bp == Weapons.advanced.rocket_launcher:
            return 120
        elif bp in [Weapons.advanced.tek_rifle, Weapons.cursed.tek_rifle]:
            return 80
        elif bp in [Weapons.gathering.sickle, Weapons.gathering.metal_hatchet, Weapons.gathering.metal_pick, 
                    Weapons.gathering.stone_hatchet, Weapons.gathering.stone_pick, Weapons.gathering.fishing_rod,
                    Weapons.advanced.assault_rifle, Weapons.primitive.slingshot, Weapons.primitive.stone_club,
                    Weapons.primitive.pike, Weapons.primitive.lance, Weapons.advanced.flamethrower, Weapons.primitive.torch,
                    Weapons.cursed.metal_hatchet, Weapons.cursed.metal_pick, Weapons.cursed.assault_rifle,
                    Weapons.cursed.pike, Weapons.cursed.flamethrower, Weapons.cursed.tek_sword, Weapons.primitive.whip]  or bp in Arma.all_bps or bp in Arma.gear:
            return 40
        elif bp == Tools.climb_pick:
            return 65
        elif bp == Mek.shield or bp == Mek.cannon or bp == Mek.missile_pod:
            return 5000
        else:
            if bp not in _LOGGED_WARNINGS:
                _LOGGED_WARNINGS.add(bp)
                ArkSaveLogger.warning_log(f"No durability found for {bp}, using default value of 1")
            return 1

    def __init_props__(self):
        super().__init_props__()
            
        dura = self.object.get_property_value("ItemStatValues", position=ArkEquipmentStat.DURABILITY.value, default=0)
        self.durability = self.get_actual_value(ArkEquipmentStat.DURABILITY, dura)

    def __init__(self, uuid: UUID = None, save: AsaSave = None):
        super().__init__(uuid, save=save)

    def get_average_stat(self, __stats = []) -> float:
        return super().get_average_stat(__stats + [self.get_internal_value(ArkEquipmentStat.DURABILITY)])
    
    def get_implemented_stats(self) -> list:
        return [ArkEquipmentStat.DURABILITY]

    def get_internal_value(self, stat: ArkEquipmentStat) -> int:
        if stat == ArkEquipmentStat.DURABILITY:
            d = EquipmentWithDurability.get_default_dura(self.object.blueprint)
            return raw_value(self.durability, d, EquipmentWithDurability.durability_scale(self.object.blueprint))
        else:
            raise ValueError(f"Stat {stat} is not valid for {self.class_name}")
        
    def __str__(self):
        return f"dura: {int(self.durability)} -" + super().__str__()
        
    def get_actual_value(self, stat: ArkEquipmentStat, internal_value: int) -> float:
        if stat == ArkEquipmentStat.DURABILITY:
            d = EquipmentWithDurability.get_default_dura(self.object.blueprint)
            value = d * (EquipmentWithDurability.durability_scale(self.object.blueprint)*internal_value + 1)
            return value
        else:
            raise ValueError(f"Stat {stat} is not valid for {self.class_name}")
        
    def set_stat(self, stat: ArkEquipmentStat, value: float):
        if stat == ArkEquipmentStat.DURABILITY:
            self.__set_durability(value)
        else:
            raise ValueError(f"Stat {stat} is not valid for {self.class_name}")

    def __set_durability(self, durability: float):
        self.durability = durability
        clipped = self._set_internal_stat_value(self.get_internal_value(ArkEquipmentStat.DURABILITY), ArkEquipmentStat.DURABILITY)
        if clipped:
            self.durability = self.get_actual_value(ArkEquipmentStat.DURABILITY, 65535)
            ArkSaveLogger.warning_log(f"Durability value clipped to {self.durability} for {self.object.blueprint}")

    def _get_stat_for_rating(self, stat: ArkEquipmentStat, rating: float, multiplier: float) -> float:
        if stat == ArkEquipmentStat.DURABILITY:
            return round(rating / multiplier, 1)
        else:
            return super()._get_stat_for_rating(stat, rating, multiplier)

    def to_json_obj(self):
        json_obj = super().to_json_obj()

        # Grab already set properties
        json_obj["Durability"] = self.durability

        # Grab implemented stats if they exists
        implemented_stats = self.get_implemented_stats()
        if implemented_stats is not None:
            json_obj["ImplementedStats"] = implemented_stats

        return json_obj

    def to_json_str(self):
        return json.dumps(self.to_json_obj(), default=lambda o: o.to_json_obj() if hasattr(o, 'to_json_obj') else None, indent=4, cls=DefaultJsonEncoder)
