import time
from pathlib import Path
from typing import List

from arkparse.saves.asa_save import AsaSave
from arkparse.logging import ArkSaveLogger


def ex_07_reparse_updated_saves(paths: List[Path]):
    """
    Example 07: Parse a series of saves of the same map (e.g. successive
    autosaves) by handing each new save the previous one.

    Objects whose binary didn't change since the previous save are taken over
    instead of parsed again, and changed objects reuse their unchanged
    properties. Between two autosaves of a running server that is most of the
    work. The result is exactly what a fresh parse would give.
    """
    previous = None
    for path in paths:
        start = time.perf_counter()
        save = AsaSave(path, previous_save=previous)
        objects = save.get_game_objects()  # a full parse releases the previous save again
        elapsed = time.perf_counter() - start

        stats = save.reuse_stats
        if stats is None:
            print(f"{path.name}: {len(objects)} objects parsed in {elapsed:.1f}s")
        else:
            print(f"{path.name}: {len(objects)} objects in {elapsed:.1f}s "
                  f"({stats.adopted_objects} unchanged, {stats.changed_objects} changed, "
                  f"{stats.fresh_objects} new, {stats.reused_properties} properties reused)")

        if previous is not None:
            previous.close()
        previous = save
    return previous


if __name__ == "__main__":
    ArkSaveLogger.disable_all_logs()
    backup_dir = Path.cwd() / "backups"  # Change this to a folder with backups of one save
    ex_07_reparse_updated_saves(sorted(backup_dir.glob("*.ark"), key=lambda p: p.stat().st_mtime))
