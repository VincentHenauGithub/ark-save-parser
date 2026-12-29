"""Genesis has two worlds above each other: the ocean on top and the other biomes below."""
from arkparse.terrain import TerrainView, open_map

terrain = open_map("genesis")  # needs the terrain pack, see ex_01_ground_height.py
x, y = 126000, 180000

ocean = terrain.ground_z(x, y)
biomes = terrain.ground_z(x, y, below=100_000)  # everything under z 100000 is the lower world
print(f"Ocean world: {ocean:.0f}, other biomes: {biomes:.0f}")

view = TerrainView(terrain, "Genesis, the lower world", below=100_000)
view.points([(x, y, biomes)], label=["here"])
view.show()
