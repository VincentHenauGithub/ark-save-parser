"""Collect what `DinoFactory` needs to know per species, from real saves.

    python extract_dino_species.py ../../src/arkparse/assets/dino_species.json <save.ark> [<save.ark> ...]

A dino's status component is an object of its own, of a class (and with an
object name) that is particular to the species and can't be derived from the
dino's blueprint. Every dino in the given saves -- wild, tamed and cryopodded --
contributes the pair it was seen with; the most common one is kept. Species
already in the output file are kept unless seen again, so saves can be added
over several runs.

Wild dinos also give the team the game puts their species in (the most common
one is kept), and wild adults the taming affinity they require at their level,
which the game sets once when it spawns a dino: it is fitted per species as
`base + per_level * (level - 1)` when the points lie on that line.
"""
import collections
import gc
import json
import sys
from pathlib import Path

sys.path.insert(0, "src")
from arkparse.saves.asa_save import AsaSave
from arkparse.api.dino_api import DinoApi
from arkparse.logging import ArkSaveLogger
from arkparse.object_model.dinos.tamed_dino import TamedDino

ArkSaveLogger.disable_all_logs()

out_path = Path(sys.argv[1])
known = json.loads(out_path.read_text()) if out_path.exists() else {}
status = collections.defaultdict(collections.Counter)
affinity = collections.defaultdict(set)
wild_team = collections.defaultdict(collections.Counter)

for save_path in map(Path, sys.argv[2:]):
    try:
        save = AsaSave(save_path, read_only=True)
        dinos = DinoApi(save).get_all(include_cryos=True)
    except Exception as e:
        print(f"Skipping {save_path}: {e!r}")
        continue
    for dino in dinos.values():
        stats = dino.stats.object if dino.stats is not None else None
        # A few dinos' MyCharacterStatusComponent leads elsewhere (a player pawn,
        # a structure) or, in cryopods, to a status component read without its class.
        if stats is None or not stats.names or not stats.blueprint.startswith("/") \
                or "Status" not in stats.blueprint.rsplit(".", 1)[-1]:
            continue
        status[dino.object.blueprint][(stats.blueprint, stats.names[0])] += 1
        tamed = isinstance(dino, TamedDino)
        team = dino.object.get_property_value("TargetingTeam")
        if not tamed and team is not None:
            wild_team[dino.object.blueprint][team] += 1
        required = dino.object.get_property_value("RequiredTameAffinity")
        if not tamed and required is not None and not dino.object.get_property_value("bIsBaby", False):
            affinity[dino.object.blueprint].add((dino.stats.base_level, round(required, 3)))
    print(f"{save_path}: {len(dinos)} dinos, {len(status)} species so far")
    del save, dinos
    gc.collect()


def fit(points):
    """(base, per_level) when every point lies on one line, else None."""
    levels = sorted(points)
    if len({level for level, _ in levels}) < 2:
        return None
    (l0, a0), (l1, a1) = levels[0], levels[-1]
    per_level = (a1 - a0) / (l1 - l0)
    base = a0 - per_level * (l0 - 1)
    if all(abs(base + per_level * (level - 1) - a) <= max(0.01, 1e-4 * abs(a)) for level, a in levels):
        return [round(base, 3), round(per_level, 4)]
    return None


unfitted = []
for blueprint, seen in status.items():
    (status_class, status_name), _ = seen.most_common(1)[0]
    entry = {"status_component": status_class, "status_component_name": status_name}
    if wild_team.get(blueprint):
        entry["wild_team"] = wild_team[blueprint].most_common(1)[0][0]
    elif "wild_team" in known.get(blueprint, {}):
        entry["wild_team"] = known[blueprint]["wild_team"]
    line = fit(affinity.get(blueprint, ()))
    if line is not None:
        entry["tame_affinity"] = line
    elif len(affinity.get(blueprint, ())) > 1:
        unfitted.append(blueprint)
    elif "tame_affinity" in known.get(blueprint, {}):
        entry["tame_affinity"] = known[blueprint]["tame_affinity"]
    if len(seen) > 1:
        print(f"{blueprint}: several status components seen, keeping the most common: {dict(seen)}")
    known[blueprint] = entry

out_path.write_text(json.dumps(dict(sorted(known.items())), indent=1) + "\n")
print(f"Wrote {len(known)} species to {out_path}; "
      f"{sum('tame_affinity' in e for e in known.values())} with a taming affinity line")
if unfitted:
    print("Affinity not on a line for:", *unfitted, sep="\n  ")
