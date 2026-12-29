from arkparse.basegen.structure_items import item_for, mod_of, palette_items, tokens


def _item(cls):
    match = item_for(cls)
    return (match.item.rsplit(".", 1)[-1], match.variant) if match else None


def test_items_for_pieces_and_their_variants():
    assert _item("Floor_Metal_C") == ("PrimalItemStructure_MetalFloor_C", False)
    assert _item("Wall_Tek_C") == ("PrimalItemStructure_TekWall_C", False)
    # Thin, flat and half pillars come from the pillar item's variant menu.
    assert _item("Pillar_Flat_Thin_Metal_C") == ("PrimalItemStructure_MetalPillar_C", True)
    assert _item("Floor_Quarter_Tek_C") == ("PrimalItemStructure_TekFloor_C", True)
    assert _item("Doorframe_Short_Stone_C") == ("PrimalItemStructure_StoneWall_C", True)
    # Names that follow no pattern.
    assert _item("ElectricGenerator_C") == ("PrimalItemStructure_PowerGenerator_C", False)
    assert _item("StructureTurretBaseBP_Heavy_C") == ("PrimalItemStructure_HeavyTurret_C", False)
    assert _item("Metal_Platform_BP_Small_C") == ("PrimalItemStructure_Metal_CliffPlatform_C", False)
    # A base-game piece gets the base game's item, not a mod's look-alike.
    assert mod_of(item_for("Pillar_Half_Tek_C").item) is None
    assert item_for("Not_A_Structure_C") is None


def test_tokens_split_both_naming_styles():
    assert tokens("Pillar_Flat_Thin_Metal_C") == {"pillar", "flat", "thin", "metal"}
    assert tokens("/Game/X/PrimalItemStructure_MetalPillar.PrimalItemStructure_MetalPillar_C") == {"metal", "pillar"}


def test_palette_items_one_per_item():
    items, unknown = palette_items()
    assert len({i.item for i in items}) == len(items)
    pieces = [p for i in items for p in i.pieces]
    assert len(pieces) == len(set(pieces))
    assert "Pillar_Flat_Thin_Tek_C" in pieces and "StructureTurretTek_C" in pieces
    assert all(isinstance(u, str) for u in unknown)
