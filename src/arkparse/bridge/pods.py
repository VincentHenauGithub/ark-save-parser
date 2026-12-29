"""The dino inside a cryopod, out of what the mod sends of it (``get kind=item pod=1``, from 0.33).

The mod reads the pod's texts and numbers, but the points per stat, the traits and the dino's id are only in the packed
archive the game keeps in it. The mod sends that as it is, and it is unpacked here like a pod in a save."""
from __future__ import annotations

import base64
import time
from types import SimpleNamespace
from typing import Any, Dict, Mapping, Optional

from .convert import _points

SADDLE = 10          # a pod without a saddle keeps some bytes in that place all the same


def archive_of(pod: Mapping[str, Any]) -> bytes:
    """The packed dino, exactly as long as the mod says it is. ValueError when some of it is missing."""
    if "b64" not in pod:
        raise ValueError(f"{pod['n']} bytes in the cryopod: too large for the mod to send")
    raw = base64.b64decode("".join(pod["b64"].split()))
    size = int(pod["n"])
    if not size <= len(raw) <= size + 2:       # the mod fills up the last three bytes
        raise ValueError(f"{len(raw)} bytes of a cryopod's {size}")
    return raw[:size]


def dino_of(archive: bytes, utc_now: Optional[float] = None) -> Dict[str, Any]:
    """The dino in a pod's archive, with the names a live dino has (`BridgeClient.dino`), plus ``mutations`` and ``baby_age`` as in
    `BridgeClient.get` and ``mating_ready_in`` in seconds: in a pod that wait goes on in real time (UTC, in every pod of the saves looked at), counted
    here by this PC's clock, so it is as wrong as that is. No place and no health."""
    from arkparse.object_model.cryopods.cryopod import EmbeddedCryopodData
    from arkparse.object_model.dinos.tamed_dino import TamedDino

    objects = EmbeddedCryopodData(SimpleNamespace(byte_arrays=[SimpleNamespace(data=archive)])).get_dino_obj()
    if objects[0] is None:
        raise ValueError("no dino in the data")
    dino = TamedDino.from_object(*objects)
    if dino.id_.id1 is None or dino.id_.id2 is None:
        raise ValueError("the dino in it has no id")
    obj, stats = dino.object, dino.stats
    base, tamed, mutated = (_points(p) for p in (stats.base_stat_points, stats.added_stat_points, stats.mutated_stat_points))
    level = 1 + sum(base.values())
    ready = obj.get_property_value("NextAllowedMatingTime", 0.0) or 0.0
    name = obj.get_property_value("TamedName", "") or ""
    return {
        "id": f"{dino.id_.id1}_{dino.id_.id2}", "kind": "dino", "bp": obj.blueprint, "class": obj.blueprint.rsplit(".", 1)[-1],
        "level": level, "total_level": level + sum(tamed.values()) + sum(mutated.values()),
        "base_points": base, "tamed_points": tamed, "mutated_points": mutated,
        "female": bool(dino.is_female), "name": name, "neutered": bool(dino.neutered),
        "imprint": (stats.object.get_property_value("DinoImprintingQuality", 0.0) or 0.0) * 100,
        "imprinter": obj.get_property_value("ImprinterName", "") or "",
        "colors": [int(c) for c in dino.get_color_set_indices()], "traits": [str(t) for t in dino.gene_traits],
        "mutations": {"female": obj.get_property_value("RandomMutationsFemale", 0) or 0, "male": obj.get_property_value("RandomMutationsMale", 0) or 0},
        "baby_age": float(obj.get_property_value("BabyAge", 1.0)) if obj.get_property_value("bIsBaby", False) else 1.0,
        "mating_ready_in": max(0.0, ready - (time.time() if utc_now is None else utc_now)),
    }


def has_saddle(pod: Mapping[str, Any]) -> bool:
    return len(pod["sizes"]) > 1 and pod["sizes"][1] > SADDLE
