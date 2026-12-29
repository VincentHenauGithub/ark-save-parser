"""Cleaning the temp folder: only what earlier runs left, and never in the way of another program."""
import os
import time

from arkparse.utils import tm_files
from arkparse.utils.tm_files import _clear_left_behind

LONG_AGO = time.time() - 2 * tm_files._LEFT_BEHIND_AFTER


def _file(path, when=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    if when is not None:
        os.utime(path, (when, when))
    return path


def test_old_files_go_and_recent_ones_stay(tmp_path):
    old = _file(tmp_path / "old.ark", LONG_AGO)
    deep = _file(tmp_path / "run" / "deeper" / "old.bin", LONG_AGO)
    recent = _file(tmp_path / "recent.ark")
    beside = _file(tmp_path / "other" / "recent.bin")
    _file(tmp_path / "other" / "old.bin", LONG_AGO)

    _clear_left_behind(tmp_path)

    assert not old.exists() and not deep.exists() and not (tmp_path / "run").exists()
    assert recent.exists() and beside.exists() and [p.name for p in (tmp_path / "other").iterdir()] == ["recent.bin"]


def test_a_file_that_cannot_be_removed_is_left(tmp_path, monkeypatch):
    locked = _file(tmp_path / "locked.ark", LONG_AGO)
    other = _file(tmp_path / "other.ark", LONG_AGO)
    unlink = type(locked).unlink

    def refuse(path, *args, **kwargs):
        if path.name == "locked.ark":
            raise PermissionError("in use by another program")
        unlink(path, *args, **kwargs)
    monkeypatch.setattr(type(locked), "unlink", refuse)

    _clear_left_behind(tmp_path)

    assert locked.exists() and not other.exists()


def test_files_another_program_removes_at_the_same_time(tmp_path, monkeypatch):
    for number in range(4):
        _file(tmp_path / f"{number}.ark", LONG_AGO)
    lstat = type(tmp_path).lstat

    def gone(path, *args, **kwargs):
        if path.name == "1.ark":
            path.unlink(missing_ok=True)
        return lstat(path, *args, **kwargs)
    monkeypatch.setattr(type(tmp_path), "lstat", gone)

    _clear_left_behind(tmp_path)

    assert list(tmp_path.iterdir()) == []


def test_no_folder_yet(tmp_path):
    _clear_left_behind(tmp_path / "not there")
