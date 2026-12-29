# Runs INSIDE the ARK DevKit (UE Python 3.11, no numpy). Sent by tools/devkit_extract/loot.py over remote exec.
# Reads its job from the JSON file named in PARAMS (patched in by the sender) and writes raw results as JSON.
#   mode "list": asset registry only (no loading): candidate loot classes plus name lists of items, engrams,
#                creatures and spawn containers.
#   mode "dump": loads classes[offset:offset+limit] and writes export_text() of their loot properties.
import json
import re
import time
import traceback

import unreal

PARAMS = "__PARAMS__"

with open(PARAMS, encoding="utf-8") as f:
    job = json.load(f)

AR = unreal.AssetRegistryHelpers.get_asset_registry()

LOOT_NATIVE = ("PrimalStructureItemContainer_SupplyCrate", "PrimalInventoryComponent", "PrimalSupplyCrateItemSets",
               "PrimalSupplyCrateItemSet", "PrimalStructureItemContainer")
NAME_NATIVE = {"items": ("PrimalItem",), "engrams": ("PrimalEngramEntry",), "creatures": ("PrimalDinoCharacter",),
               "spawn_containers": ("NPCSpawnEntriesContainer",)}

NAME_PATTERN = {"items": re.compile(r"^PrimalItem"), "engrams": re.compile(r"^EngramEntry"),
                "creatures": re.compile(r"_Character(_BP)?(_|$)"), "spawn_containers": re.compile(r"SpawnEntries")}


def tag(a, name):
    try:
        v = a.get_tag_value(name)
        return str(v) if v else ""
    except Exception:
        return ""


def native_of(a):
    v = tag(a, "NativeParentClass")
    # "/Script/CoreUObject.Class'/Script/ShooterGame.PrimalItem'" -> PrimalItem
    return v.rsplit(".", 1)[-1].strip("'\"") if v else ""


def list_mode():
    flt = unreal.ARFilter(class_paths=[unreal.TopLevelAssetPath("/Script/Engine", "Blueprint")],
                          package_paths=["/Game"], recursive_paths=True)
    assets = AR.get_assets(flt)
    loot, names = [], {k: [] for k in NAME_NATIVE}
    for a in assets:
        nat = native_of(a)
        pkg = str(a.package_name)
        name = str(a.asset_name)
        cls_path = f"{pkg}.{name}_C"
        if nat in ("", "Object", "PrimalStructureItemContainer_HordeCrate", "PrimalShipLootCrate") \
                and re.search(r"DinoDropInventory|SupplyCrate|LootItemSet|LootCrate", name) \
                and not re.search(r"Emitter|Explosion|SpawnEntries", name):
            # assets saved without the NativeParentClass tag, horde and ship crates: guess from the name,
            # the dump checks the class default object
            if "LootItemSets" in name:
                nat = "PrimalSupplyCrateItemSets"
            elif "LootItemSet" in name:
                nat = "PrimalSupplyCrateItemSet"
            elif "DinoDropInventory" in name:
                nat = "PrimalInventoryComponent"
            else:
                nat = "PrimalStructureItemContainer_SupplyCrate"
        if nat in LOOT_NATIVE:
            if nat == "PrimalStructureItemContainer" and "crate" not in name.lower() and "dam" not in name.lower() \
                    and "loot" not in name.lower() and "drop" not in name.lower() and "cache" not in name.lower():
                continue
            if nat == "PrimalInventoryComponent" and not any(k in name.lower() for k in ("drop", "loot", "dam", "crate", "boss", "nest")):
                continue
            loot.append({"name": name, "path": cls_path, "native": nat, "parent": tag(a, "ParentClass")})
        for key, natives in NAME_NATIVE.items():
            # by name too: many engram, creature and spawn-container Blueprints derive from another
            # Blueprint and carry no (or a Blueprint) NativeParentClass tag
            if nat in natives or (not nat or nat.endswith("_C")) and NAME_PATTERN[key].search(name):
                names[key].append({"name": name + "_C", "path": cls_path})
    return {"loot": loot, "names": names, "assets": len(assets)}


CRATE_PROPS = ["item_sets", "additional_item_sets", "item_sets_override", "additional_item_sets_override",
               "min_item_sets", "max_item_sets", "num_item_sets_power", "sets_random_without_replacement",
               "min_quality_multiplier", "max_quality_multiplier", "required_level_to_access",
               "max_level_to_access", "item_set", "is_bonus_crate", "b_is_bonus_crate"]


def export(v):
    if v is None:
        return None
    if isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, unreal.Array) or isinstance(v, (list, tuple)):
        return [export(x) for x in v]
    if isinstance(v, unreal.Class) or isinstance(v, unreal.Object):
        try:
            return {"object": v.get_path_name()}
        except Exception:
            return {"object": str(v)}
    if hasattr(v, "export_text"):
        try:
            return {"struct": v.export_text()}
        except Exception:
            pass
    return {"repr": repr(v)[:2000]}


def dump_mode():
    out = []
    items = job["classes"][job.get("offset", 0):job.get("offset", 0) + job.get("limit", 50)]
    for c in items:
        rec = {"path": c["path"], "name": c["name"], "native": c.get("native", "")}
        try:
            cls = unreal.load_object(None, c["path"])
            if cls is None:
                rec["error"] = "class did not load"
            else:
                cdo = unreal.get_default_object(cls)
                rec["cdo_type"] = type(cdo).__name__
                props = {}
                for p in CRATE_PROPS:
                    try:
                        props[p] = export(cdo.get_editor_property(p))
                    except Exception:
                        pass
                rec["props"] = props
        except Exception:
            rec["error"] = traceback.format_exc()[-800:]
        out.append(rec)
    return {"records": out}


t0 = time.time()
try:
    result = list_mode() if job["mode"] == "list" else dump_mode()
    result["ok"] = True
except Exception:
    result = {"ok": False, "error": traceback.format_exc()}
result["seconds"] = round(time.time() - t0, 1)
with open(job["out"], "w", encoding="utf-8") as f:
    json.dump(result, f)
print("LOOT_EXTRACT_DONE", job["mode"], result.get("ok"), result["seconds"])
