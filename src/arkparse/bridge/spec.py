"""What to create in the world, independent of how it gets there.

The same specs feed two backends (see `place.py`):

- **offline**: arkparse writes them into a save file (stop the server, edit, upload);
- **live**: the ArkparseBridge server mod spawns them in the running world (`client.py`).

Specs are plain data. `to_json()` gives the full form (used for chunked payloads);
`DinoSpec.to_args()` gives the short ``key=value`` form that fits on one console line.
The mod's own arguments are described in asyncapi.md.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

Vec3 = Tuple[float, float, float]

STAT_NAMES = ("HEALTH", "STAMINA", "TORPIDITY", "OXYGEN", "FOOD", "WATER", "TEMPERATURE",
              "WEIGHT", "MELEE_DAMAGE", "MOVEMENT_SPEED", "FORTITUDE", "CRAFTING_SPEED")
MAX_POINTS_PER_STAT = 255


def _clean(value: Any) -> Any:
    """Drop None and empty values; enums become their value, floats are rounded."""
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            v = _clean(v)
            if v is None or v == [] or v == {} or v is False:
                continue
            out[str(k.value if isinstance(k, Enum) else k)] = v
        return out
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    if isinstance(value, float):
        return round(value, 3)
    return value


def stat_names(points: Optional[Mapping[Any, int]], keep_zero: bool = False) -> Dict[str, int]:
    """{ArkStat.HEALTH: 10} or {"health": 10} -> {"HEALTH": 10}; zeros are dropped
    unless `keep_zero` (a change that sets a stat back to 0)."""
    out: Dict[str, int] = {}
    for k, v in (points or {}).items():
        name = (k.name if isinstance(k, Enum) else str(k)).upper()
        if name not in STAT_NAMES:
            raise ValueError(f"Unknown stat {k!r}; expected one of {', '.join(STAT_NAMES)}")
        if v or keep_zero:
            out[name] = int(v)
    return out


def ark_stats(points: Mapping[str, int]) -> Dict[Any, int]:
    """{"HEALTH": 10} -> {ArkStat.HEALTH: 10} (for the offline backend)."""
    from arkparse.enums import ArkStat
    return {ArkStat[k]: v for k, v in points.items()}


class _Spec:
    def to_json(self) -> Dict[str, Any]:
        return _clean(asdict(self))


@dataclass
class Transform(_Spec):
    """World position (Unreal units) and rotation as a unit quaternion."""
    x: float
    y: float
    z: float
    qx: float = 0.0
    qy: float = 0.0
    qz: float = 0.0
    qw: float = 1.0

    @staticmethod
    def at(x: float, y: float, z: float, yaw: float = 0.0) -> "Transform":
        half = math.radians(yaw) / 2
        return Transform(float(x), float(y), float(z), 0.0, 0.0, math.sin(half), math.cos(half))

    @property
    def position(self) -> Vec3:
        return (self.x, self.y, self.z)

    @property
    def yaw(self) -> float:
        """Heading in degrees (exact for yaw-only rotations)."""
        siny = 2 * (self.qw * self.qz + self.qx * self.qy)
        cosy = 1 - 2 * (self.qy * self.qy + self.qz * self.qz)
        return math.degrees(math.atan2(siny, cosy))

    @property
    def is_yaw_only(self) -> bool:
        return abs(self.qx) < 1e-6 and abs(self.qy) < 1e-6


class Ground(str, Enum):
    """How the live backend treats a spec's z."""
    EXACT = "exact"        # use z as given
    SNAP = "snap"          # trace down from z + 2000 and stand on the first surface
    DROP = "drop"          # spawn at z and let the game settle it


@dataclass
class Owner(_Spec):
    """Who owns a dino or structure. `team` is the targeting team: the tribe id, or the
    player id of a solo player."""
    team: int
    player_id: Optional[int] = None
    player_name: Optional[str] = None
    tribe_name: Optional[str] = None


