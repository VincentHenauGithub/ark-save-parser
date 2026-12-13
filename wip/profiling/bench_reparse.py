"""Benchmark: reparsing an updated save with AsaSave(path, previous_save=...)
against parsing it fresh.

usage: python bench_reparse.py <previous.ark> <new.ark> [--json out.json] [--reps N]

The previous save is parsed once (fully) and then handed to every reparse
scenario; it is not modified by being attached. Each scenario builds its own
new AsaSave. Scenarios, each timed fresh vs. with the previous save:

  open           AsaSave(...) only: header, actor transforms, game time objects
  actor_xforms   reading the ActorTransforms table alone (record reuse)
  full           open + get_game_objects() (object + property reuse)
  full_no_props  the same with reuse_properties=False (object reuse only)
  changed_only   parsing only the objects whose binary changed (property reuse)
  filtered       open + a property-filtered, selective get_game_objects()
  by_id          open + get_game_object_by_id() for 2000 objects
  by_id_warm     the 2000 lookups alone, SQLite cache warmed first (on a large
                 save, cold point lookups dominate `by_id` and hide the parse)

Measured on two autosaves of a 300 MB Astraeos save 2h20m apart
(tests/test_data/set_4/astraeos_wp, 16.54.11 -> 19.14.11: 263k of 299k objects
unchanged, 30k changed, 5k new), Python 3.13 with the GIL:

  open            1.66s ->  1.64s   1.0x  (file copy + header; the day-cycle object changed)
  actor_xforms    0.27s ->  0.22s   1.2x  (128k of 135k records reused)
  full           33.6s  ->  7.0s    4.8x
  full_no_props  33.6s  ->  7.5s    4.5x
  changed_only    3.32s ->  2.14s   1.6x  (274k of 518k properties reused)
  filtered       10.8s  ->  3.2s    3.4x
  by_id           2.28s ->  2.36s   1.0x  (cold SQLite lookups dominate)
  by_id_warm      0.56s ->  0.45s   1.3x

Two autosaves 24h apart (05.10 21.37 -> 06.10 21.40: 137k unchanged, 134k
changed, 25k new): full 36.5s -> 17.4s, 2.1x.
"""
import argparse
import gc
import json
import random
import sys
import time
from pathlib import Path

from arkparse import AsaSave
from arkparse.logging import ArkSaveLogger
from arkparse.object_model.ark_game_object import ArkGameObject
from arkparse.parsing import ArkBinaryParser, GameObjectReaderConfiguration

ArkSaveLogger.disable_all_logs()

DINO_PROPS = ["bIsFemale", "DinoID1", "DinoID2", "TamedName", "TamingTeamID", "BaseCharacterLevel",
              "MyCharacterStatusComponent", "MyInventoryComponent", "bIsBaby", "BabyAge"]


def close(result):
    """Close every AsaSave in `result` and collect, outside any timed region
    (a collection with a parsed save alive takes seconds)."""
    items = result if isinstance(result, tuple) else (result,)
    for item in items:
        if isinstance(item, AsaSave):
            item.close()
    gc.collect()


