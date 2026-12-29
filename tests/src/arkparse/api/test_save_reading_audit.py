"""What the audit of the save reading of December 2026 found (AP-288)."""
import importlib
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

import arkparse
from arkparse import AsaSave
from arkparse.api import BaseApi, DinoApi, PlayerApi, StructureApi
from arkparse.api.json_api import JsonApi
from arkparse.api.player_api import _TribeAndPlayerData
from arkparse.enums import ArkMap
from arkparse.logging import ArkSaveLogger
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.object_model.bases.base import Base
from arkparse.object_model.dinos.baby import Baby
from arkparse.object_model.dinos.tamed_dino import TamedDino
from arkparse.object_model.misc.object_owner import ObjectOwner
from arkparse.parsing import ArkBinaryParser, GameObjectReaderConfiguration
from arkparse.parsing.struct import ActorTransform, ArkVector
from arkparse.parsing.struct.actor_transform import MapCoords
from arkparse.saves.save_connection import SaveConnection
from arkparse.saves.save_context import SaveContext

SMALL_SAVE = Path(__file__).parents[3] / "test_data" / "set_2" / "Ragnarok_WP" / "Ragnarok_WP.ark"
SOURCE = Path(arkparse.__file__).parent
MAP = ArkMap.RAGNAROK


@pytest.fixture(scope="module")
def small_save():
    save = AsaSave(SMALL_SAVE, read_only=True, map=MAP)
    yield save
    save.close()


def place(lat, long, map=MAP, sub_map=None) -> ActorTransform:
    return MapCoords(lat, long, sub_map_name=sub_map).as_actor_transform(map)


def structure(location=None, tribe_id=None, tribe_name=None, linked=()):
    owner = ObjectOwner()
    owner.tribe_id, owner.tribe_name = tribe_id, tribe_name
    id_ = uuid4()
    removed = []
    return SimpleNamespace(uuid=id_, location=location, owner=owner, linked_structure_uuids=list(linked), is_hibernated=False,
                           object=SimpleNamespace(uuid=id_, blueprint="Wall"), removed=removed,
                           is_owned_by=lambda other: other.tribe_id == tribe_id, remove_from_save=lambda save: removed.append(True))


def api_with(*structures, cls=StructureApi, **kwargs):
    api = cls(SimpleNamespace(map=MAP, get_game_object_by_id=lambda id_: None), **kwargs)
    api.parsed_structures = {s.uuid: s for s in structures}
    api.retrieved_all = True
    return api


# --- structures and bases ---------------------------------------------------------------

def test_removing_by_tribe_leaves_structures_without_that_detail():
    mine, nameless, other = (structure(place(50, 50), 1, "Mine"), structure(place(50, 50), 2, None), structure(place(50, 50), None, "Other"))
    api = api_with(mine, nameless, other)
    assert api.remove_at_location(MAP, MapCoords(50, 50), owner_tribe_name="Mine") == [mine.uuid]
    assert api.remove_at_location(MAP, MapCoords(50, 50), owner_tribe_id=3) == []
    assert not nameless.removed and not other.removed


def test_filter_by_owner_inverted_gives_the_others():
    mine, other = structure(tribe_id=1), structure(tribe_id=2)
    api = api_with()
    both = {s.uuid: s for s in (mine, other)}
    assert list(api.filter_by_owner(both, owner_tribe_id=1)) == [mine.uuid]
    assert list(api.filter_by_owner(both, owner_tribe_id=1, invert=True)) == [other.uuid]


def test_filter_by_location_passes_over_a_structure_without_one():
    here, nowhere = structure(place(50, 50)), structure(None)
    found = api_with().filter_by_location(MAP, MapCoords(50, 50), 1, {s.uuid: s for s in (here, nowhere)})
    assert list(found) == [here.uuid]


@pytest.mark.parametrize("resolution", [50, 100, 200])
def test_heatmap_covers_the_map_at_any_resolution(resolution):
    outside, corner, middle = structure(place(101, 50)), structure(place(-0.5, 99.9)), structure(place(75.2, 25.2))
    heat = api_with(outside, corner, middle).create_heatmap(MAP, resolution=resolution)
    assert heat.sum() == 1
    assert heat[int(75.2 * resolution / 100)][int(25.2 * resolution / 100)] == 1


