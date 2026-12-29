"""Find the flattest ground around a place and put a generated base on it.

This only shows the base, it doesn't build it. To show one of your own, export it with
examples/base_api/ex_01_export_base_from_save.py and use:
    from arkparse.basegen import read_export
    view.base(read_export(Path("my_base")))"""
import numpy as np

from arkparse.basegen.generate import generate_main
from arkparse.basegen.spots import Spot
from arkparse.enums import ArkMap
from arkparse.parsing.struct.actor_transform import MapCoords
from arkparse.terrain import TerrainView, open_map

terrain = open_map("theisland")  # needs the terrain pack, see ex_01_ground_height.py
center = MapCoords(51, 47.5).as_actor_transform(ArkMap.THE_ISLAND)
SIZE = 12 * 300  # room for 12 foundations

# Heights every 4 m under a square of SIZE, for one place after the other.
offsets = np.arange(-SIZE / 2, SIZE / 2 + 1, 400)
dx, dy = [a.ravel() for a in np.meshgrid(offsets, offsets)]
best = None
for x in np.arange(center.x - 20000, center.x + 20000, 1200):
    for y in np.arange(center.y - 20000, center.y + 20000, 1200):
        z = terrain.ground_z_many(x + dx, y + dy)
        difference = z.max() - z.min()  # not a number when some ground is missing
        if (best is None or difference < best[0]) and terrain.water_z(x, y, z.max()) is None:
            best = (difference, x, y, z.max())

difference, x, y, z = best
print(f"Flattest spot: x={x:.0f} y={y:.0f} z={z:.0f}, {difference / 100:.1f} m between its highest and lowest point")

spot = Spot("main", [], (x, y, z), yaw=0, footprint=(SIZE, SIZE))
generated = generate_main(spot, tier="starter", seed=1, ground=terrain.ground_z)
print("Pieces:", len(generated.pieces))

view = TerrainView(terrain, "Base on flat ground")
view.base(generated.as_corpus_base())
view.show()
