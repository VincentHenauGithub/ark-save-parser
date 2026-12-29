"""
Terrain from the DevKit collision scans: ground height, multi-floor surfaces and water for ARK maps.

    from arkparse.terrain import TerrainView, open_map
    t = open_map("astraeos")          # the map's pack: ARKPARSE_TERRAIN_DIR, the cache, or a download
    t.ground_z(x, y); t.spawn_z(x, y, "Raptor")
    TerrainView(t).show()             # look at it in the browser (terrain.view)

arkparse ships no terrain data: packs (``terrain.pack``, one ``.atp`` file per map) are downloaded once
per map and cached (``terrain.data``). The full scans (``<map>_4m_grid`` folders, ``terrain.zsp``) are
made in the DevKit; ``open_map(name, root)`` reads them directly, and ``python -m arkparse.terrain build``
turns them into packs.
"""
from .data import TerrainUnavailable
from .lookup import SPECIES_GAP_CM, Terrain, map_dir, open_map
from .seas import SEA_LEVEL, Sea, sea_z, seas_of
from .view import TerrainView

__all__ = ["SEA_LEVEL", "SPECIES_GAP_CM", "Sea", "Terrain", "TerrainUnavailable", "TerrainView", "map_dir", "open_map",
           "sea_z", "seas_of"]
