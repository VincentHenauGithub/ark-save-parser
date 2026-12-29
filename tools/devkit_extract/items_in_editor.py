# Runs INSIDE the ARK DevKit. Dumps item defaults (stack size, crafting cost, name) for a batch of item classes.
import json
import time
import traceback

import unreal

PARAMS = "__PARAMS__"
with open(PARAMS, encoding="utf-8") as f:
    job = json.load(f)

PROPS = ["max_item_quantity", "descriptive_name_base", "base_crafting_resource_requirements", "item_type",
         "b_is_engram", "blueprint_time_to_craft", "base_item_weight", "spoiling_time"]


def export(v):
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, unreal.Text):
        return str(v)
    if isinstance(v, unreal.Array):
        return [export(x) for x in v]
    if isinstance(v, unreal.Object):
        try:
            return {"object": v.get_path_name()}
        except Exception:
            return {"object": str(v)}
    if hasattr(v, "export_text"):
        try:
            return {"struct": v.export_text()}
        except Exception:
            pass
    return str(v)[:300]


t0 = time.time()
out = []
for c in job["classes"][job["offset"]:job["offset"] + job["limit"]]:
    rec = {"path": c["path"], "name": c["name"]}
    try:
        cls = unreal.load_object(None, c["path"])
        if cls is None:
            rec["error"] = "class did not load"
        else:
            cdo = unreal.get_default_object(cls)
            for p in PROPS:
                try:
                    rec[p] = export(cdo.get_editor_property(p))
                except Exception:
                    pass
    except Exception:
        rec["error"] = traceback.format_exc()[-400:]
    out.append(rec)
with open(job["out"], "w", encoding="utf-8") as f:
    json.dump({"ok": True, "records": out, "seconds": round(time.time() - t0, 1)}, f)
print("ITEMS_DONE", len(out))
