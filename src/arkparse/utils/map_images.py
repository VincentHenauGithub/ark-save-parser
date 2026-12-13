from typing import List, Optional

from arkparse.enums import ArkMap
from importlib.resources import files


def _image_base(map: ArkMap) -> str:
    # Genesis's images are named after GENESIS whichever enum member names the map.
    return "GENESIS" if map.is_genesis else map.name


def map_sub_maps(map: ArkMap) -> List[str]:
    """
    The map's sub-maps: separate coordinate spaces, each with its own image
    (Genesis: ``Ocean`` and ``OtherBiomes``). Empty for an ordinary map.
    """
    from arkparse.parsing.struct.actor_transform import MapCoordinateParameters

    return [d.sub_map_name for d in MapCoordinateParameters(map).map_data if d.sub_map_name]


def get_map_image_file(map: ArkMap, sub_map: Optional[str] = None):
    """
    The map's image. A map with sub-maps has one image per sub-map; without
    ``sub_map`` its first sub-map's image is returned.
    """
    package = 'arkparse.assets'
    base = _image_base(map)
    subs = map_sub_maps(map)
    if subs:
        sub = next((s for s in subs if sub_map and s.casefold() == sub_map.casefold()), subs[0])
        names = [f"{base}_{sub}"]
    else:
        names = [base]
    for name in names:
        for suffix in (".PNG", ".png"):
            try:
                with open(files(package) / f"{name}{suffix}", 'rb') as img_path:
                    return img_path
            except FileNotFoundError:
                continue
    raise FileNotFoundError(f"Could not find the image file for the map '{map.name}'"
                            f"{f' ({sub_map})' if sub_map else ''}, you can add it to the assets folder in the arkparse package.")
