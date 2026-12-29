"""How deep is a lake? Measures its water every 10 metres."""
from arkparse.enums import ArkMap
from arkparse.parsing.struct.actor_transform import MapCoords
from arkparse.terrain import TerrainView, open_map

terrain = open_map("theisland")  # needs the terrain pack, see ex_01_ground_height.py
lake = MapCoords(45.6, 24.7).as_actor_transform(ArkMap.THE_ISLAND)

shallow, deep = [], []
deepest = 0
for dx in range(-15000, 15001, 1000):
    for dy in range(-15000, 15001, 1000):
        x, y = lake.x + dx, lake.y + dy
        bottom = terrain.ground_z(x, y)
        if bottom is None:
            continue
        surface = terrain.water_z(x, y, bottom)  # None on dry land
        if surface is None:
            continue
        depth = surface - bottom
        (deep if depth > 500 else shallow).append((x, y, bottom))
        deepest = max(deepest, depth)
print(f"Deepest point: {deepest / 100:.1f} m")

view = TerrainView(terrain, "Water depth")
view.points(shallow, "up to 5 m deep")
view.points(deep, "deeper than 5 m")
view.show()
