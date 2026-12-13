"""Write the template `Cryopod.from_dino` stamps new cryopods from.

    python make_cryopod_dino_template.py <save.ark> ../../src/arkparse/assets/templates/item

Takes a vanilla cryopod holding a dino and blanks its CustomItemData (no dino,
zeroed tooltip values; `from_dino` rewrites it as a whole anyway). The name
positions are recorded while parsing rather than found by scanning the bytes for
name ids, which could also match inside the dino's compressed data.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, "src")
from arkparse.saves.asa_save import AsaSave
from arkparse.api.dino_api import DinoApi
from arkparse.object_model.cryopods.embedded_writer import (
    parse_with_name_positions, replace_custom_item_data, save_name_writer)
from arkparse.parsing.struct.object_reference import ObjectReference

VANILLA = "PrimalItem_WeaponEmptyCryopod_C"
REQUIRED = {"CustomItemDatas", "AssociatedDinoID1", "AssociatedDinoID2", "SavedDurability",
            "LastAutoDurabilityDecreaseTime", "OwnerInventory", "ItemID"}
DROPPED = {"bIsInitialItem"}

save = AsaSave(Path(sys.argv[1]), read_only=True)
out_dir = Path(sys.argv[2])
writer = save_name_writer(save)

for uuid, obj in save.get_game_objects(DinoApi._cryopod_reader_config()).items():
    if not obj.blueprint.endswith(VANILLA) or not REQUIRED <= {p.name for p in obj.properties}:
        continue
    datas = obj.get_property_value("CustomItemDatas")
    if len(datas) != 1 or not datas[0].byte_arrays or not datas[0].byte_arrays[0].data:
        continue
    break
else:
    raise SystemExit("No vanilla cryopod holding a dino found")

binary = bytearray(save.get_parser_for_game_object(uuid).byte_buffer)
for prop in sorted(obj.properties, key=lambda p: -p.name_position):
    if prop.name in DROPPED:
        del binary[prop.name_position:prop.name_position + len(prop.bytes)]

obj, _ = parse_with_name_positions(binary, uuid, obj.blueprint, save.save_context)
prop = obj.find_property("CustomItemDatas")
data = prop.value[0]
for array in data.byte_arrays:
    array.data, array.size = b"", 0
data.doubles = [0.0] * len(data.doubles)
data.floats = [0.0] * len(data.floats)
data.strings = [None] * len(data.strings)
null = ObjectReference()
null.type, null.value = ObjectReference.TYPE_UUID, "00000000-0000-0000-0000-000000000000"
data.classes = [null] * len(data.classes)
data.painting_id_map = [p for p in data.painting_id_map]
for pair in data.painting_id_map:
    pair.value = 0
binary = replace_custom_item_data(binary, prop, data.to_bytes(writer))

obj, positions = parse_with_name_positions(binary, uuid, obj.blueprint, save.save_context)
names = {str(p): save.save_context.get_name(int.from_bytes(binary[p:p + 4], "little")) for p in positions}

(out_dir / "cryopod_dino").write_bytes(bytes(binary))
(out_dir / "cryopod_dino_n.json").write_text(json.dumps(names, indent=4))
print(f"Wrote cryopod_dino ({len(binary)} bytes, {len(names)} names) from {uuid}:",
      [p.name for p in obj.properties])
