"""Are these positions on the ground, in the air, or under the map?"""
from arkparse.terrain import TerrainView, open_map

terrain = open_map("theisland")  # needs the terrain pack, see ex_01_ground_height.py
x, y = 224600, -11800

positions = []
for east, up in ((0, 100), (2000, 4000), (4000, -3000)):  # 1 m and 40 m above the ground, and 30 m under it
    positions.append((x + east, y, terrain.ground_z(x + east, y) + up))

xs, ys, zs = zip(*positions)
found = terrain.probe(xs, ys, zs)

verdicts = ["on the ground", "in the air", "under the map", "nothing below it"]
labels = [verdicts[v] for v in found["verdict"]]
for position, label, height in zip(positions, labels, found["agl"]):
    print([round(v) for v in position], label, f"({height / 100:.1f} m above the floor below)")

view = TerrainView(terrain, "Position check")
view.points(positions, label=labels)
view.show()
