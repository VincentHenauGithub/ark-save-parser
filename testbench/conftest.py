"""
Testbench conftest.

Drop an ARK save (the ``<Map>_WP`` folder, or just its ``.ark`` file) anywhere
under ``testbench/test_save/`` and run ``pytest`` from this directory. The save is
autodetected recursively, parsed once per session, and exercised by every test.

Assertions are snapshot-based: counts are recorded on the first run and compared
on later runs (see snapshot.py). No map-specific expected values are hardcoded, so
any save works.
"""
from __future__ import annotations

import re
import shutil
import threading
from collections import Counter

import pytest
from pathlib import Path

from arkparse import AsaSave
from arkparse.logging import ArkSaveLogger

from snapshot import Snapshot
from debug import FailedObjectDumper, StructMismatchRecorder, DEBUG_DIR

# --------------------------------------------------------------------------- #
# Logging: errors/warnings on, the noisy levels off, strict object validation.
# --------------------------------------------------------------------------- #
ArkSaveLogger.disable_all_logs()
ArkSaveLogger.set_log_level(ArkSaveLogger.LogTypes.ERROR, True)
ArkSaveLogger.set_log_level(ArkSaveLogger.LogTypes.WARNING, True)
ArkSaveLogger.set_log_level(ArkSaveLogger.LogTypes.INFO, True)
ArkSaveLogger.allow_invalid_objects(False)
# Also hard-fail on mod-namespace objects (not just /Game/ & /Script/). Set to
# True if your save uses mods arkparse can't fully parse and you want to proceed.
ArkSaveLogger.allow_invalid_mod_objects(False)
# Parallel parsing (free-threaded builds) runs in worker threads, whose logs are
# dropped by default; without this their warnings never print.
ArkSaveLogger.enable_worker_logging(True)

TEST_SAVE_DIR = Path(__file__).parent / "test_save"


class WarningCollector:
    """Counts every ``ArkSaveLogger.warning_log`` call for an end-of-run summary.

    Warnings are grouped by their shape (UUIDs and numbers masked), so the same
    warning hit on many objects collapses into one line with a count.
    """

    _UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
    _NUMBER = re.compile(r"\d+")

    def __init__(self):
        self.counts: Counter[str] = Counter()
        self.examples: dict[str, str] = {}
        self._lock = threading.Lock()
        original = ArkSaveLogger.warning_log

        def warning_log(message: str):
            self.record(message)
            original(message)

        ArkSaveLogger.warning_log = staticmethod(warning_log)

    def record(self, message: str):
        shape = self._NUMBER.sub("N", self._UUID.sub("<uuid>", str(message)))
        with self._lock:
            self.counts[shape] += 1
            self.examples.setdefault(shape, str(message))


WARNINGS = WarningCollector()


def pytest_terminal_summary(terminalreporter):
    if not WARNINGS.counts:
        terminalreporter.write_sep("=", "arkparse warnings: none", green=True)
        return
    total = sum(WARNINGS.counts.values())
    terminalreporter.write_sep(
        "=", f"arkparse warnings: {total} total, {len(WARNINGS.counts)} distinct", yellow=True
    )
    for shape, count in WARNINGS.counts.most_common():
        terminalreporter.write_line(f"{count:>7}x  {WARNINGS.examples[shape]}")


def pytest_addoption(parser: pytest.Parser):
    parser.addoption(
        "--update-snapshot",
        action="store_true",
        default=False,
        help="Overwrite stored snapshot metrics with the current run's values.",
    )


def _find_ark_save() -> Path | None:
    """Locate the first .ark file anywhere under test_save/."""
    if not TEST_SAVE_DIR.exists():
        return None
    matches = sorted(TEST_SAVE_DIR.rglob("*.ark"))
    return matches[0] if matches else None


@pytest.fixture(scope="session")
def save_file() -> Path:
    path = _find_ark_save()
    if path is None:
        pytest.skip(
            f"No .ark save found under {TEST_SAVE_DIR}. "
            "Drop a save (or its folder) there and re-run."
        )
    print(f"\nUsing save file: {path}")
    return path


@pytest.fixture(scope="session")
def dumper():
    """Registers the failed-object dumper + struct-mismatch recorder and clears
    last run's dumps.

    - Objects that fail to parse are captured to ``debug_dumps/<class>/<key>/``
      (binary + structured print + names + a standalone reparse.py).
    - Non-fatal struct size mismatches are recorded under
      ``debug_dumps/_struct_mismatches/`` (deduped by struct type + a summary).
    See debug.py.
    """
    if DEBUG_DIR.exists():
        shutil.rmtree(DEBUG_DIR)
    d = FailedObjectDumper()
    recorder = StructMismatchRecorder()
    ArkSaveLogger.set_object_failure_handler(d)
    ArkSaveLogger.set_struct_mismatch_handler(recorder)
    d.struct_mismatches = recorder  # expose for tests/inspection
    yield d
    recorder.flush()
    ArkSaveLogger.set_object_failure_handler(None)
    ArkSaveLogger.set_struct_mismatch_handler(None)


@pytest.fixture(scope="session")
def save(save_file: Path, dumper: FailedObjectDumper) -> AsaSave:
    """The parsed save, shared across the whole session (parsed once).

    Parsing is done in two phases so that *all* failures are captured in one run:

    1. Parse with mod failures allowed so every failing object is dumped to
       ``debug_dumps/`` (rather than aborting at the first one).
    2. If anything failed, raise a clean summary pointing at the dumps. This
       errors the fixture (and every test depending on it); the structured
       parser logs and dump paths are printed right above.
    """
    # The reparse.py helpers reload from the save, so the dumper needs its path.
    dumper.save_path = save_file

    s = AsaSave(save_file)
    print("\n[testbench] parsing all game objects (flushes parser logs)...")

    # Phase 1: allow mod failures so the dumper sees every one.
    ArkSaveLogger.allow_invalid_mod_objects(True)
    objects = s.get_game_objects()
    ArkSaveLogger.allow_invalid_mod_objects(False)

    faulty = s.faulty_objects
    print(f"[testbench] parsed {len(objects)} objects, faulty={faulty}")

    if dumper.dumped:
        print(f"[testbench] {len(dumper.dumped)} failed object(s) dumped under {DEBUG_DIR}:")
        for path in dumper.dumped:
            print(f"  - {path}")
    return s


@pytest.fixture(scope="session")
def save_key(save_file: Path, save: AsaSave) -> str:
    """A stable identity for this save, used to name its snapshot file."""
    try:
        map_name = str(save.save_context.map_name)
    except Exception:
        map_name = "unknown"
    size = save_file.stat().st_size
    safe_map = "".join(c if c.isalnum() else "_" for c in map_name)
    return f"{safe_map}_{size}"


@pytest.fixture(scope="session")
def snapshot(save_key: str, request: pytest.FixtureRequest):
    """Session-scoped snapshot; flushed once after all tests complete."""
    snap = Snapshot(save_key, update=request.config.getoption("--update-snapshot"))
    yield snap
    snap.flush()
