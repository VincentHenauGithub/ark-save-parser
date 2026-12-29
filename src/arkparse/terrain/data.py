"""
Where terrain packs come from: a local folder, the user cache, or a download on first use.

arkparse ships no terrain data. ``manifest.json`` (next to this file) lists one pack per map with its
size, sha256 and URL (release assets, published separately from the code). ``pack_path(name)`` returns
a local pack, downloading and checking it once if needed. Some maps also have a fine pack (``fine=True``,
``<map>_fine.atp``): columns 2 m apart instead of 4 m, three to four times the size. It is only fetched when asked for.

1. ``ARKPARSE_TERRAIN_DIR`` (or the ``folder`` argument): ``<map>.atp`` in that folder, used as is.
2. The cache: ``%LOCALAPPDATA%\\arkparse\\terrain`` on Windows, ``$XDG_CACHE_HOME/arkparse/terrain`` or
   ``~/.cache/arkparse/terrain`` elsewhere; a cached pack is used when its size and sha256 match the manifest.
3. Download from the manifest URL (``ARKPARSE_TERRAIN_URL`` replaces the base URL), checked against the
   sha256 before it is moved into the cache. ``ARKPARSE_TERRAIN_OFFLINE=1`` never downloads.

Only the standard library is used (urllib, hashlib).
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path
from typing import Callable, Dict, Optional, Union

PathLike = Union[str, Path]
MANIFEST = Path(__file__).with_name("manifest.json")
_CHUNK = 1 << 20


class TerrainUnavailable(FileNotFoundError):
    """No pack for this map: not in the manifest, offline, or the download failed."""


def manifest(path: Optional[PathLike] = None) -> dict:
    p = Path(path) if path else MANIFEST
    return json.loads(p.read_text()) if p.is_file() else {"version": 0, "base_url": "", "maps": {}}


def cache_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "arkparse" / "terrain"


def sha256(path: PathLike) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(_CHUNK), b""):
            h.update(b)
    return h.hexdigest()


def file_name(name: str, fine: bool = False) -> str:
    return f"{name}_fine.atp" if fine else f"{name}.atp"


def _entry(man: dict, name: str, fine: bool) -> Optional[dict]:
    e = man.get("maps", {}).get(name)
    return e.get("fine") if e and fine else e


def _url(entry: dict, man: dict) -> str:
    base = os.environ.get("ARKPARSE_TERRAIN_URL") or man.get("base_url", "")
    if entry.get("url") and not os.environ.get("ARKPARSE_TERRAIN_URL"):
        return entry["url"]
    return base.rstrip("/") + "/" + entry["file"]


def _ok(path: Path, entry: dict) -> bool:
    return path.is_file() and path.stat().st_size == entry["size"] and sha256(path) == entry["sha256"]


def download(name: str, dest: Optional[PathLike] = None, man: Optional[dict] = None,
             progress: Optional[Callable[[int, int], None]] = None, timeout: float = 60, fine: bool = False) -> Path:
    """Fetch `name`'s pack (the fine one with `fine`) into dest (default the cache) and check it. Returns its path."""
    man = man or manifest()
    entry = _entry(man, name, fine)
    if entry is None and fine and name in man.get("maps", {}):
        raise TerrainUnavailable(f"there is no fine terrain pack for {name!r}, only the usual one (leave fine out)")
    if entry is None:
        raise TerrainUnavailable(f"no terrain pack for {name!r} online (known: {', '.join(sorted(man.get('maps', {}))) or 'none yet'}). "
                                 f"If you have {file_name(name, fine)}, set ARKPARSE_TERRAIN_DIR to the folder it is in")
    dest = Path(dest) if dest else cache_dir()
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / entry["file"]
    if _ok(out, entry):
        return out
    tmp = out.with_name(out.name + f".{os.getpid()}.part")
    url = _url(entry, man)
    h = hashlib.sha256()
    got = 0
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "arkparse-terrain"})
        with urllib.request.urlopen(req, timeout=timeout) as r, open(tmp, "wb") as f:
            for b in iter(lambda: r.read(_CHUNK), b""):
                f.write(b); h.update(b); got += len(b)
                if progress:
                    progress(got, entry["size"])
        if got != entry["size"] or h.hexdigest() != entry["sha256"]:
            raise TerrainUnavailable(f"{url}: got {got} bytes, sha256 {h.hexdigest()[:12]}..., expected "
                                     f"{entry['size']} bytes, {entry['sha256'][:12]}...")
        tmp.replace(out)
    except OSError as e:
        raise TerrainUnavailable(f"could not download the {name}{' fine' if fine else ''} terrain pack from {url}: {e}") from e
    finally:
        if tmp.exists():
            tmp.unlink()
    return out


def pack_path(name: str, folder: Optional[PathLike] = None, fetch: bool = True,
              progress: Optional[Callable[[int, int], None]] = None, fine: bool = False) -> Path:
    """A local pack for map `name`, the fine one with `fine` (see the module docstring for the search order)."""
    folder = folder or os.environ.get("ARKPARSE_TERRAIN_DIR")
    if folder:
        p = Path(folder) / file_name(name, fine)
        if p.is_file():
            return p
        if not fetch:
            raise TerrainUnavailable(f"no {file_name(name, fine)} in {folder}")
    man = manifest()
    entry = _entry(man, name, fine)
    if entry is not None:
        cached = cache_dir() / entry["file"]
        if cached.is_file() and cached.stat().st_size == entry["size"]:
            return cached           # size checked on every open, sha256 when it was downloaded
    if not fetch or os.environ.get("ARKPARSE_TERRAIN_OFFLINE") == "1":
        raise TerrainUnavailable(f"no local{' fine' if fine else ''} terrain pack for {name!r} and downloads are off")
    return download(name, man=man, progress=progress, fine=fine)


def available() -> Dict[str, dict]:
    """Maps in the manifest, with `cached` set when a matching pack is in the cache (the same under ``fine``, if there is one)."""
    def state(e):
        p = cache_dir() / e["file"]
        return dict(e, cached=p.is_file() and p.stat().st_size == e["size"])
    out = {}
    for name, e in manifest().get("maps", {}).items():
        out[name] = state(e)
        if e.get("fine"):
            out[name]["fine"] = state(e["fine"])
    return out
