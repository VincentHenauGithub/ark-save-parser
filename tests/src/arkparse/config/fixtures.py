"""Synthetic config files shaped like a real Nitrado/Beacon server's (no real secrets)."""

USER_CRATE = (
    'ConfigOverrideSupplyCrateItems=(SupplyCrateClassString="SupplyCrate_Level03_C",MinItemSets=1,MaxItemSets=1,'
    'NumItemSetsPower=1.0,bSetsRandomWithoutReplacement=true,ItemSets=((SetName="Skins",MinNumItems=1,MaxNumItems=2,'
    'NumItemsPower=1.0,SetWeight=1.0,bItemsRandomWithoutReplacement=true,ItemEntries=((EntryWeight=1.0,'
    'ItemClassStrings=("PrimalItemSkin_AberrantGhillieBoots_C","PrimalItemSkin_AberrantGhillieChest_C"),'
    'ItemsWeights=(1.0,1.0),MinQuantity=1,MaxQuantity=1,MinQuality=1.0,MaxQuality=1.0,bForceBlueprint=false,'
    'ChanceToBeBlueprintOverride=0.0)))))'
)

GAME_INI = (
    "[/script/shootergame.shootergamemode]\n"
    "AlphaKillXPMultiplier=1.33\n"
    "BabyCuddleIntervalMultiplier=0.004166667\n"
    "BabyMatureSpeedMultiplier=30\n"
    "bAllowCustomRecipes=true\n"
    "bDisableDinoDecayClaiming=False\n"
    "KillXPMultiplier=2\n"
    "XPMultiplier=3\n"
    'ConfigOverrideItemMaxQuantity=(ItemClassString="PrimalItemConsumable_Honey_C",Quantity=(MaxItemQuantity=50,bIgnoreMultiplier=true))\n'
    'ConfigOverrideItemMaxQuantity=(ItemClassString="PrimalItemResource_Stone_C",Quantity=(MaxItemQuantity=300,bIgnoreMultiplier=false))\n'
    "PerLevelStatsMultiplier_Player[0]=2\n"
    "PerLevelStatsMultiplier_Player[7]=5\n"
    + USER_CRATE + "\n"
    "SupplyCrateLootQualityMultiplier=0.25\n"
    "\n"
    "[Beacon]\n"
    "ManagedKeys=(Section=\"/script/shootergame.shootergamemode\",Keys=\"AlphaKillXPMultiplier,XPMultiplier\")\n"
    "InitialHash=abc\n"
    "Source=Deploy\n"
    "\n"
    "[/script/shootergame.shootergamemode]\n"
    "LimitReplicatorsPerSaddle=5\n"
)

GUS_INI = (
    "[/Script/Engine.GameUserSettings]\r\n"
    "bUseVSync=False\r\n"
    "\r\n"
    "[/Script/ShooterGame.ShooterGameUserSettings]\r\n"
    "MasterAudioVolume=1.000000\r\n"
    "\r\n"
    "[ServerSettings]\r\n"
    "ServerPassword=\r\n"
    "ServerAdminPassword=not-a-real-password\r\n"
    "DifficultyOffset=1\r\n"
    "OverrideOfficialDifficulty=5.0\r\n"
    "TamingSpeedMultiplier=5\r\n"
    "ActiveMods=928988,1234\r\n"
    "\r\n"
    "[PaleoArk]\r\n"
    "SomeModSetting = weird spacing ; and a comment-like tail\r\n"
    "; a real comment\r\n"
    "\r\n"
    "[SessionSettings]\r\n"
    "SessionName=Test server\r\n"
    "\r\n"
    "[MessageOfTheDay]\r\n"
    "Message=Welcome\\nto the server\r\n"
    "Duration=20"  # no final newline
)