def class_path(blueprint: str) -> str:
    """The loadable class path the mod needs: ``/Game/A/B.B`` or ``/Game/A/B`` -> ``/Game/A/B.B_C``.
    Save blueprints usually lack the ``_C``; paths that have it are returned unchanged."""
    bp = blueprint.strip()
    if "." not in bp.rsplit("/", 1)[-1]:
        bp = f"{bp}.{bp.rsplit('/', 1)[-1]}"
    return bp if bp.endswith("_C") else bp + "_C"


EQUIPMENT_STATS = {"ARMOR": 1, "DURABILITY": 2, "DAMAGE": 3,
                   "HYPOTHERMAL_RESISTANCE": 5, "HYPERTHERMAL_RESISTANCE": 7}   # ArkEquipmentStat


def item_raw_stats(blueprint: str, stats: Mapping[Any, float]) -> Dict[int, int]:
    """In-game equipment values (armor 120.5, damage 250 %, ...) -> raw ``ItemStatValues``
    by index: the inverse of arkparse's ``get_actual_value``, with the same per-blueprint
    defaults. Keys are ArkEquipmentStat members or their names."""
    from arkparse.object_model.equipment.__equipment_with_armor import EquipmentWithArmor
    from arkparse.object_model.equipment.__equipment_with_durability import EquipmentWithDurability
    from arkparse.object_model.equipment.weapon import Weapon
    from arkparse.object_model.equipment.__armor_defaults import _get_default_hypoT, _get_default_hyperT
    from arkparse.object_model.equipment.__game_stats import raw_value

    out: Dict[int, int] = {}
    for key, value in stats.items():
        name = getattr(key, "name", str(key)).upper()
        if name not in EQUIPMENT_STATS:
            raise ValueError(f"unknown equipment stat {key!r}; use {sorted(EQUIPMENT_STATS)}")
        v = float(value)
        if name == "ARMOR":
            d = EquipmentWithArmor.get_default_armor(blueprint)
            raw = raw_value(v, d, EquipmentWithArmor.armor_scale(blueprint))
        elif name == "DURABILITY":
            d = EquipmentWithDurability.get_default_dura(blueprint)
            raw = raw_value(v, d, EquipmentWithDurability.durability_scale(blueprint))
        elif name == "DAMAGE":
            raw = raw_value(v, 100.0, Weapon.damage_multiplier(blueprint) / 100)
        else:
            d = (_get_default_hypoT if name == "HYPOTHERMAL_RESISTANCE" else _get_default_hyperT)(blueprint)
            raw = 0 if v == 0 else raw_value(v, d, 0.0002)
        out[EQUIPMENT_STATS[name]] = max(0, min(65535, int(round(raw))))
    return out


@dataclass
class ItemSpec(_Spec):
    """An item in an inventory. `stats` uses ArkEquipmentStat names with in-game values;
    `raw_stats` gives raw ``ItemStatValues`` by index (as a save holds them) and wins over `stats`.
    `quality` is the game's quality roll for a new item (the number crates use; 0 or None =
    plain); explicit stats override what it rolls."""
    blueprint: str
    quantity: int = 1
    is_blueprint: bool = False
    quality: Optional[float] = None
    stats: Dict[str, float] = field(default_factory=dict)
    raw_stats: Dict[int, int] = field(default_factory=dict)
    durability_pct: Optional[float] = None
    custom_name: Optional[str] = None
    equipped: bool = False
    cryopod: Optional["DinoSpec"] = None     # a cryopod holding this dino (live: spawned, then cryo'd)
    quality_index: Optional[int] = None      # 0 Primitive .. 5 Ascendant, set after the stats (mod v0.15)
    rating: Optional[float] = None           # the item rating that goes with them (see exact_item)

    def raw(self) -> Dict[int, int]:
        out = item_raw_stats(self.blueprint, self.stats) if self.stats else {}
        out.update({int(k): int(v) for k, v in self.raw_stats.items()})
        return out

    def to_entry(self) -> str:
        """One entry of the mod's ``items=`` list: ``path,qty,quality,bp,equip,idx:val/idx:val``.
        Cryopods with a dino don't go this way (see `BridgeClient.fill`)."""
        if self.cryopod is not None:
            raise ValueError("a cryopod with a dino is placed with BridgeClient.cryo, not an items= entry")
        bp = class_path(self.blueprint)
        if any(c in bp for c in ",;:"):
            raise ValueError(f"blueprint path can't contain , ; or : ({bp})")
        stats = "/".join(f"{k}:{v}" for k, v in sorted(self.raw().items()))
        fields = [bp, str(int(self.quantity)), _num(self.quality or 0),
                  "1" if self.is_blueprint else "0", "1" if self.equipped else "0", stats]
        if self.quality_index is not None:           # v0.15 mods: exact tier and rating after the stats
            fields += [str(int(self.quality_index)), _num(round(float(self.rating or 0), 3))]
        return ",".join(fields)

    def live_unsupported(self) -> List[str]:
        """Fields the live mod can't set (the save backend can)."""
        return [n for n, v in (("durability_pct", self.durability_pct), ("custom_name", self.custom_name))
                if v is not None]


