"""The readme is what others go by: every public method of the client has to be named in it (AP-211)."""
import re
from pathlib import Path

import arkparse.bridge
from arkparse.bridge import BridgeClient


def test_every_public_method_is_in_the_readme():
    text = (Path(arkparse.bridge.__file__).parent / "README.md").read_text(encoding="utf8")
    named = set(re.findall(r"\w+", " ".join(re.findall(r"`[^`\n]+`|\"\].*|G\d\[.*", text))))
    methods = {name for name, what in vars(BridgeClient).items() if not name.startswith("_") and (callable(what) or isinstance(what, staticmethod))}
    assert len(methods) > 60
    assert not methods - named, "add them to src/arkparse/bridge/README.md, with the version they need"
