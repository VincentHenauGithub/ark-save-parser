"""The shop's readme and its examples: they run against FakeShop, and say what the client can do (AP-287)."""
import re
import subprocess
import sys
from pathlib import Path

import pytest

import arkparse.shop
from arkparse.shop import ShopClient
from arkparse.shop.testing import FakeShop

EXAMPLES = Path(__file__).parents[4] / "examples" / "shop"
README = (Path(arkparse.shop.__file__).parent / "README.md").read_text(encoding="utf8")
SAYS = {"ex_01_smallest_shop": ["Received 200 x Metal Ingot - points left: 480", "That costs 780, you have 480"],
        "ex_02_catalogue_and_points": ["cat_resource_1 {'rows': '0~Metal Ingot~260~100~medium;1~Polymer", ";p0~@P/Resources/"],
        "ex_03_open_and_follow_orders": ["Looks at the window deaths", "'done': True"]}


@pytest.mark.parametrize("name", sorted(p.stem for p in EXAMPLES.glob("*.py")))
def test_the_example_runs(name):
    run = subprocess.run([sys.executable, str(EXAMPLES / f"{name}.py")], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    assert not [text for text in SAYS[name] if text not in run.stdout], run.stdout


def test_the_smallest_shop_in_the_readme_is_the_example():
    assert (EXAMPLES / "ex_01_smallest_shop.py").read_text(encoding="utf8") in README


def test_the_list_of_tabs_is_the_same_everywhere():
    api = (Path(arkparse.shop.__file__).parent / "asyncapi.md").read_text(encoding="utf8")
    tabs = re.findall(r"`(\w+)`", re.search(r"with its own name\.<br>(.*?)<br>", api)[1])
    assert len(tabs) == 19 and re.findall(r"`(\w+)`", re.search(r"The order of the tabs: (.*?)\. A mod", README)[1]) == tabs
    example = (EXAMPLES / "ex_02_catalogue_and_points.py").read_text(encoding="utf8")
    assert "".join(re.findall(r'"([^"]*)"', re.search(r"TABS = \((.*?)\)\.split", example, re.S)[1])).split() == tabs


def test_every_method_of_the_shop_is_in_the_readme():
    named = set(re.findall(r"\| `(\w+)\(", README))
    assert not {n for n, what in vars(ShopClient).items() if not n.startswith("_") and callable(what)} - named


def test_the_other_code_in_the_readme_works():
    blocks = [b for b in re.findall(r"```python\n(.*?)```", README, re.S) if "RconApi(" not in b]
    assert len(blocks) == 3                              # without the smallest shop and the connection, which name RconApi
    for block in blocks:
        shop = ShopClient(FakeShop(players=[7]), timeout=1, poll=0, sleep=lambda s: None)
        exec(block, {"shop": shop, "player": 7})