def items_arg(items: "Sequence[ItemSpec]") -> str:
    return ";".join(i.to_entry() for i in items)


@dataclass
class DinoSpec(_Spec):
    """A dino: everything `dino_factory.generate`, `DinoApi.import_dino` and the
    cryopod functions can set, plus a few live-only flags.

    Give either `level` (points spread at random, like a wild spawn) or exact
    `base_points`. `owner` makes it tamed. Stat dicts use ArkStat names."""
    blueprint: str
    transform: Optional[Transform] = None
    level: Optional[int] = None
    base_points: Dict[str, int] = field(default_factory=dict)
    tamed_points: Dict[str, int] = field(default_factory=dict)
    mutated_points: Dict[str, int] = field(default_factory=dict)
    is_female: Optional[bool] = None
    colors: List[int] = field(default_factory=list)
    owner: Optional[Owner] = None
    name: Optional[str] = None
    imprint_pct: Optional[float] = None
    imprinter_name: Optional[str] = None
    imprinter_id: Optional[str] = None      # their account, as `account` of a player row (mod 0.37)
    baby_age: Optional[float] = None
    neutered: bool = False
    gene_traits: List[str] = field(default_factory=list)
    exact_traits: bool = False      # only `gene_traits`, not the one the game gives most new dinos (mod v0.31; an older one keeps it)
    mutations_male: Optional[int] = None
    mutations_female: Optional[int] = None
    inventory: List[ItemSpec] = field(default_factory=list)
    ground: Ground = Ground.DROP
    boss: bool = False
    passive: bool = False
    tag: Optional[str] = None

    def __post_init__(self) -> None:
        self.base_points = stat_names(self.base_points)
        self.tamed_points = stat_names(self.tamed_points)
        self.mutated_points = stat_names(self.mutated_points)
        if self.level is not None and self.base_points:
            raise ValueError("Give a level or exact base points, not both")
        if self.level is not None and self.level < 1:
            raise ValueError("Level starts at 1")
        for pts in (self.base_points, self.tamed_points):
            if any(not 0 <= p <= MAX_POINTS_PER_STAT for p in pts.values()):
                raise ValueError(f"Stat points go from 0 to {MAX_POINTS_PER_STAT}")
        if (self.tamed_points or self.name or self.passive or self.imprint_pct) and self.owner is None:
            raise ValueError("Tamed points, a name, imprint and passive need an owner (a tamed dino)")
        if len(self.colors) > 6 or any(not 0 <= c <= 255 for c in self.colors):
            raise ValueError("Up to six color ids from 0 to 255")
        if self.imprint_pct is not None and not 0 <= self.imprint_pct <= 100:
            raise ValueError("Imprint is a percentage from 0 to 100")
        if self.baby_age is not None and not 0 <= self.baby_age <= 1:
            raise ValueError("Baby age goes from 0 (newborn) to 1 (adult)")

    @property
    def total_level(self) -> Optional[int]:
        """Level the dino ends up at, when it's known without the game."""
        if self.base_points:
            base = 1 + sum(self.base_points.values())
        elif self.level is not None:
            base = self.level
        else:
            return None
        return base + sum(self.tamed_points.values()) + sum(self.mutated_points.values())

    def live_unsupported(self) -> List[str]:
        """Fields the live mod doesn't read (the dino spawns without them)."""
        out = [n for n in ("boss", "passive") if getattr(self, n) not in (None, False)]
        if self.transform is not None and not self.transform.is_yaw_only:
            out.append("transform (pitch and roll)")
        if self.ground == Ground.SNAP:
            out.append("ground")
        return out + sorted({f"inventory.{n}" for it in self.inventory for n in it.live_unsupported()})

    def to_args(self) -> Dict[str, str]:
        """The short one-line form used by the P1 `spawn` verb, without the fields `live_unsupported` names."""
        a: Dict[str, str] = {"kind": "dino", "bp": class_path(self.blueprint)}
        if self.transform is not None:
            t = self.transform
            a.update(x=_num(t.x), y=_num(t.y), z=_num(t.z), yaw=_num(t.yaw))
        a.update(dino_change_args(
            level=self.level, base_points=self.base_points, tamed_points=self.tamed_points,
            mutated_points=self.mutated_points, is_female=self.is_female, colors=self.colors,
            owner=self.owner, name=self.name, imprint_pct=self.imprint_pct,
            imprinter_name=self.imprinter_name, imprinter_id=self.imprinter_id, baby_age=self.baby_age, neutered=self.neutered or None,
            mutations_male=self.mutations_male, mutations_female=self.mutations_female))
        if self.tag:
            a["tag"] = self.tag
        if self.gene_traits:
            a["traits"] = traits_arg(self.gene_traits)
        if self.exact_traits:
            a["cleartraits"] = "1"
        # inventory: BridgeClient.spawn_dino fills it with `fill` after the spawn
        return a


