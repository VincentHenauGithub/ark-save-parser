from dataclasses import dataclass, field
from typing import List, Optional, Callable
from uuid import UUID
    


@dataclass
class GameObjectReaderConfiguration:
    uuid_filter: Optional[Callable[[UUID], bool]] = None
    blueprint_name_filter: Optional[Callable[[Optional[str]], bool]] = None
    property_names: List[str] = field(default_factory=list)
    selected_property_names: List[str] = field(default_factory=list)
    excluded_property_names: List[str] = field(default_factory=list)
    # Also return the objects of the hibernation store (building pieces the game
    # took out of the world, see arkparse.saves.hibernation). They are read only.
    include_hibernated: bool = True
