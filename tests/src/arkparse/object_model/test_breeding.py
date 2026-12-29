"""The breeding state of a dino: mating, pregnancy and cuddles (AP-206)."""
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from arkparse import AsaSave
from arkparse.api import DinoApi
from arkparse.api.json_api import JsonApi
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.object_model.dinos import CuddleType, TamedBaby, TamedDino
from arkparse.parsing.ark_property import ArkProperty

SAVES = Path(__file__).parents[3] / "test_data" / "set_1"
NOW = 1000.0


def _open(name: str):
    path = SAVES / name / f"{name}.ark"
    if not path.is_file():
        pytest.skip(f"{path.name} is not available")
    return AsaSave(path, read_only=True)


@pytest.fixture(scope="module")
def genesis():
    """Small, with a pregnant dino at 51 %, babies of every kind and cryopods from minutes before the save."""
    save = _open("Genesis_WP")
    yield DinoApi(save)
    save.close()


def _made_up(kind=TamedDino, game_time=NOW, utc_offset=None, **properties):
    """A dino of only these properties, in a save at `game_time`; in a cryopod with a `utc_offset`."""
    dino = kind()
    dino.object = ArkGameObject(uuid=uuid4(), blueprint="/Game/Rex.Rex_C")
    dino.object.properties = [ArkProperty(name, "", 0, 0, value) for name, value in properties.items()]
    dino.save = SimpleNamespace(save_context=SimpleNamespace(game_time=game_time))
    dino.neutered = properties.get("bNeutered", False)
    dino.is_dead = properties.get("bIsDead", False)
    dino.cryopod = None
    if utc_offset is not None:
        dino.is_cryopodded = True
        dino.cryopod = SimpleNamespace(utc_offset=utc_offset)
    return dino


def test_waiting_in_the_world_is_in_game_time():
    assert _made_up().mating_ready_in() == 0 and _made_up().next_mating_time is None
    assert _made_up(NextAllowedMatingTime=NOW - 1).mating_ready_in() == 0
    waiting = _made_up(NextAllowedMatingTime=NOW + 60)
    assert waiting.mating_ready_in() == 60 and not waiting.can_mate()
    assert waiting.mating_ready_in(utc_now=1.8e9) == 60          # real time says nothing about it


def test_waiting_in_a_cryopod_is_in_real_time():
    dino = _made_up(utc_offset=1.7e9, NextAllowedMatingTime=1.7e9 + NOW + 60)
    assert dino.mating_ready_in() == 60 and not dino.can_mate()
    assert dino.mating_ready_in(utc_now=1.7e9 + NOW + 45) == 15
    assert dino.can_mate(utc_now=1.7e9 + NOW + 60)


@pytest.mark.parametrize("why", ["bIsBaby", "bNeutered", "bIsDead"])
def test_who_cannot_mate(why):
    assert _made_up().can_mate()
    assert not _made_up(**{why: True}).can_mate()


@pytest.mark.parametrize("team, unclaimed", [(12, True), (2_000_000_000, True), (1_234_567_890, False), (None, False)])
def test_a_dino_of_nobody_cannot_mate(team, unclaimed):
    dino = _made_up(**({} if team is None else {"TargetingTeam": team}))
    assert dino.is_unclaimed is unclaimed and dino.can_mate() is not unclaimed
    # Mods write the same team on a dino in a cryopod: it is its holder's.
    assert not _made_up(utc_offset=1.7e9, TargetingTeam=2_000_000_000).is_unclaimed


def test_a_dino_in_no_save_has_no_clock():
    dino = _made_up(NextAllowedMatingTime=5.0)
    dino.save = None
    assert dino.mating_ready_in() is None and not dino.can_mate()


def test_what_an_earlier_baby_left_is_no_pregnancy():
    left = _made_up(GestationEggNumberOfLevelUpPointsApplied=30, LastUpdatedGestationAtTime=NOW)
    assert not left.is_pregnant and left.pregnancy is None and left.can_mate()
    pregnant = _made_up(GestationEggNumberOfLevelUpPointsApplied=30, BabyGestationProgress=0.25)
    assert pregnant.pregnancy.percentage == 25 and not pregnant.can_mate()


