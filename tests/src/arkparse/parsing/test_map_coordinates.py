"""Map coordinates on maps that haven't been measured: The Island's, with a warning."""
import pytest

from arkparse.enums import ArkMap
from arkparse.logging import ArkSaveLogger
from arkparse.parsing.struct import ActorTransform, ArkVector, actor_transform
from arkparse.parsing.struct.actor_transform import MapCoords

NOT_MEASURED = {ArkMap.CRYSTAL_ISLES, ArkMap.DEIMOS_MAP}
PLACE = ActorTransform(vector=ArkVector(x=1000, y=2000, z=0))


@pytest.fixture
def warnings(monkeypatch):
    def forget():
        actor_transform._parameters_of.cache_clear()
        actor_transform._warn_not_measured.cache_clear()
    said = []
    monkeypatch.setattr(ArkSaveLogger, "warning_log", staticmethod(said.append))
    forget()
    yield said
    forget()


@pytest.mark.parametrize("map", list(ArkMap), ids=lambda m: m.name)
def test_one_warning_per_map_that_is_not_measured(warnings, map):
    for _ in range(3):
        PLACE.as_map_coords(map)
        MapCoords(50, 50).as_actor_transform(map)
        actor_transform.MapCoordinateParameters(map)
    assert len(warnings) == (map in NOT_MEASURED)
    assert all(map.name in w for w in warnings)


def test_the_coordinates_stay_what_they_were(warnings):
    island = PLACE.as_map_coords(ArkMap.THE_ISLAND)
    for map in (*NOT_MEASURED, None):
        coords = PLACE.as_map_coords(map)
        assert (coords.lat, coords.long) == (island.lat, island.long)
    assert len(warnings) == len(NOT_MEASURED)
