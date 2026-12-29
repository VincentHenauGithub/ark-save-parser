import json
from pathlib import Path

from arkparse.api.json_api import JsonApi

def test_export_objects(map_save, temp_file_folder: Path):
    """
    Test to export all objects from the current map's save file to JSON.
    """
    map_name, save = map_save
    JsonApi(save).export_all(export_folder_path=temp_file_folder / f"json_exports_{map_name.name.lower()}")

def test_export_items_of_every_class_is_an_option(rag_limited, temp_file_folder: Path):
    def export(**options):
        folder = temp_file_folder / "json_items"
        JsonApi(rag_limited).export_items(export_folder_path=folder, **options)
        return {item["UUID"]: item["ItemArchetype"] for item in json.loads((folder / "items.json").read_text())}

    usual, every = export(), export(all_item_classes=True)

    assert usual.items() <= every.items()
    added = {bp.rsplit("/", 1)[-1] for uuid, bp in every.items() if uuid not in usual}
    assert (len(usual), len(every)) == (1786, 1876)     # six of them are dropped eggs, in both
    assert added and all(name.startswith("PrimalItem") for name in added)