def test_reading_structures_leaves_the_objects_of_the_save_alone():
    wall = ArkGameObject(uuid4(), "Wall")
    save = SimpleNamespace(save_context=SimpleNamespace(get_name_id=lambda name: 1), get_game_objects=lambda config: objects)
    objects = {wall.uuid: wall}
    assert StructureApi(save).get_all_objects() == {}      # no StructureID
    assert objects == {wall.uuid: wall}


def test_a_structure_that_cannot_be_read_is_left_out(monkeypatch):
    api = api_with()
    monkeypatch.setattr(ArkSaveLogger, "_allow_invalid_objects", True)
    monkeypatch.setattr(api, "_build", lambda *args: 1 / 0)
    assert api._parse_single_structure(ArkGameObject(uuid4(), "Wall")) is None


def test_centre_of_a_base_counts_only_what_has_a_place():
    structures = {s.uuid: s for s in (structure(ActorTransform(vector=ArkVector(x=10, y=20, z=30))), structure(None))}
    base = Base(None, structures)
    assert (base.location.x, base.location.y, base.location.z) == (10, 20, 30)


def test_all_bases_with_structures_without_a_place():
    walls = [structure(place(50, 50 + i / 100), 1, "Mine") for i in range(5)]
    api = api_with(structure(None, 1, "Mine"), *walls, cls=BaseApi)
    base, = api.get_all_bases(min_structures=2)
    assert set(base.structures) == {w.uuid for w in walls}


def test_pieces_without_an_owner_stay_with_the_base_around_them():
    dam, *walls = structure(place(50, 50)), *(structure(place(50, 50), 1, "Mine") for _ in range(3))
    base, = api_with(*walls, dam, cls=BaseApi).get_all_bases(min_structures=1)
    assert len(base.structures) == 4


@pytest.mark.parametrize("radius", [0, 0.05, 0.3, 2])
def test_grid_finds_what_the_search_by_place_finds(radius):
    walls = [structure(place(48 + (i * 7919 % 400) / 100, 48 + (i * 104729 % 400) / 100)) for i in range(300)]
    api = api_with(*walls)
    from arkparse.api.base_api import _Grid
    grid = _Grid(api.get_all(), MAP, radius)
    for wall in walls[::10]:
        coords = wall.location.as_map_coords(MAP)
        assert list(grid.get(coords)) == list(api.get_at_location(MAP, coords, radius))


# --- dinos -----------------------------------------------------------------------------

def test_a_dino_in_a_cryopod_leaves_its_container_in_the_world():
    fridge = ArkGameObject(uuid4(), "Fridge")
    fridge.location = place(50, 50)
    dino = TamedDino.__new__(TamedDino)
    dino.cryopod = SimpleNamespace(owner_inv_uuid=uuid4())
    dino.save = SimpleNamespace(get_container_of_inventory=lambda inv: fridge)
    dino._location = ActorTransform()
    dino._location.in_cryopod = True

    assert dino.location.in_cryopod and dino.location.x == fridge.location.x
    assert not fridge.location.in_cryopod

    fridge.location = None                                  # e.g. carried by something without a place
    assert dino.location.in_cryopod


def test_babies_stay_out_also_after_they_were_read(small_save):
    api = DinoApi(small_save)
    everything = api.get_all()
    babies = {key for key, dino in everything.items() if isinstance(dino, Baby)}
    assert babies
    assert set(api.get_all(include_babies=False)) == set(everything) - babies


def test_dinos_read_in_part_do_not_pass_for_whole_ones():
    small_save = AsaSave(SMALL_SAVE, read_only=True, map=MAP)     # nothing read yet
    api = DinoApi(small_save)
    config = GameObjectReaderConfiguration(property_names=["DinoID1"], selected_property_names=["DinoID1", "DinoID2"])
    api.get_all(config)
    females = {key: dino.is_female for key, dino in api.get_all().items()}
    assert any(females.values())
    assert females == {key: dino.is_female for key, dino in DinoApi(small_save).get_all().items()}