def test_cuddles():
    done = _made_up(TamedBaby, bIsBaby=True)
    assert (done.cuddle_in, done.cuddle_type, done.wants_cuddle) == (None, None, False)
    waiting = _made_up(TamedBaby, BabyNextCuddleTime=NOW + 30, BabyCuddleType=SimpleNamespace(enum_value="FOOD"),
                       BabyCuddleFood=SimpleNamespace(value="BlueprintGeneratedClass /Game/A.A_C"))
    assert (waiting.cuddle_in, waiting.wants_cuddle, waiting.cuddle_food) == (30, False, "/Game/A.A_C")
    now = _made_up(TamedBaby, BabyNextCuddleTime=NOW - 30, BabyCuddleFood=SimpleNamespace(value="/Game/A.A_C"))
    assert (now.cuddle_in, now.wants_cuddle, now.cuddle_type, now.cuddle_food) == (0, True, CuddleType.PET, None)


@pytest.mark.parametrize("why", [{"TargetingTeam": 2_000_000_000}, {"TargetingTeam": 12}, {"bIsDead": True}])
def test_a_baby_of_nobody_or_a_dead_one_wants_no_cuddle(why):
    assert _made_up(TamedBaby, BabyNextCuddleTime=NOW - 30, TargetingTeam=1_234_567_890).wants_cuddle
    baby = _made_up(TamedBaby, BabyNextCuddleTime=NOW - 30, **why)
    assert baby.cuddle_in == 0 and not baby.wants_cuddle


def test_the_export_says_the_same_as_the_api_about_dinos_in_cryopods(tmp_path, monkeypatch):
    """The server was off for an hour after the first one went in: its own clocks are an hour behind those of the second."""
    ready = 1.7e9 + NOW + 1800
    early, late = _made_up(utc_offset=1.7e9, NextAllowedMatingTime=ready), _made_up(utc_offset=1.7e9 + 3600)
    assert not early.can_mate()
    for dino in (early, late):
        monkeypatch.setattr(dino, "get_short_name", lambda: "Rex")
        dino.id_, dino.is_female, dino._location = SimpleNamespace(id1=1, id2=2), True, None
        dino.stats, dino.owner, dino.cryopod.object = None, None, None
    api = DinoApi.__new__(DinoApi)
    api.save, dinos = early.save, {d.object.uuid: d for d in (early, late)}
    api.get_all = lambda *a, **k: dinos
    api.get_all_tamed = lambda *a, **k: dinos
    assert set(api.get_all_able_to_mate()) == set(dinos)
    JsonApi(early.save).export_dinos(api, tmp_path)
    rows = json.loads((tmp_path / "dinos.json").read_text())
    assert [(r["CanMate"], r["MatingReadyIn"]) for r in rows] == [(True, 0), (True, 0)]


def test_the_json_of_one_dino_says_the_same_as_the_api(genesis):
    pods = genesis.get_all_in_cryopod()
    utc_now = genesis.get_save_time_utc(pods)
    fresh = DinoApi(genesis.save)
    assert fresh.get_save_time_utc() == utc_now and not fresh.parsed_dinos
    waiting = [d for d in pods.values() if d.mating_ready_in()]
    assert len(waiting) == 2
    for dino in waiting:
        assert genesis.get_json_of(dino)["MatingReadyIn"] == dino.mating_ready_in(utc_now)
        assert dino.cryopod.to_json_obj(utc_now)["Dino"]["MatingReadyIn"] == dino.mating_ready_in(utc_now)
        assert dino.cryopod.to_json_obj()["Dino"]["MatingReadyIn"] == dino.mating_ready_in()


