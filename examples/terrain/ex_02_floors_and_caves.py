"""Look into a cave: follow its floor from the entrance, and find its deepest point."""
from arkparse.terrain import TerrainView, open_map

terrain = open_map("theisland")  # needs the terrain pack, see ex_01_ground_height.py
entrance = (-16200, -68200, 1530)  # just inside, near latitude 40, longitude 47

floor = terrain.cave_floor(*entrance)  # every spot you can walk to without coming outside
deepest = min(floor, key=lambda point: point[2])
print(f"{len(floor)} spots of 4 x 4 m, going down {(entrance[2] - deepest[2]) / 100:.0f} m")

# All floors above and below that one spot, from the top down.
x, y, z = deepest
for height, walkable, kind in terrain.floors(x, y):
    print(f"z {height}", "walkable" if walkable else "too steep")
print("On the mountain:", terrain.ground_z(x, y), "in the cave:", terrain.ground_z(x, y, below=z + 100))

view = TerrainView(terrain, "A cave")
view.cave(floor, "The cave")
view.points([entrance, deepest], label=["entrance", "deepest point"])
view.show()
