def short_class_name(blueprint: str) -> str:
    """The short name of a blueprint class, made from the class itself: `Rex` for `/Game/.../Rex_Character_BP.Rex_Character_BP_C`."""
    to_strip_end = [
        "_C",
        "_BP"
    ]

    to_strip_start = [
        "PrimalItemResource_",
        "PrimalItemAmmo_",
        "BP_"
    ]

    to_replace = {
        "_Character_BP": "",
        "_ASA_C": "",
        "StructureBP_": "",
        "PrimalItemStructure_": "",
        "PrimalItem_": "",
        "PrimalItem": "",
        "DinoCharacterStatus_BP": "Status",
    }

    short = blueprint.split('/')[-1].split('.')[0]

    for old, new in to_replace.items():
        short = short.replace(old, new)

    for strip in to_strip_end:
        if short.endswith(strip):
            short = short[:-len(strip)]

    for strip in to_strip_start:
        if short.startswith(strip):
            short = short[len(strip):]

    return short
