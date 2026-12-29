"""Follow the ground from one place to another, and find the steepest part."""
import numpy as np

from arkparse.enums import ArkMap
from arkparse.parsing.struct.actor_transform import MapCoords
from arkparse.terrain import TerrainView, open_map

terrain = open_map("theisland")  # needs the terrain pack, see ex_01_ground_height.py
start = MapCoords(51, 47.5).as_actor_transform(ArkMap.THE_ISLAND)
end = MapCoords(43, 57).as_actor_transform(ArkMap.THE_ISLAND)

steps = 300
x = np.linspace(start.x, end.x, steps)
y = np.linspace(start.y, end.y, steps)
z = terrain.ground_z_many(x, y)  # many points at once is much faster than one by one

climb = np.diff(z)
steepest = int(np.nanargmax(np.abs(climb)))
step = np.hypot(x[1] - x[0], y[1] - y[0])
print(f"{step * (steps - 1) / 100:.0f} m long, {np.nansum(climb[climb > 0]) / 100:.0f} m up in total")
print(f"Steepest: {climb[steepest] / 100:+.1f} m over {step / 100:.0f} m")

path = [p for p in zip(x, y, z) if not np.isnan(p[2])]  # leave out points without ground
view = TerrainView(terrain, "Route")
view.route(path, "Route")
view.points([path[0], path[-1], (x[steepest], y[steepest], z[steepest])], label=["start", "end", "steepest"])
view.show()
