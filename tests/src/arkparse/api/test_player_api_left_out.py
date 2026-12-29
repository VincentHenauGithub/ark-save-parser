"""PlayerApi tells which players and tribes it left out, and why."""
from types import SimpleNamespace
from uuid import UUID

import pytest

from arkparse.api import LeftOutRecord, PlayerApi, player_api


def reader():
    def read(data: bytes, from_store: bool):
        text = data.decode()
        if text == "old":
            raise RuntimeError("Unsupported archive version 5")
        if text == "broken":
            raise ValueError("no name table")
        return SimpleNamespace(id_=int(text), tribe_id=int(text), member_ids=[], unique_id=text)
    return read


@pytest.fixture(autouse=True)
def readers(monkeypatch):
    monkeypatch.setattr(player_api, "ArkPlayer", reader())
    monkeypatch.setattr(player_api, "ArkTribe", reader())
    monkeypatch.setattr(player_api.MissionLeaderboards, "from_save", lambda save: None)


def api_of(folder, players=(), tribes=(), **kwargs) -> PlayerApi:
    for ending, contents in (("arkprofile", players), ("arktribe", tribes)):
        for content in contents:
            (folder / f"{content}.{ending}").write_text(content)
    return PlayerApi(SimpleNamespace(save_dir=folder, profile_data_in_saves=lambda: False), no_pawns=True, **kwargs)


def test_nothing_left_out(tmp_path):
    api = api_of(tmp_path, ["1", "2"], ["3"])
    assert (api.left_out_players, api.left_out_tribes) == ([], [])


def test_files_that_cannot_be_read(tmp_path):
    api = api_of(tmp_path, ["1", "broken", "2"], ["3", "broken"], ignore_error=True)
    assert sorted(p.id_ for p in api.players) == [1, 2]
    assert [t.tribe_id for t in api.tribes] == [3]
    assert api.left_out_players == [LeftOutRecord("ValueError: no name table", path=tmp_path / "broken.arkprofile")]
    assert api.left_out_tribes == [LeftOutRecord("ValueError: no name table", path=tmp_path / "broken.arktribe")]


def test_without_ignore_error_it_still_raises(tmp_path):
    with pytest.raises(ValueError, match="no name table"):
        api_of(tmp_path, ["1", "broken"])


def test_an_unsupported_archive_is_listed_also_without_ignore_error(tmp_path):
    api = api_of(tmp_path, ["1", "old"], ["old"])
    assert [p.id_ for p in api.players] == [1]
    assert [r.path.name for r in api.left_out_players + api.left_out_tribes] == ["old.arkprofile", "old.arktribe"]
    assert "Unsupported archive version" in api.left_out_players[0].reason


def test_records_of_the_store_go_by_their_uuid(monkeypatch):
    good, bad, tribe = UUID(int=11), UUID(int=12), UUID(int=13)
    store = SimpleNamespace(player_data_pointers={good: 1, bad: 1}, tribe_data_pointers={tribe: 1}, players_data={}, tribes_data={},
                            get_ark_profile_raw_data=lambda key: b"1" if key == good else b"broken", get_ark_tribe_raw_data=lambda key: b"broken")
    monkeypatch.setattr(player_api, "_TribeAndPlayerData", lambda data: store)
    save = SimpleNamespace(save_dir=None, profile_data_in_saves=lambda: True, get_custom_value=lambda name: b"")
    api = PlayerApi(save, no_pawns=True, ignore_error=True)
    assert [p.id_ for p in api.players] == [1]
    assert api.left_out_players == [LeftOutRecord("ValueError: no name table", uuid=bad)]
    assert api.left_out_tribes == [LeftOutRecord("ValueError: no name table", uuid=tribe)]