def traits_arg(traits: Sequence[Any]) -> str:
    """Gene traits as the save writes them, ``Name[tier]`` (arkparse GeneTrait str()), comma-joined."""
    out = []
    for t in traits:
        text = str(t)
        if "[" not in text or not text.endswith("]") or "," in text:
            raise ValueError(f"gene trait {text!r} is not Name[tier]")
        out.append(text)
    return ",".join(out)


def _num(v: float) -> str:
    """Compact number text: 12.0 -> '12', 0.1234567 -> '0.123457'."""
    if float(v).is_integer():
        return str(int(v))
    return f"{v:.6f}".rstrip("0").rstrip(".")


def _points(points: Mapping[str, int]) -> str:
    return ",".join(f"{k}:{v}" for k, v in stat_names(points, keep_zero=True).items())


def dino_change_args(level: Optional[int] = None, base_points: Optional[Mapping[Any, int]] = None,
                     tamed_points: Optional[Mapping[Any, int]] = None,
                     mutated_points: Optional[Mapping[Any, int]] = None,
                     is_female: Optional[bool] = None, colors: Optional[List[int]] = None,
                     owner: Optional[Owner] = None, name: Optional[str] = None,
                     imprint_pct: Optional[float] = None, imprinter_name: Optional[str] = None,
                     imprinter_id: Optional[str] = None, baby_age: Optional[float] = None, neutered: Optional[bool] = None,
                     mutations_male: Optional[int] = None, mutations_female: Optional[int] = None,
                     **flags: Any) -> Dict[str, str]:
    """The ``key=value`` arguments shared by `spawn` (dino) and `dino` (change one).

    For `dino`, stat dicts change only the stats they name (0 included), so an edit
    sends just what changed; `lvl` re-rolls all wild points.

    `flags` are the one-off actions of the `dino` verb (heal, kill, destroy, wild);
    True becomes "1", False "0", and None is left out."""
    a: Dict[str, str] = {}
    if level is not None:
        a["lvl"] = str(int(level))
    if base_points:
        a["pts"] = _points(base_points)
    if tamed_points:
        a["tpts"] = _points(tamed_points)
    if mutated_points:
        a["mpts"] = _points(mutated_points)
    if is_female is not None:
        a["sex"] = "f" if is_female else "m"
    if colors:
        a["colors"] = ",".join(str(int(c)) for c in colors)
    if owner is not None:
        a["team"] = str(owner.team)
        if owner.player_id is not None:
            a["pid"] = str(owner.player_id)
        if owner.player_name:
            a["pname"] = owner.player_name
        if owner.tribe_name:
            a["tname"] = owner.tribe_name
    if name:
        a["name"] = name
    if imprint_pct is not None:
        a["imprint"] = _num(imprint_pct)
    if imprinter_name:
        a["imprinter"] = imprinter_name
    if imprinter_id is not None:
        a["imprinter_id"] = imprinter_id
    if baby_age is not None:
        a["age"] = _num(baby_age)
    if neutered is not None:
        a["neutered"] = "1" if neutered else "0"
    if mutations_male is not None:                  # the counters: read by mod v0.25 and later
        a["mutm"] = str(int(mutations_male))
    if mutations_female is not None:
        a["mutf"] = str(int(mutations_female))
    for k, v in flags.items():
        if v is None:
            continue
        a[k] = ("1" if v else "0") if isinstance(v, bool) else str(v)
    return a


