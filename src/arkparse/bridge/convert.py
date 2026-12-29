"""Describe existing arkparse objects as specs, so whatever arkparse generates or reads
from a save can be spawned live (or written into another save) unchanged."""
from __future__ import annotations

from typing import Any, Dict, Optional

from .spec import STAT_NAMES, DinoSpec, Owner, Transform


def transform_of(actor_transform) -> Transform:
    """An arkparse ActorTransform as a spec Transform (quaternion kept as is)."""
    qx, qy, qz, qw = actor_transform.as_quaternion()
    return Transform(actor_transform.x, actor_transform.y, actor_transform.z, qx, qy, qz, qw)


def to_actor_transform(t: Transform):
    """A spec Transform as an arkparse ActorTransform."""
    from arkparse.basegen.geometry import Quat
    return Quat(t.qx, t.qy, t.qz, t.qw).normalised().to_transform(t.position)


def _points(stat_points) -> Dict[str, int]:
    if stat_points is None:
        return {}
    out = {}
    for name in STAT_NAMES:
        v = getattr(stat_points, name.lower(), 0) or 0
        if v:
            out[name] = int(v)
    return out


def owner_of(dino_owner) -> Optional[Owner]:
    """A DinoOwner (or ObjectOwner) as an Owner; None when it has no team."""
    if dino_owner is None:
        return None
    team = getattr(dino_owner, "target_team", None)
    if team is None:
        team = getattr(dino_owner, "tribe_id", None)
    if team is None:
        return None
    return Owner(team=int(team), player_id=getattr(dino_owner, "id_", None),
                 player_name=getattr(dino_owner, "player", None) or getattr(dino_owner, "player_name", None),
                 tribe_name=getattr(dino_owner, "tribe", None) or getattr(dino_owner, "tribe_name", None))


def dino_spec(dino, at: Optional[Transform] = None, tag: Optional[str] = None,
              keep_owner: bool = True) -> DinoSpec:
    """A Dino or TamedDino from a save as a DinoSpec with its exact stats.

    `at` places it elsewhere (default: where it is). Ancestry and the dino id don't
    carry over (see the parity table in the design doc)."""
    from arkparse.object_model.dinos.tamed_dino import TamedDino

    stats = getattr(dino, "stats", None)
    tamed = isinstance(dino, TamedDino)
    owner = owner_of(dino.owner) if tamed and keep_owner else None
    if at is None:
        # The save's actor transform has the rotation; TamedDino.location only has the
        # position (SavedBaseWorldLocation), so ask the save first.
        loc = dino.save.get_actor_transform(dino.object.uuid) if getattr(dino, "save", None) else None
        if loc is None:
            loc = dino.location
            loc = None if loc is None or getattr(loc, "in_cryopod", False) else loc
        at = transform_of(loc) if loc is not None else None

    obj = dino.object
    status = getattr(stats, "object", None)   # imprint lives on the status component
    imprint = status.get_property_value("DinoImprintingQuality", None) if status is not None else None
    age = obj.get_property_value("BabyAge", None)
    name = getattr(dino, "tamed_name", None)
    if name in (None, "NONE", ""):
        name = None

    return DinoSpec(
        blueprint=obj.blueprint,
        transform=at,
        base_points=_points(getattr(stats, "base_stat_points", None)),
        tamed_points=_points(getattr(stats, "added_stat_points", None)) if owner else {},
        mutated_points=_points(getattr(stats, "mutated_stat_points", None)),
        is_female=bool(getattr(dino, "is_female", False)),
        colors=[int(c) for c in (dino.get_color_set_indices() or [])][:6],
        owner=owner,
        name=name if owner else None,
        imprint_pct=round(imprint * 100, 3) if (imprint and owner) else None,
        baby_age=float(age) if age is not None and age < 1 else None,
        neutered=bool(getattr(dino, "neutered", False)),
        mutations_male=obj.get_property_value("RandomMutationsMale", None),
        mutations_female=obj.get_property_value("RandomMutationsFemale", None),
        tag=tag,
    )