def test_search_by_class_looks_in_every_kind_of_cryopod(monkeypatch):
    api = DinoApi(SimpleNamespace())
    seen = []
    monkeypatch.setattr(api, "get_all", lambda config, **kwargs: seen.append(config.blueprint_name_filter) or {})
    ball = "/DinoDepot/Items/ItemDinoball.ItemDinoball_C"
    api.get_all_by_class(["Rex"])
    api.get_all_wild_by_class(["Rex"])
    assert [wanted(ball) for wanted in seen] == [True, False]


# --- places ----------------------------------------------------------------------------

def test_place_without_the_map_it_is_on():
    ocean = place(50, 50, ArkMap.GENESIS, "Ocean")
    ocean.z = 200000
    assert ocean.is_at_map_coordinate(ArkMap.GENESIS, MapCoords(50, 50, sub_map_name="ocean"))
    assert ocean.is_at_map_coordinate(ArkMap.GENESIS, MapCoords(50, 50), check_if_same_sub_map=False)
    with pytest.raises(ValueError, match="sub_map_name"):
        ocean.is_at_map_coordinate(ArkMap.GENESIS, MapCoords(50, 50))


# --- players ---------------------------------------------------------------------------

def player_api(*players) -> PlayerApi:
    api = PlayerApi.__new__(PlayerApi)
    api.players, api.save, api.pawns = list(players), None, None
    return api


def test_experience_of_all_players():
    one, two = (SimpleNamespace(id_=i, name=f"P{i}", nr_of_deaths=0, stats=SimpleNamespace(experience=xp, level=1)) for i, xp in ((1, 10), (2, 30)))
    api = player_api(one, two)
    assert api.get_xp() == 40
    assert api.get_player_with(PlayerApi.Stat.XP) == (two, 30)
    assert player_api().get_player_with(PlayerApi.Stat.XP) == (None, 0)


def test_inventory_and_place_of_a_player_use_the_save_of_the_api():
    used = []
    pawn = ArkGameObject(uuid4(), "Pawn")
    player = SimpleNamespace(id_=None, inventory=None, location=None, get_location_and_inventory=lambda save, pawn: used.append(save))
    api = player_api(player)
    api.save, api.pawns = "the save", {pawn.uuid: pawn}
    api.get_player_inventory(player)
    api.get_player_location(player)
    assert used == ["the save", "the save"]


def test_tribes_in_the_store_also_when_one_is_in_it_twice():
    def record(id_: bytes, size: int) -> bytes:
        return bytes(20) + id_ + bytes(4) + b"X" + _TribeAndPlayerData.TRIBE_DATA_NAME + b"d" * size + id_ + bytes(8)

    one, two = b"1" * 16, b"2" * 16
    old, other, new = record(one, 50), record(two, 60), record(one, 70)
    store = _TribeAndPlayerData(ArkBinaryParser(bytes(40) + old + other + new, SaveContext()))
    sizes = {id_.bytes: pointer[2] for id_, pointer in store.tribe_data_pointers.items()}
    alone = _TribeAndPlayerData(ArkBinaryParser(bytes(40) + new, SaveContext()))
    assert sizes[one] == alone.tribe_data_pointers[UUID(bytes=one)][2]
    assert sizes[two] == sizes[one] - 10


def test_an_item_that_cannot_be_exported_is_left_out(monkeypatch, tmp_path, small_save):
    monkeypatch.setattr(ArkSaveLogger, "_allow_invalid_objects", True)
    monkeypatch.setattr(JsonApi, "primal_item_to_json_obj", staticmethod(lambda obj: 1 / 0))
    JsonApi(small_save).export_items(export_folder_path=tmp_path)
    assert (tmp_path / "items.json").read_text() == "[]"


# --- the reader ------------------------------------------------------------------------

def test_every_module_can_be_imported():
    for file in (SOURCE / "parsing", SOURCE / "object_model", SOURCE / "api", SOURCE / "saves", SOURCE / "player"):
        for module in file.rglob("*.py"):
            importlib.import_module(".".join(module.relative_to(SOURCE.parent).with_suffix("").parts))


def classes_by_reading_all(save) -> dict:
    rows = save.save_connection.connection.execute("SELECT key, value FROM game")
    return {UUID(bytes=key): save.get_class_of_uuid(UUID(bytes=key)) for key, _ in rows}