# --- later phases (data model only; see the design doc) ----------------------------------

@dataclass
class StructureSpec(_Spec):
    """One structure (P1: spawned on its own). `key` names it inside a base (P4)."""
    blueprint: str
    transform: Transform
    key: Optional[str] = None
    owner: Optional[Owner] = None
    max_health: Optional[float] = None
    health_pct: Optional[float] = None
    pin: Optional[int] = None
    locked: Optional[bool] = None
    sign_text: Optional[str] = None
    powered: Optional[bool] = None
    items: List[ItemSpec] = field(default_factory=list)
    properties: Dict[str, Any] = field(default_factory=dict)
    ground: Ground = Ground.EXACT
    tag: Optional[str] = None

    def to_args(self) -> Dict[str, str]:
        """The one-line form of the P1 `spawn kind=structure` verb: placement, owner and tag.
        Health, pins, items, sign text, power and links need later phases."""
        t = self.transform
        if not t.is_yaw_only:
            raise ValueError("P1 structures take a yaw only (no pitch or roll)")
        a: Dict[str, str] = {"kind": "structure", "bp": class_path(self.blueprint),
                             "x": _num(t.x), "y": _num(t.y), "z": _num(t.z), "yaw": _num(t.yaw)}
        if self.owner is not None:
            a["team"] = str(self.owner.team)
            if self.owner.player_id is not None:
                a["pid"] = str(self.owner.player_id)
            if self.owner.player_name:
                a["pname"] = self.owner.player_name
            if self.owner.tribe_name:
                a["tname"] = self.owner.tribe_name
        if self.tag:
            a["tag"] = self.tag
        return a

    def edit_args(self) -> Dict[str, str]:
        """The `structure` verb's change keys for what spawn can't set: health and lock."""
        a: Dict[str, str] = {}
        if self.max_health is not None:
            a["max_health"] = _num(self.max_health)
        if self.health_pct is not None:
            a["health_pct"] = _num(self.health_pct)
        if self.locked is not None:
            a["locked"] = "1" if self.locked else "0"
        if self.sign_text is not None:
            a["text"] = self.sign_text
        return a

    def p1_unsupported(self) -> List[str]:
        """Fields the live mod can't set (v0.7): pin codes (uint32, not writable from Blueprint),
        power, raw properties, `ground` (a structure goes exactly where its transform says), and the item fields `ItemSpec.live_unsupported` names."""
        out = [n for n, v in (("pin", self.pin), ("powered", self.powered),
                              ("properties", self.properties)) if v not in (None, [], {})]
        if self.ground != Ground.EXACT:
            out.append("ground")
        out += sorted({f"items.{n}" for it in self.items for n in it.live_unsupported()})
        return out


class LinkKind(str, Enum):
    """Mirrors basegen's EdgeKind."""
    LINKED = "linked"
    SUPPORT = "support"
    POWER = "power"
    WIRELESS = "wireless"
    SNAP = "snap"


