"""What `FakeMod` has in a cryopod: a dino of its own packed the way the game packs one, small but readable by arkparse (`pods.dino_of`)."""
from __future__ import annotations

import base64
import struct
import uuid
from typing import Any, Dict, Mapping

from arkparse.object_model.cryopods.embedded_writer import ARCHIVE_VERSION, _LocalNames, _ObjectBlock
from arkparse.object_model.dinos.dino_factory import _BOOL_TRUE, _closing, _property
from arkparse.parsing import ArkBinaryParser
from arkparse.parsing._property_writer import PropertyWriter

from .spec import STAT_NAMES

STATUS = "/Game/PrimalEarth/CoreBlueprints/DinoCharacterStatusComponent_BP.DinoCharacterStatusComponent_BP_C"


def real_id(did: str) -> str:
    """The id a dino of the fake world has in a pod. A game id is two numbers; the fake's own "D1000" becomes "1000_0"."""
    return did if "_" in did else f"{did.lstrip('D')}_0"


def archive(dino: Mapping[str, Any]) -> bytes:
    local = _LocalNames()
    w = PropertyWriter(local.id_of)
    prop = lambda name, kind, fmt, value, index=0: _property(w, name, (f"{kind}Property",), struct.pack(fmt, value), index)
    yes = lambda name, on: _property(w, name, ("BoolProperty",), b"", flags=_BOOL_TRUE) if on else b""
    text = lambda name, value: _property(w, name, ("StrProperty",), PropertyWriter.string(value)) if value else b""
    points = lambda name, key: b"".join(prop(name, "Byte", "<B", n, STAT_NAMES.index(stat)) for stat, n in sorted(
        dino.get(key, {}).items(), key=lambda row: STAT_NAMES.index(row[0])) if n)

    id1, id2 = (int(n) & 0xFFFFFFFF for n in real_id(dino["id"]).split("_"))
    traits = dino.get("traits") or []
    me, status, age = uuid.uuid4(), uuid.uuid4(), float(dino.get("age", 1.0))
    body = b"".join([
        prop("DinoID1", "UInt32", "<I", id1), prop("DinoID2", "UInt32", "<I", id2), yes("bIsFemale", dino.get("female")), yes("bNeutered", dino.get("neutered")),
        *(prop("ColorSetIndices", "Byte", "<B", c, i) for i, c in enumerate(dino.get("colors") or [])),
        text("TamedName", dino.get("name")), text("ImprinterName", dino.get("imprinter")),
        prop("RandomMutationsFemale", "Int", "<i", dino.get("mutf", 0)), prop("RandomMutationsMale", "Int", "<i", dino.get("mutm", 0)),
        yes("bIsBaby", age < 1), prop("BabyAge", "Float", "<f", age), prop("NextAllowedMatingTime", "Double", "<d", dino.get("mate_utc", 0.0)),
        w.array("GeneTraits", ("NameProperty",), [w.name(t) for t in traits]) if traits else b""])
    stats = b"".join([
        points("NumberOfLevelUpPointsApplied", "base_points"), points("NumberOfLevelUpPointsAppliedTamed", "tamed_points"),
        points("NumberOfMutationsAppliedTamed", "mutated_points"), prop("DinoImprintingQuality", "Float", "<f", float(dino.get("imprint", 0)) / 100)])
    bp = dino["bp"]
    name = bp.rsplit(".", 1)[-1] + "_1"
    blocks = [_ObjectBlock(me, bp, [name, "PersistentLevel"], bytes(24), b"\x00" + body + _closing(w, me, 0)),
              _ObjectBlock(me, STATUS, ["Status_1", name, "PersistentLevel"], None, b"\x00" + stats + _closing(w, status, 0))]
    head = struct.pack("<III", *ARCHIVE_VERSION, len(blocks))
    at, offsets = len(head) + sum(len(b.header(0)) for b in blocks), []
    for b in blocks:
        offsets.append(at)
        at += len(b.properties)
    data = head + b"".join(b.header(o) for b, o in zip(blocks, offsets)) + b"".join(b.properties for b in blocks)
    return ArkBinaryParser.to_deflated_data(data + local.to_bytes(), len(data))


def pod_json(dino: Mapping[str, Any], saddle: bool = False) -> Dict[str, Any]:
    """The "pod" of an answer to ``get kind=item pod=1``."""
    raw = archive(dino)
    return {"sizes": [len(raw), 600 if saddle else 4], "n": len(raw), "b64": base64.b64encode(raw + bytes(-len(raw) % 3)).decode("ascii")}
