"""Send a catalogue with pictures, and what a player earned and spent."""
import time

from arkparse.shop import ShopClient
from arkparse.shop.testing import FakeShop

PLAYER = 123456789
shop = ShopClient(FakeShop(players=[PLAYER]))  # simulated server, see ex_01_smallest_shop.py

# All tabs, in the mod's order
TABS = ("resource weapon armor saddle kit dino wild locate service bounty me admin scanner market board bag trait repair "
        "extras heads").split()
NAMES = {"resource": "Resources", "weapon": "Weapons", "me": "Points"}  # the tabs to show

# number, name, price, amount in a stack, tier (its stars)
GOODS = {
    "resource": [(0, "Metal Ingot", 260, 100, "medium"), (1, "Polymer", 900, 100, "advanced")],
    "weapon": [(2, "Crossbow", 400, 1, "starter")],
}
# An item's class gives its own picture. @P is /Game/PrimalEarth/CoreBlueprints
PICTURES = {
    0: "@P/Resources/PrimalItemResource_MetalIngot",
    1: "@P/Resources/PrimalItemResource_Polymer",
    2: "@P/Weapons/PrimalItem_WeaponCrossbow",
}


def pages(rows, longest=250):
    """Rows as texts that fit in one command each."""
    out = [""]
    for row in rows:
        if out[-1] and len(out[-1]) + len(row) >= longest:
            out.append("")
        out[-1] += ";" * bool(out[-1]) + row
    return out


count = {"me": 1}
for tab, goods in GOODS.items():
    texts = pages(["~".join(map(str, row)) for row in goods])
    count[tab] = len(texts)
    for n, text in enumerate(texts, 1):
        shop.push_state(f"cat_{tab}_{n}", rows=text)
for n, text in enumerate(pages([f"p{number}~{picture}" for number, picture in PICTURES.items()]), 1):
    shop.push_state(f"cat_pic_{n}", rows=f";{text};")  # pictures need a ; at both ends

# The list of tabs goes last, with a new ver: then the panels read all pages again.
shop.push_state("cat", secs=",".join(f"{tab}:{n}" for tab, n in count.items()),
                labs="|".join(NAMES.get(tab, "") for tab in TABS),
                qmul="1,1.5,2.5,4,7,12",  # price for each quality, Primitive to Ascendant
                bpmul="2.5",              # price for a blueprint
                ver=int(time.time()))

# The points, and the page My points: a line for the day, then its entries, newest first
shop.push_state(PLAYER, points=740)
shop.push_state(f"cat_me_1_{PLAYER}", rows=";".join([
    "#~Today~~-260~+500~",
    "0~Metal Ingot~100 x~-260~14:05~740",  # 0: the picture of row 0
    "*kill~Killed Bo~~+500~13:58~1000",    # *kill: a picture of the mod
]))

for page in ("cat", "cat_resource_1", "cat_pic_1", f"cat_me_1_{PLAYER}"):
    print(page, shop.cached_state(page))
