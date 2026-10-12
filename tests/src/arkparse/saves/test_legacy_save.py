"""Saves from before ARK's UE5.5 update (save version 13).

Their header is 8 bytes shorter, their game objects use the older property
format (the `_legacy_parsing` reader) with a 1-byte field after the section,
and a new world leaves the day number out entirely.
"""
from pathlib import Path

import pytest

from arkparse import AsaSave
from arkparse.api.dino_api import DinoApi
from arkparse.classes import Classes
from arkparse.enums import ArkMap
from arkparse.object_model.misc.item_factory import ItemFactory
from arkparse.parsing._legacy_parsing.ark_property import ArkProperty as LegacyArkProperty

LEGACY_SAVE = Path(__file__).parents[3] / "test_data" / "set_5" / "Aberration_WP" / "Aberration_WP.ark"

pytestmark = pytest.mark.skipif(not LEGACY_SAVE.exists(), reason=f"{LEGACY_SAVE} not available")


@pytest.fixture(scope="module")
def legacy_save() -> AsaSave:
    save = AsaSave(LEGACY_SAVE, map=ArkMap.ABERRATION)
    yield save
    save.close()


def test_header(legacy_save: AsaSave):
    ctx = legacy_save.save_context
    assert ctx.save_version == 13
    assert ctx.uses_legacy_object_format()
    assert ctx.map_name == "Aberration_WP"
    assert ctx.sections and ctx.names and ctx.actor_transforms


def test_every_object_parses(legacy_save: AsaSave):
    objects = legacy_save.get_game_objects()
    assert len(objects) == 6428
    assert legacy_save.faulty_objects == 0
    assert all(obj.parser_type is LegacyArkProperty for obj in objects.values())


def test_game_time_of_a_first_day(legacy_save: AsaSave):
    ctx = legacy_save.save_context
    assert ctx.current_day == 0
    assert 0 < ctx.current_time < 86400


def test_parsed_values_are_plausible(legacy_save: AsaSave):
    wild = DinoApi(legacy_save).get_all_wild()
    assert len(wild) == 648
    levels = [d.stats.current_level for d in wild.values()]
    assert 1 <= min(levels) and max(levels) <= 300
    for dino in list(wild.values())[:50]:
        coords = dino.location.as_map_coords(ArkMap.ABERRATION)
        assert 0 <= coords.lat <= 100 and 0 <= coords.long <= 100


def test_generating_from_templates_is_refused(legacy_save: AsaSave):
    with pytest.raises(NotImplementedError):
        ItemFactory.generate(legacy_save, Classes.resources.Basic.metal)
