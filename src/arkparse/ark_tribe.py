import json
from typing import List, Optional
from pathlib import Path
from dataclasses import dataclass
from arkparse.parsing import ArkPropertyContainer
from arkparse.parsing.ark_archive import ArkArchive
from arkparse.parsing.struct.ark_tribe_alliance import ArkTribeAlliance
from arkparse.parsing.struct.ark_tribe_rank_group import ArkTribeRankGroup
from arkparse.tribe_log import TribeEvent, TribeLogEntry
from arkparse.utils.json_utils import DefaultJsonEncoder


@dataclass
class ArkTribe:
    _archive: ArkArchive
    properties: ArkPropertyContainer

    name: str
    owner_id: int
    tribe_id: int
    members: List[str]
    member_ids: List[int]
    admin_ids: List[int]                    # player ids; the owner isn't always among them
    last_name_change_time: Optional[float]  # in game time, None when the name never changed
    alliances: List[ArkTribeAlliance]       # those in tribe files of the older format can't be read and are left out
    rank_groups: List[ArkTribeRankGroup]
    member_ranks: List[int]                 # rank per member, in the order of member_ids; empty without rank groups
    tribe_log: List[str]
    log_index: int
    nr_of_dinos: int

    def __init__(self, archive_data: bytes, from_store: bool):
        self._archive = ArkArchive(archive_data, from_store)

        self.properties = self._archive.get_object_by_class("/Script/ShooterGame.PrimalTribeData")
        if not self.properties:
            raise ValueError("Failed to find tribe data.")
        
        # Parse 'TribeData'
        tribe_data_prop = self.properties.find_property("TribeData")
        if not tribe_data_prop:
            raise ValueError("Missing 'TribeData' property.")
        if tribe_data_prop.type != "Struct":
            raise ValueError("'TribeData' property is not of type 'Struct'.")
        if not isinstance(tribe_data_prop.value, ArkPropertyContainer):
            raise ValueError("'TribeData' property value is not an ArkPropertyContainer.")

        tribe_data = tribe_data_prop.value

        # Parse 'TribeName' -> name
        name_prop = tribe_data.find_property("TribeName")
        if not name_prop:
            raise ValueError("Missing 'TribeName' property.")
        if name_prop.type != "String":
            raise ValueError("'TribeName' property is not of type 'String'.")
        self.name = name_prop.value

        # Parse 'OwnerPlayerDataId' -> owner_id
        owner_id_prop = tribe_data.find_property("OwnerPlayerDataId")
        if not owner_id_prop:
            raise ValueError("Missing 'OwnerPlayerDataId' property.")
        if owner_id_prop.type not in ["UInt32", "Int"]:
            raise ValueError("'OwnerPlayerDataId' property is not of type 'UInt32' or 'Int'.")
        self.owner_id = owner_id_prop.value

        # Parse 'TribeID' -> tribe_id
        tribe_id_prop = tribe_data.find_property("TribeID")
        if not tribe_id_prop:
            raise ValueError("Missing 'TribeID' property.")
        if tribe_id_prop.type != "Int":
            raise ValueError("'TribeID' property is not of type 'Int'.")
        self.tribe_id = tribe_id_prop.value

        # Parse 'MembersPlayerName' -> members
        members_prop = tribe_data.find_property("MembersPlayerName")
        if members_prop and members_prop.type == "Array":
            self.members = members_prop.value
        else:
            self.members = []

        # Parse 'MembersPlayerDataID' -> member_ids
        member_ids_prop = tribe_data.find_property("MembersPlayerDataID")
        if member_ids_prop and member_ids_prop.type == "Array":
            self.member_ids = member_ids_prop.value
        else:
            self.member_ids = []

        # Left out of the save when there are none
        def items(name: str) -> list:
            return [item for item in tribe_data.get_array_property_value(name, []) if item is not None]

        self.admin_ids = items("TribeAdmins")
        self.alliances = items("TribeAlliances")
        self.rank_groups = items("TribeRankGroups")
        self.member_ranks = items("MembersRankGroups")
        self.last_name_change_time = tribe_data.get_property_value("LastNameChangeTime")

        # Parse 'TribeLog' -> tribe_log
        tribe_log_prop = tribe_data.find_property("TribeLog")
        if tribe_log_prop and tribe_log_prop.type == "Array":
            self.tribe_log = tribe_log_prop.value
        else:
            self.tribe_log = []

        # Parse 'LogIndex' -> log_index
        log_index_prop = tribe_data.find_property("LogIndex")
        if not log_index_prop:
            self.log_index = 0
        else:
            if log_index_prop.type != "Int":
                raise ValueError("'LogIndex' property is not of type 'Int'.")
            self.log_index = log_index_prop.value

        # Parse 'NumTribeDinos' -> nr_of_dinos
        nr_of_dinos_prop = tribe_data.find_property("NumTribeDinos")
        if not nr_of_dinos_prop:
            # raise ValueError("Missing 'NumTribeDinos' property.")
            self.nr_of_dinos = 0
        else:
            if nr_of_dinos_prop.type != "Int":
                raise ValueError("'NumTribeDinos' property is not of type 'Int'.")
            self.nr_of_dinos = nr_of_dinos_prop.value

    def __str__(self):
        return f"Tribe: \'{self.name}\' with {len(self.members)} members (id: {self.tribe_id})"

    def to_string_all(self):
        parts = [
            "ArkTribeData:",
            f"  Tribe Name: {self.name}",
            f"  Owner Player Data ID: {self.owner_id}",
            f"  Tribe ID: {self.tribe_id}",
            f"  Members Player Names: {self.members}",
            f"  Members Player Data IDs: {self.member_ids}",
            f"  Admins Player Data IDs: {self.admin_ids}",
            f"  Tribe Log: {len(self.tribe_log)} entries",
            f"  Log Index: {self.log_index}",
            f"  Number of Tribe Dinos: {self.nr_of_dinos}"
        ]

        return "\n".join(parts)
    
    @property
    def log(self) -> List[TribeLogEntry]:
        """The tribe log as data, oldest first. `tribe_log` holds the raw lines."""
        return [TribeLogEntry.parse(line) for line in self.tribe_log]

    def search_log(self, event: Optional[TribeEvent] = None, text: Optional[str] = None,
                   since_day: Optional[int] = None) -> List[TribeLogEntry]:
        """The entries of a kind of event, with a text in them (in any case) and from a day on.
        An entry of which the day isn't known isn't found by `since_day`."""
        return [entry for entry in self.log
                if (event is None or entry.event is event)
                and (text is None or text.lower() in entry.text.lower())
                and (since_day is None or (entry.day is not None and entry.day >= since_day))]

    def print_tribe_log(self):
        print(f"Tribe Log for {self.name}:")
        for entry in self.tribe_log:
            print('    - ' + entry)

    def to_json_obj(self):
        return { "TribeName": self.name,
                 "OwnerPlayerDataId": self.owner_id,
                 "TribeID": self.tribe_id,
                 "MembersPlayerName": self.members,
                 "MembersPlayerDataID": self.member_ids,
                 "TribeAdmins": self.admin_ids,
                 "LastNameChangeTime": self.last_name_change_time,
                 "TribeAlliances": self.alliances,
                 "TribeRankGroups": self.rank_groups,
                 "MembersRankGroups": self.member_ranks,
                 "TribeLog": self.tribe_log,
                 "LogIndex": self.log_index,
                 "NumTribeDinos": self.nr_of_dinos }

    def to_json_str(self):
        return json.dumps(self.to_json_obj(), default=lambda o: o.to_json_obj() if hasattr(o, 'to_json_obj') else None, indent=4, cls=DefaultJsonEncoder)
