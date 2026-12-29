"""How high is the ground? Look up a spot and see it in 3D.

All examples here need the map's terrain pack, a file such as theisland.atp. arkparse downloads it the first
time. If you get "no terrain pack", it isn't online yet: put the .atp file in a folder of your own and set the
environment variable ARKPARSE_TERRAIN_DIR to that folder."""
from arkparse.enums import ArkMap
from arkparse.parsing.struct.actor_transform import MapCoords
from arkparse.terrain import TerrainView, open_map

terrain = open_map("theisland")

spot = MapCoords(51, 47.5).as_actor_transform(ArkMap.THE_ISLAND)  # latitude and longitude to x and y
z = terrain.ground_z(spot.x, spot.y)  # None where the map has no ground
print(f"The ground at 51, 47.5 is at x={spot.x:.0f} y={spot.y:.0f} z={z:.0f}")

view = TerrainView(terrain, "Ground height")
view.points([(spot.x, spot.y, z)], label=[f"51, 47.5: z {z:.0f}"])
view.show()  # opens in your browser
