"""The lines of a tribe log as data.

The lines are in the language of the server. Only English ones are recognised; any other
line keeps its text, without an event.
"""
import re
from dataclasses import dataclass
from datetime import time
from enum import Enum
from typing import Optional, Tuple


class TribeEvent(Enum):
    KILLED = "killed"               # a member or a dino of the tribe
    KILL = "kill"                   # by the tribe
    STARVED = "starved"
    DIED_IN_CRYOPOD = "died in cryopod"
    GROUND_UP = "ground up"
    DESTROYED = "destroyed"         # a structure of the tribe
    DECAYED = "decayed"             # by the server's auto-decay
    DEMOLISHED = "demolished"
    TAMED = "tamed"
    CLAIMED = "claimed"
    UNCLAIMED = "unclaimed"
    FROZE = "froze"
    JOINED = "joined"
    LEFT = "left"


_LINE = re.compile(r"Day (\d+), (\d+):(\d+):(\d+): (.*)", re.DOTALL)
_COLOR = re.compile(r'<RichColor Color="([^"]*)">')
_TAG = re.compile(r'<RichColor Color="[^"]*">|</>')
_DINO = r".+ - Lvl \d+(?: \(.*\))?"
_ID = r"(?: with ID \d+)?"

# Names are free text and can hold words of another kind of line. So first the lines with a
# fixed begin and end; the others start with a name, and there the first verb counts.
_FIXED = [(event, re.compile(pattern, re.DOTALL)) for event, pattern in (
    (TribeEvent.KILLED, rf"Tribemember (?P<what>.+? - Lvl \d+) was killed(?: by (?:an? )?(?P<who>.+))?!"),
    (TribeEvent.KILL, r"Your Tribe killed (?P<what>.+)!"),
    (TribeEvent.KILLED, r"Your (?P<what>.+? - Lvl \d+(?: \(.*?\))?) was killed(?: by (?:an? )?(?P<who>.+))?!"),
    (TribeEvent.GROUND_UP, rf"Your (?P<what>{_DINO}) was ground up\."),
    (TribeEvent.DECAYED, r"Your '(?P<what>.+)' was auto-decay destroyed!"),
    (TribeEvent.DECAYED, r"(?:Your )?(?P<what>.+) at [-\d. ]+ has been auto-decay destroyed\."),
    (TribeEvent.DESTROYED, r"Your (?P<what>.+?) was destroyed(?: by (?:an? )?(?P<who>.+))?!"),
    (TribeEvent.STARVED, rf"(?P<what>{_DINO}) starved to death!"),
    (TribeEvent.DIED_IN_CRYOPOD, rf"(?P<who>.*?)'s? '(?P<what>{_DINO})' died in a .+!"),
    (TribeEvent.JOINED, rf"(?P<what>.+?){_ID} was added to the Tribe(?: by (?P<who>.+?){_ID})?!"),
    (TribeEvent.LEFT, rf"(?P<what>.+?){_ID} was removed from the Tribe(?: by (?P<who>.+?){_ID})?!"),
)]
_VERBS = {"froze ": TribeEvent.FROZE, "claimed '": TribeEvent.CLAIMED, "unclaimed '": TribeEvent.UNCLAIMED,
          "Tamed a": TribeEvent.TAMED, "demolished a": TribeEvent.DEMOLISHED, "destroyed your '": TribeEvent.DESTROYED}
_BY_NAME = re.compile(r"(?P<who>.+?) (?P<verb>froze |claimed '|unclaimed '|Tamed a(?=n? )|demolished a(?=n? ')|"
                      r"destroyed your ')(?:n? '?)?(?P<what>.+?)'?(?P<at> at [-\d. ]+)?!?", re.DOTALL)


@dataclass(frozen=True)
class TribeLogEntry:
    raw: str
    text: str                                   # without the day, the time and the color codes
    day: Optional[int] = None
    time: Optional[time] = None
    color: Optional[Tuple[float, ...]] = None   # red, green, blue, alpha; None for the default color
    event: Optional[TribeEvent] = None          # None when the line isn't recognised
    who: Optional[str] = None                   # who did it, as far as the line says
    what: Optional[str] = None                  # who or what it happened to

    @classmethod
    def parse(cls, line: str) -> "TribeLogEntry":
        """Never fails: what isn't recognised stays None."""
        match = _LINE.fullmatch(line)
        day, at, rest = None, None, line
        if match:
            hour, minute, second = (int(n) for n in match.group(2, 3, 4))
            if hour < 24 and minute < 60 and second < 60:
                day, at, rest = int(match[1]), time(hour, minute, second), match[5]
        text = _TAG.sub("", rest)
        return cls(line, text, day, at, _color(rest), *_event(text))

    def __str__(self) -> str:
        return self.text if self.day is None else f"Day {self.day}, {self.time}: {self.text}"

    def to_json_obj(self):
        return {"day": self.day, "time": str(self.time) if self.time is not None else None, "text": self.text,
                "color": self.color, "event": self.event.value if self.event is not None else None,
                "who": self.who, "what": self.what}


def _color(text: str) -> Optional[Tuple[float, ...]]:
    match = _COLOR.match(text)
    try:
        return tuple(float(part) for part in match[1].split(",")) if match else None
    except ValueError:
        return None


def _event(text: str) -> tuple:
    for event, pattern in _FIXED:
        match = pattern.fullmatch(text)
        if match:
            return event, _name(match.groupdict().get("who")), _name(match["what"])
    match = _BY_NAME.fullmatch(text)
    return (_VERBS[match["verb"]], _name(match["who"]), _name(match["what"])) if match else (None, None, None)


def _name(text: Optional[str]) -> Optional[str]:
    """Without the quotes and spaces some lines have around a name, None when nothing is left."""
    text = text.strip() if text is not None else ""
    if len(text) > 1 and text[0] == text[-1] == "'":
        text = text[1:-1].strip()
    return text or None
