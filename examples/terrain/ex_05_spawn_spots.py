"""Pick random spots to spawn raptors around a place: on land, and not on a steep slope."""
import random

from arkparse.enums import ArkMap
from arkparse.parsing.struct.actor_transform import MapCoords
from arkparse.terrain import TerrainView, open_map

terrain = open_map("theisland")  # needs the terrain pack, see ex_01_ground_height.py
center = MapCoords(51, 47.5).as_actor_transform(ArkMap.THE_ISLAND)


def is_flat(x, y, z):
    """The ground 4 m around is at most 1 m higher or lower."""
    around = [terrain.ground_z(x + dx, y + dy) for dx, dy in ((400, 0), (-400, 0), (0, 400), (0, -400))]
    return all(a is not None and abs(a - z) < 100 for a in around)


spots = []
while len(spots) < 20:
    x = center.x + random.uniform(-15000, 15000)
    y = center.y + random.uniform(-15000, 15000)
    z = terrain.ground_z(x, y)
    if z is None or terrain.water_z(x, y, z) is not None or not is_flat(x, y, z):
        continue
    spots.append((x, y, terrain.spawn_z(x, y, "Raptor")))  # the height a standing raptor has

for x, y, z in spots:
    print(f"{x:.0f} {y:.0f} {z:.0f}")

view = TerrainView(terrain, "Spawn spots")
view.points(spots, "Raptors")
view.show()
