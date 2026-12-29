"""Hibernation store: building pieces (and, in older stores, wild dinos) the game
took out of the world, read from GameModeCustomBytes. Snapshot what was read, and check the pieces join the
structures without clashing with the game table.

A save without store passes with zero counts."""
import pytest

from arkparse.api import StructureApi
from arkparse.saves.asa_save import AsaSave

from snapshot import Snapshot


@pytest.fixture(scope="module")
def store(save: AsaSave):
    return save.get_hibernation_store()


def test_store_read(store, snapshot: Snapshot):
    print(f"Hibernation store: found={store.found}, {len(store)} objects and {len(store.compact)} compact "
          f"records of {store.expected_count}, {len(store.components)} components")
    if store.error_summary():
        print(f"  {store.error_summary()}")
    snapshot.check("hibernation_found", store.found)
    snapshot.check("hibernation_objects", len(store))
    snapshot.check("hibernation_property_errors", len(store.property_errors))
    # Skipped objects and a store that stops being readable are parser gaps.
    assert store.read_error is None, store.read_error
    assert not store.object_errors, store.error_summary()
    if store.found:
        assert len(store) + len(store.compact) == store.expected_count


def test_store_is_not_in_the_game_table(store, save: AsaSave):
    clashing = [u for u in store.objects if save.is_in_db(u)]
    assert not clashing, f"{len(clashing)} hibernated objects also in the game table, e.g. {clashing[0]}"


def test_hibernated_structures(store, save: AsaSave, snapshot: Snapshot):
    structures = StructureApi(save).get_all()
    hibernated = {u for u, s in structures.items() if s.is_hibernated}
    print(f"Hibernated structures: {len(hibernated)} of {len(structures)}")
    snapshot.check("hibernation_structures", len(hibernated))
    # Hibernated dinos (version 10 stores) are no structures.
    pieces = {u for u, h in store.objects.items() if not h.object.has_property("MyCharacterStatusComponent")}
    missing = pieces - hibernated
    assert not missing, f"{len(missing)} hibernated objects not parsed as structures"
    no_location = [u for u in hibernated if structures[u].location is None]
    assert not no_location, f"{len(no_location)} hibernated structures without location"
