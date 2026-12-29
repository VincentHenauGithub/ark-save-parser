"""Compare the catalog with a local Beacon library and print the differences (nothing is copied).

Beacon keeps its library at %APPDATA%\\The ZAZ\\Beacon\\Libraries\\ArkSA.sqlite. This script only reads it to
point at keys our catalog lacks or types/defaults that disagree, so they can be checked by hand.

Run: python tools/config_catalog/beacon_check.py [path/to/ArkSA.sqlite]
"""
from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

from arkparse.config.catalog import Catalog

TYPES = {"Boolean": {"bool"}, "Numeric": {"int", "float", "indexed"}, "Text": {"text"}, "Structure": {"struct"},
         "Array": {"text", "struct"}}


def default_path() -> Path:
    return Path(os.environ.get("APPDATA", "")) / "The ZAZ" / "Beacon" / "Libraries" / "ArkSA.sqlite"


def _num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def check(db: Path, catalog: Catalog):
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    rows = con.execute("select file, header, key, value_type, default_value, max_allowed from ini_options "
                       "where file in ('Game.ini', 'GameUserSettings.ini')").fetchall()
    missing, types, defaults = [], [], []
    for file, header, key, vtype, default, max_allowed in rows:
        info = catalog.get(file, header, key)
        if info is None:
            missing.append(f"{file} [{header}] {key} ({vtype})")
            continue
        if vtype in TYPES and info.type not in TYPES[vtype]:
            types.append(f"{key}: catalog {info.type}, Beacon {vtype}")
        a, b = _num(info.default), _num(default)
        if a is not None and b is not None and abs(a - b) > 1e-6:
            defaults.append(f"{key}: catalog {info.default}, Beacon {default}")
        elif (info.default or "").lower() in ("true", "false") and (default or "").lower() in ("true", "false") \
                and info.default.lower() != default.lower():
            defaults.append(f"{key}: catalog {info.default}, Beacon {default}")
        if (max_allowed is None or (max_allowed or 1) > 1) and not info.repeat and vtype == "Structure":
            types.append(f"{key}: Beacon allows several lines, catalog says it does not repeat")
    beacon_keys = {(f.lower(), h.lower(), k.lower()) for f, h, k, *_ in rows}
    only_ours = [f"{k.file} [{k.section}] {k.key}" for k in catalog
                 if k.file != "CommandLine" and (k.file.lower(), k.section.lower(), k.key.lower()) not in beacon_keys]
    return missing, types, defaults, only_ours


def main():
    db = Path(sys.argv[1]) if len(sys.argv) > 1 else default_path()
    if not db.exists():
        print(f"No Beacon library at {db}")
        return 1
    missing, types, defaults, only_ours = check(db, Catalog.load())
    for title, items in (("In Beacon, not in the catalog", missing), ("Type differences", types),
                         ("Default differences", defaults), ("In the catalog, not in Beacon", only_ours)):
        print(f"\n## {title}: {len(items)}")
        for x in sorted(items):
            print("  " + x)
    return 0


if __name__ == "__main__":
    sys.exit(main())
