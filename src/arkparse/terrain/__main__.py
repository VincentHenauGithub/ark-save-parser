"""
    python -m arkparse.terrain list                         maps in the manifest, and which are cached
    python -m arkparse.terrain fetch <map>|all [--fine]     download packs into the cache (--fine: the 2 m ones)
    python -m arkparse.terrain build <terrain_scans> <out> [map ...] [--base-url URL] [--quant CM]
                                                            make packs from scans, plus a manifest.json for them
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from . import data
from .lookup import map_dir, read_water
from .seas import SEA_LEVEL, seas_of
from .pack import QUANT_CM, write_pack
from .zsp import header, load

DEFAULT_BASE_URL = "https://github.com/VincentHenauGithub/ark-save-parser/releases/download/terrain-v1"


def build(root: Path, out: Path, names=None, base_url: str = DEFAULT_BASE_URL, quant: int = QUANT_CM) -> dict:
    """Packs for every scanned map under root (or `names`) into out, and out/manifest.json."""
    root, out = Path(root), Path(out)
    if not names:
        names = sorted(p.name[: -len("_4m_grid")] for p in root.glob("*_4m_grid") if p.is_dir())
    man_f = out / "manifest.json"
    man = json.loads(man_f.read_text()) if man_f.is_file() else {"version": 1, "base_url": base_url, "maps": {}}
    man["base_url"] = base_url
    for name in names:
        folder = map_dir(name, root)
        if folder is None:
            print(f"{name}: no scan, skipped", flush=True)
            continue
        t0 = time.time()
        paths = sorted(folder.glob("tile_*.zsp")) or sorted(folder.glob("tile_*.zmp"))
        heads = [header(p) for p in paths]
        step = heads[0][6]
        x0, y0 = min(h[0] for h in heads), min(h[1] for h in heads)
        wf = root / f"{name}_water.json"
        water = read_water(wf) if wf.is_file() else []
        f = out / f"{name}.atp"
        write_pack(f, name, (load(p) for p in paths), step, x0, y0, SEA_LEVEL.get(name), water, quant,
                   extra={"source": folder.name + ("/store" if folder.parent.name == "store" else ""),
                          "built": time.strftime("%Y-%m-%d")},
                   seas=[s.as_dict() for s in seas_of(name)])
        man["maps"][name] = {**man["maps"].get(name, {}), "file": f.name, "size": f.stat().st_size, "sha256": data.sha256(f), "tiles": len(paths)}
        man_f.parent.mkdir(parents=True, exist_ok=True)
        man_f.write_text(json.dumps(man, indent=1))
        print(f"{name}: {len(paths)} tiles, {f.stat().st_size / 1e6:.1f} MB, {time.time() - t0:.0f} s", flush=True)
    return man


def main(argv) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__); return 0
    cmd, rest = argv[0], argv[1:]
    if cmd == "list":
        for name, e in sorted(data.available().items()):
            f = e.get("fine")
            print(f"{name:14s} {e['size'] / 1e6:7.1f} MB  {'cached' if e['cached'] else '':6s}"
                  + (f"  fine {f['size'] / 1e6:7.1f} MB  {'cached' if f['cached'] else ''}" if f else ""))
        print("cache:", data.cache_dir())
        return 0
    if cmd == "fetch":
        fine = "--fine" in rest
        rest = [r for r in rest if r != "--fine"]
        names = sorted(n for n, e in data.manifest().get("maps", {}).items() if not fine or e.get("fine")) if rest == ["all"] else rest
        for name in names:
            p = data.download(name, fine=fine, progress=lambda g, t: print(f"\r{name}: {g / 1e6:.1f}/{t / 1e6:.1f} MB", end="", flush=True))
            print(f"\r{name}: {p}")
        return 0
    if cmd == "build":
        base, quant, pos = DEFAULT_BASE_URL, QUANT_CM, []
        i = 0
        while i < len(rest):
            if rest[i] == "--base-url":
                base = rest[i + 1]; i += 2
            elif rest[i] == "--quant":
                quant = int(rest[i + 1]); i += 2
            else:
                pos.append(rest[i]); i += 1
        if len(pos) < 2:
            print(__doc__); return 2
        build(Path(pos[0]), Path(pos[1]), pos[2:], base, quant)
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
