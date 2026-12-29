"""Building a base export live in one call (BridgeClient.build_export), against the fake mod only."""
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from arkparse.bridge import BridgeClient, Owner
from arkparse.bridge import exports
from arkparse.bridge.exports import ALL, container_kind, export_spec, item_spec
from arkparse.bridge.testing import FakeMod

BASES = Path(__file__).parents[3] / "test_data" / "bases"
LOOTHOUSE, MIXED = BASES / "loothouse", BASES / "mixed_6"
AT = (10_000.0, 20_000.0, 3_000.0)


class _Clock:
    t = 0.0

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s


def _client(mod: FakeMod) -> BridgeClient:
    c = _Clock()
    return BridgeClient(mod, clock=c.now, sleep=c.sleep)


def test_leaning_pieces_stay_behind_and_the_rest_stands_upright():
    from arkparse.basegen import read_export
    saved = read_export(MIXED)
    spec = export_spec(MIXED, at=AT, yaw=30)
    assert spec.leaning and len(spec.base.structures) + len(spec.leaning) == len(saved.pieces)
    assert all(s.transform.is_yaw_only for s in spec.base.structures)
    assert not set(spec.leaning) & {s.key for s in spec.base.structures}
    keystone = next(s for s in spec.base.structures if s.key == spec.base.keystone)
    assert (keystone.transform.x, keystone.transform.y, keystone.transform.z) == pytest.approx(AT)


def test_contents_only_on_request():
    bare = export_spec(LOOTHOUSE, at=AT)
    assert not any(s.items or s.sign_text or s.health_pct or s.max_health or s.locked for s in bare.base.structures)
    full = export_spec(LOOTHOUSE, at=AT, contents=ALL)
    box = next(s for s in full.base.structures if s.items)
    assert container_kind(box.blueprint) == "items" and len(box.items) == 21
    rated = [it for it in box.items if it.quality_index is not None]
    assert rated and all(it.raw_stats and it.rating > 0 for it in rated)
    signs = {s.sign_text for s in full.base.structures if s.sign_text}
    assert "no loot inside" in signs
    assert any(s.health_pct is not None and 0 < s.health_pct < 100 for s in full.base.structures)
    with pytest.raises(ValueError):
        export_spec(LOOTHOUSE, at=AT, contents=["pets"])


def test_ammo_and_fuel_are_their_own_choice():
    ammo = export_spec(MIXED, at=AT, contents=["ammo"])
    loaded = [s for s in ammo.base.structures if s.items]
    assert loaded and all(container_kind(s.blueprint) == "ammo" for s in loaded)
    fuel = export_spec(MIXED, at=AT, contents=["fuel"])
    assert all(container_kind(s.blueprint) == "fuel" for s in fuel.base.structures if s.items)
    assert not any(s.items for s in export_spec(MIXED, at=AT, contents=["items"]).base.structures
                   if container_kind(s.blueprint) != "items")


def _obj(blueprint, **props):
    """A stand-in for a saved object: properties by name (a dict value is an indexed property)."""
    flat = []
    for name, value in props.items():
        for pos, v in (value.items() if isinstance(value, dict) else [(0, value)]):
            flat.append(SimpleNamespace(name=name, position=pos, value=v))
    return SimpleNamespace(blueprint=blueprint, properties=flat,
                           get_property_value=lambda n, d=None: next((p.value for p in flat if p.name == n), d))


def test_items_keep_their_tier_and_count_what_cannot_come():
    lost = {}
    sword = item_spec(_obj("/Game/X/PrimalItem_WeaponSword.PrimalItem_WeaponSword_C", ItemQuantity=1,
                           ItemStatValues={2: 8000, 3: 7000}, ItemQualityIndex=3, ItemRating=5.5,
                           CustomItemName="Excalibur"), lost)
    assert sword.raw_stats == {2: 8000, 3: 7000} and sword.quality_index == 3 and sword.rating == 5.5
    assert sword.custom_name is None and lost == {"item names": 1}
    ingots = item_spec(_obj("/Game/X/Ingot.Ingot_C", ItemQuantity=300, bIsBlueprint=False))
    assert ingots.quantity == 300 and ingots.quality_index is None
    assert item_spec(_obj("/Game/X/Engram.Engram_C", bIsEngram=True)) is None


def test_locks_come_and_pin_codes_are_counted(monkeypatch):
    spec = export_spec(LOOTHOUSE, at=AT)
    door, plain = spec.base.structures[0], spec.base.structures[1]
    fake = {door.key: _obj(door.blueprint, bIsPinLocked=True, CurrentPinCode=1234),
            plain.key: _obj(plain.blueprint, bIsLocked=True)}
    real = exports._objects
    monkeypatch.setattr(exports, "_objects", lambda folder, prefix: (
        {u: fake.get(str(u), o) for u, o in real(folder, prefix).items()} if prefix == "str" else real(folder, prefix)))
    locked = export_spec(LOOTHOUSE, at=AT, contents=["locks"])
    by_key = {s.key: s for s in locked.base.structures}
    assert by_key[door.key].locked and by_key[plain.key].locked
    assert locked.lost == {"pin codes": 1}


def test_build_export_in_one_call():
    mod = FakeMod()
    client = _client(mod)
    done = client.build_export(LOOTHOUSE, at=AT, yaw=90, owner=Owner(1_400_000_001), contents=ALL)
    structures = [a for a in mod.world.values() if a["kind"] == "structure"]
    assert len(structures) == len(done.refs) == len(done.base.structures)
    assert all(a["team"] == 1_400_000_001 for a in structures)
    box = next(s for s in done.base.structures if s.items)
    have, want = Counter(), Counter()                    # part stacks of one item may come together: the amounts count
    for i in mod.world[done.refs[box.key].id]["items"]:
        have[i["class"]] += i["qty"]
    for i in box.items:
        want[i.blueprint.rsplit(".", 1)[-1]] += i.quantity
    assert have == want
    sign = next(s for s in done.base.structures if s.sign_text)
    assert mod.world[done.refs[sign.key].id]["text"] == sign.sign_text
    assert done.leaning and done.lost == {}


def test_build_export_dryrun_spawns_nothing():
    mod = FakeMod()
    done = _client(mod).build_export(MIXED, at=AT, contents=["ammo", "fuel"], dryrun=True)
    assert not any(a["kind"] == "structure" for a in mod.world.values())
    assert done.refs == {} and done.report["order"] and not done.report["tilted_pieces"]
    assert "fill" not in done.report["missing_verbs"]