@dataclass
class LinkSpec(_Spec):
    kind: LinkKind
    source: str
    target: str
    channel: Optional[str] = None


@dataclass
class BaseSpec(_Spec):
    """A whole base (P4, experimental live; offline through basegen.emit)."""
    structures: List[StructureSpec]
    links: List[LinkSpec] = field(default_factory=list)
    dinos: List[DinoSpec] = field(default_factory=list)
    owner: Optional[Owner] = None
    keystone: Optional[str] = None
    clear_foliage_radius: Optional[float] = None
    name: Optional[str] = None

    def __post_init__(self) -> None:
        keys = [s.key for s in self.structures]
        if any(k is None for k in keys):
            raise ValueError("Every structure in a base needs a key")
        if len(set(keys)) != len(keys):
            raise ValueError("Structure keys in a base must be unique")
        known = set(keys)
        for link in self.links:
            if link.source not in known or link.target not in known:
                raise ValueError(f"Link {link.source} -> {link.target} names an unknown structure")
        if self.keystone is not None and self.keystone not in known:
            raise ValueError(f"Keystone {self.keystone} is not one of the structures")


# ---- exact items (no random roll) ------------------------------------------------------------------
# The game's quality setting only bounds a random roll (PIE 2026-12-12), so the shop writes exact items:
# every rated stat gets raw = rating / multiplier (arkparse's rating model: rating = mean(raw) * multiplier),
# then the tier and rating are set. PIE: armor 150 written this way reads 150.0 through the game.
QUALITY_TIERS = ["Primitive", "Ramshackle", "Apprentice", "Journeyman", "Mastercraft", "Ascendant"]
QUALITY_RATING = [(0.0, 1.25), (1.25, 2.5), (2.5, 4.5), (4.5, 7.0), (7.0, 10.0), (10.0, 12.0)]   # Ascendant cap: 12
_RATED = {   # kind: (multiplier, ItemStatValues indices that count towards the rating)
    "armor": (0.000760, (1, 2, 5, 7)),        # armor, durability, hypothermal, hyperthermal
    "weapon": (0.000674, (2, 3)),             # durability, damage
    "saddle": (0.000926, (1, 2)),             # armor, durability
    "shield": (0.000519, (1, 2)),
}


def equipment_kind(blueprint: str) -> Optional[str]:
    name = blueprint.rsplit("/", 1)[-1]
    if "Saddle" in name:
        return "saddle"
    if "Shield" in name:
        return "shield"
    if "PrimalItemArmor_" in name:
        return "armor"
    if "PrimalItem_Weap" in name or "PrimalItem_Weapon" in name or "PrimalItem_ChainSaw" in name:
        return "weapon"
    return None


def exact_item(blueprint: str, quality_index: int, rating: Optional[float] = None, quantity: int = 1,
               is_blueprint: bool = False, rng=None, margin: float = 0.1) -> ItemSpec:
    """An item of exactly this tier: a rating inside the tier (random within `margin` of its
    edges unless given) and the raw stats that give that rating. Non-equipment comes back plain, and
    so does Primitive without a rating: the item as it is crafted, with the class's own armor and
    durability (until 2026-12-22 it got a random bonus of up to a third: a Fur Helmet with 150 durability)."""
    import random as _random
    q = max(0, min(5, int(quality_index)))
    kind = equipment_kind(blueprint)
    if kind is None or (q == 0 and rating is None):
        return ItemSpec(blueprint, quantity=quantity, is_blueprint=is_blueprint)
    lo, hi = QUALITY_RATING[q]
    if rating is None:
        span = hi - lo
        rating = (rng or _random).uniform(lo + span * margin, hi - span * margin)
    mult, idxs = _RATED[kind]
    raw = max(0, min(65535, int(round(rating / mult))))
    return ItemSpec(blueprint, quantity=quantity, is_blueprint=is_blueprint, raw_stats={i: raw for i in idxs},
                    quality_index=q, rating=round(float(rating), 3))