def timed(fn, reps=1):
    """Best wall time of `fn` over `reps` runs; only the last result is kept,
    earlier ones are closed outside the timed region."""
    best, result = None, None
    for _ in range(reps):
        if result is not None:
            close(result)
            result = None
        gc.collect()
        start = time.perf_counter()
        result = fn()
        elapsed = time.perf_counter() - start
        best = elapsed if best is None else min(best, elapsed)
    return best, result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("previous")
    ap.add_argument("new")
    ap.add_argument("--json")
    ap.add_argument("--reps", type=int, default=1)
    ap.add_argument("--only", nargs="*")
    args = ap.parse_args()
    prev_path, new_path = Path(args.previous), Path(args.new)
    want = lambda name: not args.only or name in args.only

    print(f"previous: {prev_path.name}\nnew:      {new_path.name}")
    t, previous = timed(lambda: AsaSave(prev_path))
    t2, _ = timed(lambda: previous.get_game_objects())
    print(f"(previous parsed in {t + t2:.1f}s, {len(previous.get_game_objects())} objects)\n")
    results = {"previous": prev_path.name, "new": new_path.name, "scenarios": {}}

    def record(name, fresh, reparse, extra=None):
        results["scenarios"][name] = {"fresh_s": fresh, "reparse_s": reparse,
                                      "speedup": fresh / reparse if reparse else None, **(extra or {})}
        line = f"{name:<14} fresh {fresh:8.3f}s   reparse {reparse:8.3f}s   {fresh / reparse:6.1f}x"
        if extra:
            line += "   " + ", ".join(f"{k}={v}" for k, v in extra.items())
        print(line, flush=True)

    # ------------------------------------------------------------------ open
    if want("open"):
        fresh, s = timed(lambda: AsaSave(new_path), args.reps); close(s); s = None
        reparse, s = timed(lambda: AsaSave(new_path, previous_save=previous), args.reps)
        st = s.reuse_stats
        close(s)
        s = None
        record("open", fresh, reparse, {"adopted": st.adopted_objects})

    # ------------------------------------------------------------ actor_xforms
    if want("actor_xforms"):
        s = AsaSave(new_path, previous_save=previous)
        reuse = s._reuse
        raw = s.get_custom_value("ActorTransforms").byte_buffer
        fresh, _ = timed(lambda: ArkBinaryParser(raw, s.save_context).read_actor_transforms(), max(3, args.reps))
        reparse, (at, _) = timed(lambda: reuse.read_actor_transforms(ArkBinaryParser(raw, s.save_context)), max(3, args.reps))
        fresh_at, _ = ArkBinaryParser(raw, s.save_context).read_actor_transforms()
        assert at.keys() == fresh_at.keys()
        reused = sum(1 for k in at if at[k] is previous.save_context.actor_transforms.get(k))
        close(s)
        s = None
        record("actor_xforms", fresh, reparse, {"records": len(at), "reused": reused})

    # ------------------------------------------------------------------- full
    if want("full"):
        def full(**kw):
            s = AsaSave(new_path, **kw)
            return s, len(s.get_game_objects())
        fresh, r = timed(lambda: full(), args.reps)
        n = r[1]
        close(r)
        r = None
        reparse, r = timed(lambda: full(previous_save=previous), args.reps)
        st = r[0].reuse_stats
        close(r)
        r = None
        record("full", fresh, reparse, {"objects": n, "adopted": st.adopted_objects, "changed": st.changed_objects,
                                        "new": st.fresh_objects, "reused_props": st.reused_properties})
        if want("full_no_props"):
            no_props, r = timed(lambda: full(previous_save=previous, reuse_properties=False), args.reps)
            st = r[0].reuse_stats
            close(r)
            r = None
            record("full_no_props", fresh, no_props, {"adopted": st.adopted_objects})

    # ------------------------------------------------------------ changed_only
    if want("changed_only"):
        s = AsaSave(new_path, previous_save=previous)
        reuse = s._reuse
        changed = []
        for key, value in s.save_connection.connection.execute("SELECT key, value FROM game"):
            obj_uuid = s.save_connection.byte_array_to_uuid(key)
            old = previous.save_connection.parsed_objects.get(obj_uuid)
            if old is not None and not reuse.is_unchanged(old, value):
                changed.append((obj_uuid, value, old))

        def parse_changed(with_reuse):
            reused = 0
            for obj_uuid, value, old in changed:
                reader = ArkBinaryParser(value, s.save_context)
                class_name, *_ = ArkGameObject.read_name(obj_uuid, reader)
                hint = reuse.property_reuse(old, value) if with_reuse else None
                ArkGameObject(obj_uuid, class_name, reader, property_reuse=hint)
                reused += hint.reused if hint else 0
            return reused
        fresh, _ = timed(lambda: parse_changed(False), args.reps)
        reparse, reused = timed(lambda: parse_changed(True), args.reps)
        total_props = sum(len(o.properties) for _, _, o in changed)
        close(s)
        s = None
        record("changed_only", fresh, reparse, {"objects": len(changed), "reused_props": reused,
                                                "of_props": total_props,
                                                "changed_bytes": sum(len(v) for _, v, _ in changed)})

    # --------------------------------------------------------------- filtered
    if want("filtered"):
        config = GameObjectReaderConfiguration(property_names=["DinoID1"], selected_property_names=DINO_PROPS)

        def filtered(**kw):
            s = AsaSave(new_path, **kw)
            return s, len(s.get_game_objects(config))
        fresh, r = timed(lambda: filtered(), args.reps)
        n = r[1]
        close(r)
        r = None
        reparse, r = timed(lambda: filtered(previous_save=previous), args.reps)
        close(r)
        r = None
        record("filtered", fresh, reparse, {"objects": n})

    # ------------------------------------------------------------------ by_id
    if want("by_id"):
        keys = list(previous.get_game_objects().keys())
        random.Random(1).shuffle(keys)
        keys = keys[:2000]

        def by_id(**kw):
            s = AsaSave(new_path, **kw)
            for k in keys:
                if s.is_in_db(k):
                    s.get_game_object_by_id(k)
            return s
        fresh, r = timed(lambda: by_id(), args.reps)
        close(r)
        r = None
        reparse, r = timed(lambda: by_id(previous_save=previous), args.reps)
        close(r)
        r = None
        record("by_id", fresh, reparse, {"objects": len(keys)})

    if want("by_id_warm"):
        keys = list(previous.get_game_objects().keys())
        random.Random(1).shuffle(keys)
        keys = keys[:2000]

        def lookups(**kw):
            best = None
            for _ in range(max(3, args.reps)):
                s = AsaSave(new_path, **kw)
                for k in keys:
                    if s.is_in_db(k):
                        s.save_connection.get_game_obj_binary(k)
                elapsed, _ = timed(lambda: [s.get_game_object_by_id(k) for k in keys if s.is_in_db(k)])
                best = elapsed if best is None else min(best, elapsed)
                close(s)
                s = None
            return best
        record("by_id_warm", lookups(), lookups(previous_save=previous), {"objects": len(keys)})

    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=2))


if __name__ == "__main__":
    sys.exit(main())
