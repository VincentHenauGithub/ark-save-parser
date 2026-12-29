"""Add the inventory class of each species to the table of `DinoFactory`, from real saves.

    python extract_dino_inventories.py ../../src/arkparse/assets/dino_species.json <save.ark> [<save.ark> ...]

The inventory of a tame is an object of a class particular to its species, which can't be
derived from the dino's blueprint. Every tame in the world contributes the class it has; the
most common one is kept. Everything else in the table stays as `extract_dino_species.py` wrote it.
"""
import collections
import json
import sys
from pathlib import Path

from arkparse.api.dino_api import DinoApi
from arkparse.logging import ArkSaveLogger
from arkparse.saves.asa_save import AsaSave

ArkSaveLogger.disable_all_logs()

out_path = Path(sys.argv[1])
known = json.loads(out_path.read_text())
seen = collections.defaultdict(collections.Counter)

for save_path in map(Path, sys.argv[2:]):
    try:
        save = AsaSave(save_path, read_only=True)
        tames = DinoApi(save).get_all_tamed(include_cryopodded=False)
    except Exception as e:
        print(f"Skipping {save_path}: {e!r}")
        continue
    for dino in tames.values():
        if dino.inv_uuid is not None and save.is_in_db(dino.inv_uuid):
            class_ = save.get_class_of_uuid(dino.inv_uuid)
            if class_ and class_.startswith("/") and "Inventory" in class_.rsplit(".", 1)[-1]:
                seen[dino.object.blueprint][class_] += 1
    print(f"{save_path.name}: {len(tames)} tames, {len(seen)} species so far")
    del save, tames

for blueprint, classes in seen.items():
    if len(classes) > 1:
        print(f"{blueprint}: {dict(classes)}")
    if blueprint in known:
        known[blueprint]["inventory"] = classes.most_common(1)[0][0]
    else:
        print(f"Not in the table: {blueprint}")

out_path.write_text(json.dumps(dict(sorted(known.items())), indent=1) + "\n")
print(f"{sum('inventory' in e for e in known.values())} of {len(known)} species have an inventory class")
