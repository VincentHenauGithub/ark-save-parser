import math
from uuid import uuid4

import pytest

from arkparse.basegen import EdgeKind, Quat
from arkparse.basegen.corpus import Edge, Piece
from arkparse.basegen.spots import Location, find_spots, group_locations

TEAM, OTHER = 111, 222


def piece(cls, x, y, z=0.0, yaw=0.0, team=TEAM):
    return Piece(uuid4(), f"/Game/X/{cls}.{cls}", Quat.from_yaw(yaw).to_transform((x, y, z)),
                 properties={"TargetingTeam": team})


def spots_of(*pieces, edges=(), **kw):
    found, unpaired = find_spots({p.uuid: p for p in pieces}, edges, **kw)
    return sorted((s.spot_type for s in found)), found, unpaired


def test_marker_pieces_make_spots_with_footprint_and_heading():
    main = piece("Floor_Tek_C", 0, 0, yaw=30)
    tower = piece("Floor_Quarter_Tek_C", 3000, 0)
    types, found, _ = spots_of(main, tower, piece("Wall_Metal_C", 10, 10))
    assert types == ["main", "tower"]
    spot = next(s for s in found if s.spot_type == "main")
    assert spot.yaw == pytest.approx(30)
    assert spot.footprint == (3600.0, 3600.0)
    assert spot.marker == main.uuid


def test_snapped_others_and_palette_pieces_are_no_markers():
    snapped = piece("Floor_Tek_C", 0, 0)
    neighbour = piece("Floor_Tek_C", 300, 0)
    raid_keystone = piece("Floor_Tek_C", 5000, 0, team=OTHER)
    near_palette = piece("Floor_Stone_C", 20000, 0)
    edges = [Edge(EdgeKind.LINKED, snapped.uuid, neighbour.uuid)]
    types, _, _ = spots_of(snapped, neighbour, raid_keystone, near_palette, edges=edges,
                           team=TEAM, ignore_near=[(20500.0, 0.0, 0.0)])
    assert types == []


def test_wall_run_ends_pair_up():
    a, b = piece("Pillar_Metal_C", 0, 0), piece("Pillar_Metal_C", 3000, 3000)
    c, d = piece("Pillar_Metal_C", 50000, 0), piece("Pillar_Metal_C", 50000, 1500)
    lone = piece("Pillar_Metal_C", 90000, 0)
    types, found, unpaired = spots_of(a, b, c, d, lone)
    assert types == ["wall_run", "wall_run"]
    run = next(s for s in found if a.uuid in s.markers)
    assert set(run.markers) == {a.uuid, b.uuid}
    assert run.yaw % 180 == pytest.approx(45)  # a wall run has no front: either way along it
    assert run.footprint[0] == pytest.approx(math.hypot(3000, 3000))
    assert [p.uuid for p in unpaired] == [lone.uuid]


def test_spots_group_into_locations_around_anchors():
    main = piece("Floor_Tek_C", 0, 0)
    towers = [piece("Floor_Quarter_Tek_C", 2000, 0), piece("Floor_Quarter_Tek_C", -2000, 0)]
    vault = piece("BP_TriFoundation_Metal_C", 0, 1500)
    far_main = piece("Floor_Tek_C", 100000, 0)
    huge = piece("Floor_Stone_C", 100500, 0)          # a bigger spot takes the nearby main in
    stray_tower = piece("Floor_Quarter_Tek_C", 300000, 0)
    _, found, _ = spots_of(main, *towers, vault, far_main, huge, stray_tower)
    locations, orphans = group_locations(found, radius=10000)
    by_anchor = {l.anchor.marker: sorted(s.spot_type for s in l.spots) for l in locations}
    assert by_anchor[main.uuid] == ["main", "tower", "tower", "vault"]
    assert by_anchor[huge.uuid] == ["huge", "main"]
    assert [s.marker for s in orphans] == [stray_tower.uuid]
    file = next(l for l in locations if l.anchor.marker == main.uuid).as_json()
    assert file[str(main.uuid)]["type"] == "main" and "location" in file[str(main.uuid)]


def test_location_files_load_back_including_older_ones():
    main = piece("Floor_Tek_C", 0, 0, yaw=30)
    tower = piece("Floor_Quarter_Tek_C", 2000, 0, yaw=-40)
    a, b = piece("Pillar_Metal_C", 0, 3000), piece("Pillar_Metal_C", 3000, 3000)
    _, found, _ = spots_of(main, tower, a, b)
    location = group_locations(found, radius=10000)[0][0]
    back = Location.from_json(location.as_json())
    assert back.anchor.marker == main.uuid
    assert [(s.spot_type, s.markers, s.footprint) for s in back.spots] == \
        [(s.spot_type, s.markers, s.footprint) for s in location.spots]
    for s, t in zip(back.spots, location.spots):
        assert s.position == pytest.approx(t.position) and s.yaw == pytest.approx(t.yaw)
    # An older file: a transform only, the tower first, no heading or footprint.
    older = {str(u): {"type": s["type"], "location": s["location"]} for u, s in reversed(list(location.as_json().items()))}
    back = Location.from_json(older)
    assert back.anchor.marker == main.uuid
    assert back.anchor.yaw == pytest.approx(30, abs=0.01) and back.anchor.footprint == (3600.0, 3600.0)