def test_the_clocks_of_the_others_shorten_the_wait_of_one(monkeypatch):
    """The server was off for an hour after this one went in; the others are only asked when it matters."""
    api, asked = DinoApi.__new__(DinoApi), []
    api.get_save_time_utc = lambda: asked.append(1) or 1.7e9 + NOW + 3600
    monkeypatch.setattr(TamedDino, "to_json_obj", lambda self, utc_now=None: {"CanMate": self.can_mate(utc_now), "MatingReadyIn": self.mating_ready_in(utc_now)})
    ready, home = _made_up(utc_offset=1.7e9), _made_up(NextAllowedMatingTime=NOW + 60)
    assert api.get_json_of(ready) == {"CanMate": True, "MatingReadyIn": 0} and api.get_json_of(home)["MatingReadyIn"] == 60 and not asked
    early = _made_up(utc_offset=1.7e9, NextAllowedMatingTime=1.7e9 + NOW + 1800)
    assert not early.can_mate() and api.get_json_of(early) == {"CanMate": True, "MatingReadyIn": 0} and asked


def test_pregnant_with_what(genesis):
    (mother,) = genesis.get_all_pregnant().values()
    baby = mother.pregnancy
    assert mother.get_short_name() == "Bigfoot" and mother.is_female and not mother.can_mate()
    assert baby.percentage == pytest.approx(50.958, abs=0.01)
    assert baby.updated_at == pytest.approx(genesis.save.save_context.game_time, abs=60)
    assert (baby.base_stat_points.health, baby.base_stat_points.melee_damage) == (4, 13)
    assert baby.level == 1 + 4 + 12 + 7 + 7 + 6 + 13
    assert baby.father.name == "Gigantopithecus - Lvl 48"
    assert baby.ancestors[-1].female.id_ == mother.id_
    exported = mother.to_json_obj()
    assert exported["Pregnancy"]["Level"] == 50 and exported["CanMate"] is False
    assert exported["MatingReadyIn"] == mother.mating_ready_in() and '"Pregnancy": {' in mother.to_json_str()


def test_babies_that_want_a_cuddle(genesis):
    babies = [b for b in genesis.get_all_tamed(include_cryopodded=False).values() if isinstance(b, TamedBaby)]
    wanting = genesis.get_all_wanting_cuddle().values()
    due = [b for b in babies if b.cuddle_in == 0]
    assert len(babies) == 5 and len(due) == 3 and len(wanting) == 1
    assert [(b.is_unclaimed, b.is_dead) for b in sorted(due, key=lambda b: b.is_dead) if not b.wants_cuddle] == [(True, False), (False, True)]
    assert all(b.cuddle_type is CuddleType.FOOD and b.cuddle_food.endswith("_C") for b in wanting)
    # The other two are done, and grown-ups still have old cuddle times without being asked for.
    assert all(b.percentage_imprinted == 100 and b.cuddle_in is None for b in babies if b not in due)
    assert next(iter(wanting)).to_json_obj()["WantsCuddle"] is True


def test_the_time_of_the_save_and_who_can_mate(genesis):
    # The save was written on 14 July 2026 at 23:11:04 UTC.
    utc = genesis.get_save_time_utc()
    assert utc == pytest.approx(1784070664, abs=5)
    able = genesis.get_all_able_to_mate()
    tamed = genesis.get_all_tamed()
    game_time = genesis.save.save_context.game_time
    assert any(d.is_unclaimed for d in tamed.values()) and not any(d.is_unclaimed for d in able.values())
    waiting = 0
    for key, dino in tamed.items():
        at = dino.next_mating_time
        if at is not None and at > (utc if dino.is_cryopodded else game_time):
            waiting += 1
            assert key not in able and dino.mating_ready_in(utc) < 3 * 86400
    assert waiting > 0
    in_cryopod = [d for d in tamed.values() if d.is_cryopodded]
    assert any(d.mating_ready_in(utc) > 0 for d in in_cryopod) and any(d.can_mate(utc) for d in in_cryopod)
    assert not any(d.object.get_property_value("bIsBaby", False) or d.neutered or d.is_pregnant for d in able.values())
    assert in_cryopod[0].to_json_obj()["Pregnancy"] is None