def test_class_filter_finds_the_same_objects_in_the_same_order(small_save):
    classes = classes_by_reading_all(small_save)
    for wanted in (lambda name: "Dino" in name, lambda name: name.endswith("Wall_Wood_C"), lambda name: False, lambda name: True):
        found = small_save.save_connection.get_game_objects(GameObjectReaderConfiguration(blueprint_name_filter=wanted))
        assert list(found) == [key for key, name in classes.items() if wanted(name)]
    assert small_save.get_all_present_classes() == list(dict.fromkeys(classes.values()))


def test_class_filter_with_property_filters(small_save):
    both = dict(property_names=["StructureID", "DinoID1"], excluded_property_names=["bIsFemale"])
    wanted = lambda name: "Character" in name or "Wall" in name     # noqa: E731
    everything = small_save.save_connection.get_game_objects(GameObjectReaderConfiguration(**both))
    found = small_save.save_connection.get_game_objects(GameObjectReaderConfiguration(blueprint_name_filter=wanted, **both))
    assert found and list(found) == [key for key, obj in everything.items() if wanted(obj.blueprint)]


def test_class_filter_sees_objects_added_since():
    save = AsaSave(SMALL_SAVE)
    wanted = GameObjectReaderConfiguration(blueprint_name_filter=lambda name: name == new_class)
    key, obj = next((k, o) for k, o in save.get_game_objects().items() if not o.is_hibernated)
    new_class = "/Game/Test/New.New_C"
    assert not save.get_game_objects(wanted)

    binary = save.save_connection.get_game_obj_binary(key)
    name_id = save.add_name_to_name_table(new_class)
    copy_id = uuid4()
    save.add_obj_to_db(copy_id, name_id.to_bytes(4, "little") + binary[4:])
    assert list(save.get_game_objects(wanted)) == [copy_id]
    save.close()


def test_failures_of_one_save_do_not_hide_objects_in_the_next(monkeypatch):
    monkeypatch.setattr(ArkSaveLogger, "_allow_invalid_objects", True)
    name = "/Game/PrimalEarth/Dinos/Dodo/Dodo_Character_BP.Dodo_Character_BP_C"
    config = GameObjectReaderConfiguration(blueprint_name_filter=lambda n: n == name)
    first = AsaSave(SMALL_SAVE, read_only=True)
    real = SaveConnection.parse_as_predefined_object
    with monkeypatch.context() as broken:
        broken.setattr("arkparse.saves.save_connection.ArkGameObject.read_properties", lambda *a, **k: 1 / 0)
        assert not first.save_connection.get_game_objects(config)
    assert first.faulty_objects > 5
    first.close()

    assert SaveConnection.parse_as_predefined_object is real
    second = AsaSave(SMALL_SAVE, read_only=True)
    assert len(second.save_connection.get_game_objects(config)) == first.faulty_objects
    second.close()


@pytest.mark.parametrize("on", [True, False])
def test_reading_leaves_the_log_switches_as_they_were(monkeypatch, on):
    kinds = (ArkSaveLogger.LogTypes.ERROR, ArkSaveLogger.LogTypes.PARSER)
    monkeypatch.setattr(ArkSaveLogger, "_allow_invalid_objects", True)
    monkeypatch.setattr(ArkSaveLogger, "error_log", staticmethod(lambda message: None))
    monkeypatch.setattr(ArkSaveLogger, "parser_log", staticmethod(lambda message: None))
    before = [ArkSaveLogger._log_level_states.get(kind.value, False) for kind in kinds]
    save = AsaSave(SMALL_SAVE, read_only=True)
    try:
        for kind in kinds:
            ArkSaveLogger.set_log_level(kind, on)
        monkeypatch.setattr("arkparse.saves.save_connection.ArkGameObject.read_properties", lambda *a, **k: 1 / 0)
        save.save_connection.get_game_objects(GameObjectReaderConfiguration(blueprint_name_filter=lambda n: "Dodo_Character" in n))
        assert save.faulty_objects
        assert [ArkSaveLogger._log_level_states[kind.value] for kind in kinds] == [on, on]
    finally:
        for kind, state in zip(kinds, before):
            ArkSaveLogger.set_log_level(kind, state)
        save.close()
