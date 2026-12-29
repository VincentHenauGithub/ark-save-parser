import json
from uuid import UUID

from arkparse import AsaSave
from arkparse.enums import ArkEquipmentStat
from arkparse.logging import ArkSaveLogger

from arkparse.classes.equipment import Armor as ArmorBps
from arkparse.classes.equipment import Saddles as SaddleBps
from arkparse.classes.equipment import Shields as ShieldBps
from arkparse.classes.equipment import Mek as MekBps
from arkparse.classes.equipment import ArmaDoggoGear as Arma

from .__equipment_with_durability import EquipmentWithDurability
from .__game_stats import game_base, game_scale, raw_value
from ...utils.json_utils import DefaultJsonEncoder

_LOGGED_WARNINGS = set()

# Armor gained per internal stat point, as a fraction of the base armor.
ARMOR_SCALE = 0.0002
# Tek armor scales less: 0.015% per point (cursed tek gloves at 3947 show
# 286.6 armor, tek pants at 2316 show 242.5, both from a base of 180).
TEK_ARMOR_SCALE = 0.00015


class EquipmentWithArmor(EquipmentWithDurability):
    armor: float = 0

    @staticmethod
    def armor_scale(bp: str) -> float:
        known = game_scale(bp, ArkEquipmentStat.ARMOR.value)
        if known is not None:
            return known
        if bp in ArmorBps.tek.all_bps or bp in ArmorBps.cursed_tek.all_bps:
            return TEK_ARMOR_SCALE
        return ARMOR_SCALE

    @staticmethod
    def get_default_armor(bp: str):
        known = game_base(bp, ArkEquipmentStat.ARMOR.value)
        if known:            # 0 (scuba, gas mask) keeps the neutral 1 below
            return known
        if bp in ArmorBps.chitin.all_bps:
            return 50
        elif bp in ArmorBps.ghillie.all_bps:
            return 32
        elif bp in ArmorBps.leather.all_bps:
            return 20
        elif bp in ArmorBps.desert.all_bps:
            return 40
        elif bp in ArmorBps.fur.all_bps or bp in ArmorBps.arctic.all_bps:
            return 40
        elif bp in ArmorBps.cloth.all_bps:
            return 10
        elif bp in ArmorBps.riot.all_bps or bp in ArmorBps.cursed_riot.all_bps:
            return 115
        elif bp in ArmorBps.flak.all_bps or bp in ArmorBps.cursed_flak.all_bps:
            return 100
        elif bp in ArmorBps.tek.all_bps or bp in ArmorBps.cursed_tek.all_bps:
            return 180
        elif bp in ArmorBps.scuba.all_bps:
            return 1
        elif bp in ShieldBps.all_bps:
            # Shields have no armor rating in-game (durability is their only
            # meaningful stat, see EquipmentWithDurability.get_default_dura), so
            # the armor base is the neutral value of 1.
            return 1
        elif bp in ArmorBps.hazard.all_bps:
            return 65
        elif bp == ArmorBps.misc.gas_mask:
            return 1
        elif bp == ArmorBps.misc.miners_helmet:
            return 120
        elif bp == ArmorBps.misc.night_vision_goggles:
            return 1
        elif bp in [SaddleBps.tapejara_tek, SaddleBps.rex_tek, SaddleBps.mosa_tek, SaddleBps.megalodon_tek,
                    SaddleBps.rock_drake_tek]:
            return 45
        elif bp in [SaddleBps.paracer, SaddleBps.diplodocus, SaddleBps.bronto, SaddleBps.paracer_platform,
                    SaddleBps.archelon, SaddleBps.carbo, SaddleBps.giant_turtle, MekBps.shield] or bp in Arma.all_bps:
            # MekBps.shield is the M.D.S.M. (armor 20 per wiki); the doggo saddle
            # (Arma.all_bps) is a 20-armor saddle.
            return 20
        elif bp in Arma.gear or bp in [MekBps.cannon, MekBps.missile_pod, MekBps.transformer]:
            # The Mek siege cannon / missile pod / transformer provide no passive
            # armor (per wiki), and the companion-dino utility gear has no armor
            # rating (durability-only); use the neutral base of 1.
            return 1
        elif bp == SaddleBps.titanosaur_platform:
            return 1
        elif bp in SaddleBps.all_bps:
            return 25
        else:
            if bp not in _LOGGED_WARNINGS:
                _LOGGED_WARNINGS.add(bp)
                ArkSaveLogger.warning_log(f"No armor found for {bp}, using default value of 1")
            return 1

    def __init_props__(self):
        super().__init_props__()
            
        armor = self.object.get_property_value("ItemStatValues", position=ArkEquipmentStat.ARMOR.value, default=0)
        self.armor = self.get_actual_value(ArkEquipmentStat.ARMOR, armor)

    def __init__(self, uuid: UUID = None, save: AsaSave = None):
        super().__init__(uuid, save=save)

    def get_implemented_stats(self) -> list:
        return super().get_implemented_stats() + [ArkEquipmentStat.ARMOR]

    def get_average_stat(self, __stats = []) -> float:
        return super().get_average_stat(__stats + [self.get_internal_value(ArkEquipmentStat.ARMOR)])

    def get_internal_value(self, stat: ArkEquipmentStat) -> int:
        if stat == ArkEquipmentStat.ARMOR:
            d = EquipmentWithArmor.get_default_armor(self.object.blueprint)
            return raw_value(self.armor, d, EquipmentWithArmor.armor_scale(self.object.blueprint))
        else:
            return super().get_internal_value(stat)
        
    def __str__(self):
        return f"armor: {int(self.armor)} -" + super().__str__()

    def get_actual_value(self, stat: ArkEquipmentStat, internal_value: int) -> float:
        if stat == ArkEquipmentStat.ARMOR:
            d = EquipmentWithArmor.get_default_armor(self.object.blueprint)
            return round(d*(EquipmentWithArmor.armor_scale(self.object.blueprint)*internal_value + 1), 1)
        else:
            return super().get_actual_value(stat, internal_value)
        
    def set_stat(self, stat: ArkEquipmentStat, value: float):
        if stat == ArkEquipmentStat.ARMOR:
            self.__set_armor(value)
        else:
            return super().set_stat(stat, value)
    
    def _get_stat_for_rating(self, stat: ArkEquipmentStat, rating: float, multiplier: float) -> float:
        if stat == ArkEquipmentStat.ARMOR:
            return round(rating / multiplier, 1)
        else:
            return super()._get_stat_for_rating(stat, rating, multiplier)

    def __set_armor(self, armor: float):
        self.armor = armor
        clipped = self._set_internal_stat_value(self.get_internal_value(ArkEquipmentStat.ARMOR), ArkEquipmentStat.ARMOR)
        if clipped:
            self.armor = self.get_actual_value(ArkEquipmentStat.ARMOR, 65535)
            ArkSaveLogger.warning_log(f"Armor value clipped to {self.armor} for {self.object.blueprint}")
        

    def to_json_obj(self):
        json_obj = super().to_json_obj()

        # Grab already set properties
        json_obj["Armor"] = self.armor

        # Grab implemented stats if they exists
        implemented_stats = self.get_implemented_stats()
        if implemented_stats is not None:
            json_obj["ImplementedStats"] = implemented_stats

        return json_obj

    def to_json_str(self):
        return json.dumps(self.to_json_obj(), default=lambda o: o.to_json_obj() if hasattr(o, 'to_json_obj') else None, indent=4, cls=DefaultJsonEncoder)
