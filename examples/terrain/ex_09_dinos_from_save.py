"""Show the tamed dinos of a save file on the terrain.

Run it with your save and the map's name: python ex_09_dinos_from_save.py TheIsland_WP.ark theisland"""
import sys
from pathlib import Path

from arkparse import AsaSave
from arkparse.api import DinoApi
from arkparse.terrain import TerrainView, open_map

terrain = open_map(sys.argv[2])  # needs the terrain pack, see ex_01_ground_height.py

dinos = DinoApi(AsaSave(Path(sys.argv[1]))).get_all_tamed(include_cryopodded=False)
positions = [(d.location.x, d.location.y, d.location.z) for d in dinos.values() if d.location]
print("Tamed dinos:", len(positions))

view = TerrainView(terrain, "Tamed dinos")
view.points(positions, "Tamed dinos")
view.show()
