"""Extract every loot table from the ARK DevKit into raw JSON, then build assets/loot/vanilla.json.

Needs a running DevKit (any map; TestMapArea starts fastest) and the remote-exec client ``ue_exec.py``
(see the ark-devkit skill). Steps:

    python tools/devkit_extract/loot.py extract --work <dir>    # asks the editor, in batches; resumable
    python tools/devkit_extract/loot.py items --work <dir>      # item defaults (stack size, crafting cost)
    python tools/devkit_extract/loot.py build --work <dir>      # raw JSON -> src/arkparse/assets/loot/*.json

``extract`` writes ``list.json`` (registry scan) and ``raw_<n>.json`` per batch into ``--work`` and skips
batches that already exist, so a crash costs one batch. It stops after 3 failed batches in a row.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
DEFAULT_TOOLS = Path(r"D:\ARK servers\Ascended\terrain_scans\tools")
BATCH = 40


def _ue(tools: Path):
    sys.path.insert(0, str(tools))
    import ue_exec  # noqa: E402
    return ue_exec


def run_job(ue_exec, job: dict, work: Path, timeout: int = 900) -> dict:
    params = work / "params.json"
    out = Path(job["out"])
    if out.exists():
        out.unlink()
    params.write_text(json.dumps(job), encoding="utf-8")
    code = (HERE / "loot_in_editor.py").read_text(encoding="utf-8").replace("__PARAMS__", params.as_posix())
    # ExecuteFile treats a first line that looks like a path as a file name: send a real file instead
    script = work / "loot_job.py"
    script.write_text(code, encoding="utf-8")
    r = ue_exec.run(script.as_posix(), exec_mode="ExecuteFile", timeout=timeout, discover=60)
    if not out.exists():
        tail = " | ".join(o.get("output", "")[-300:] for o in r.get("output", [])[-5:])
        raise RuntimeError(f"editor wrote no result (success={r.get('success')}): {tail}")
    data = json.loads(out.read_text(encoding="utf-8"))
    if not data.get("ok"):
        raise RuntimeError(data.get("error", "unknown editor error")[-1000:])
    return data


def extract(work: Path, tools: Path) -> int:
    ue_exec = _ue(tools)
    work.mkdir(parents=True, exist_ok=True)
    listing = work / "list.json"
    if not listing.exists():
        data = run_job(ue_exec, {"mode": "list", "out": str(work / "list.tmp.json")}, work, timeout=1800)
        listing.write_text(json.dumps(data), encoding="utf-8")
    data = json.loads(listing.read_text(encoding="utf-8"))
    classes = data["loot"]
    print(f"registry: {data['assets']} blueprints, {len(classes)} loot candidates, "
          + ", ".join(f"{k} {len(v)}" for k, v in data["names"].items()), flush=True)
    failures = 0
    for n, off in enumerate(range(0, len(classes), BATCH)):
        raw = work / f"raw_{n:03d}.json"
        if raw.exists():
            continue
        t0 = time.time()
        try:
            res = run_job(ue_exec, {"mode": "dump", "classes": classes, "offset": off, "limit": BATCH,
                                    "out": str(work / f"raw_{n:03d}.tmp.json")}, work)
            raw.write_text(json.dumps(res), encoding="utf-8")
            errs = sum(1 for r in res["records"] if r.get("error"))
            print(f"PROGRESS batch {n} ({off}+{BATCH} of {len(classes)}) in {time.time() - t0:.0f}s, "
                  f"{errs} class errors", flush=True)
            failures = 0
        except Exception as e:  # noqa: BLE001 - report and keep going, the watchdog decides
            failures += 1
            print(f"BATCH FAILED {n}: {type(e).__name__}: {str(e)[:500]}", flush=True)
            if failures >= 3:
                print("STOP: 3 failed batches in a row", flush=True)
                return 2
    # second pass: shared set assets that crates reference but the registry scan did not list
    for round_ in range(3):
        missing = _missing_refs(work)
        if not missing:
            break
        n = 900 + round_
        raw = work / f"raw_{n:03d}.json"
        print(f"fetching {len(missing)} referenced set assets (round {round_ + 1})", flush=True)
        res = run_job(ue_exec, {"mode": "dump", "classes": missing, "offset": 0, "limit": len(missing),
                                "out": str(work / f"raw_{n:03d}.tmp.json")}, work)
        raw.write_text(json.dumps(res), encoding="utf-8")
    print("EXTRACT_DONE", flush=True)
    return 0


def _missing_refs(work: Path) -> list:
    import re
    have, refs = set(), set()
    for p in sorted(work.glob("raw_[0-9][0-9][0-9].json")):
        for r in json.loads(p.read_text(encoding="utf-8"))["records"]:
            have.add(r["path"])
            text = json.dumps(r.get("props", {}))
            refs.update(m.group(1) for m in re.finditer(r"BlueprintGeneratedClass'(/Game/[^'\\]+)'", text))
            for k in ("item_sets_override", "additional_item_sets_override"):
                v = (r.get("props") or {}).get(k)
                if isinstance(v, dict) and v.get("object"):
                    refs.add(v["object"].split("'")[-2] if "'" in v["object"] else v["object"])
    out = []
    for ref in sorted(refs - have):
        name = ref.rsplit(".", 1)[-1]
        out.append({"name": name[:-2] if name.endswith("_C") else name, "path": ref, "native": "PrimalSupplyCrateItemSet"})
    return out


def extract_items(work: Path, tools: Path) -> int:
    """Item defaults (stack size, crafting cost, display name) for every item class in list.json."""
    ue_exec = _ue(tools)
    items = json.loads((work / "list.json").read_text(encoding="utf-8"))["names"]["items"]
    for n, off in enumerate(range(0, len(items), 300)):
        raw = work / f"items_{n:03d}.json"
        if raw.exists():
            continue
        params = work / "params.json"
        params.write_text(json.dumps({"classes": items, "offset": off, "limit": 300,
                                      "out": str(work / f"items_{n:03d}.tmp.json")}), encoding="utf-8")
        code = (HERE / "items_in_editor.py").read_text(encoding="utf-8").replace("__PARAMS__", params.as_posix())
        script = work / "items_job.py"
        script.write_text(code, encoding="utf-8")
        ue_exec.run(script.as_posix(), exec_mode="ExecuteFile", timeout=900, discover=60)
        tmp = work / f"items_{n:03d}.tmp.json"
        if not tmp.exists():
            print(f"ITEM BATCH FAILED {n}", flush=True)
            return 2
        tmp.replace(raw)
        print(f"PROGRESS items {off + 300}/{len(items)}", flush=True)
    print("ITEMS_DONE", flush=True)
    return 0


def build(work: Path) -> int:
    sys.path.insert(0, str(ROOT / "src"))
    from arkparse.config.loot.repository import build_from_raw
    stats = build_from_raw(work, ROOT / "src" / "arkparse" / "assets" / "loot")
    print(json.dumps(stats, indent=1))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["extract", "items", "build"])
    ap.add_argument("--work", required=True, type=Path)
    ap.add_argument("--tools", default=DEFAULT_TOOLS, type=Path)
    a = ap.parse_args()
    if a.step == "extract":
        return extract(a.work, a.tools)
    if a.step == "items":
        return extract_items(a.work, a.tools)
    return build(a.work)


if __name__ == "__main__":
    sys.exit(main())
