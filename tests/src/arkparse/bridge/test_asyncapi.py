"""asyncapi.yaml is what people go by who write their own program: it has to say the same as the client and the fake mod (AP-273).
That it says the same as the mod itself is looked at in the workbench: tests/test_bridge_asyncapi.py there."""
import ast
import inspect
import json
import re
import textwrap
from pathlib import Path

import pytest

import arkparse.bridge
from arkparse.bridge import BridgeClient, DinoSpec, ItemSpec, Owner, StructureSpec, Transform, apidoc, wire
from arkparse.bridge import client as client_module
from arkparse.bridge import loot as lootlines
from arkparse.bridge import spec as spec_module
from arkparse.bridge.testing import SEC_DEFAULTS, CFG, SINCE, FakeMod

yaml = pytest.importorskip("yaml")
jsonschema = pytest.importorskip("jsonschema")

HERE = Path(arkparse.bridge.__file__).parent
FILE = HERE / "asyncapi.yaml"
SPEC = apidoc.load(FILE)
COMMANDS = apidoc.operations(SPEC, "receive")
VERSION = SPEC["info"]["version"]
RAPTOR = "/Game/PrimalEarth/Dinos/Raptor/Raptor_Character_BP.Raptor_Character_BP_C"
BOX = "/Game/PrimalEarth/Structures/StorageBox_Small.StorageBox_Small_C"
TURRET = "/Game/PrimalEarth/Structures/BuildingAdvanced/StructureTurretBaseBP.StructureTurretBaseBP_C"
INGOT = "/Game/PrimalEarth/CoreBlueprints/Resources/PrimalItemResource_MetalIngot.PrimalItemResource_MetalIngot_C"
SHIRT = "/Game/PrimalEarth/CoreBlueprints/Items/Armor/Metal/PrimalItemArmor_MetalShirt.PrimalItemArmor_MetalShirt_C"


def arguments(verb):
    return apidoc.messages(SPEC, COMMANDS[verb])[0]["payload"]


def told(verb):
    return apidoc.names(SPEC, arguments(verb))


# -- the file itself

def test_it_is_asyncapi_3():
    """Against the official schema (asyncapi/spec-json-schemas, 3.0.0)."""
    schema = json.loads((Path(__file__).parent / "data" / "asyncapi-3.0.0.json").read_text(encoding="utf-8"))
    bad = [f"{'/'.join(map(str, e.absolute_path))}: {e.message[:200]}" for e in jsonschema.Draft7Validator(schema).iter_errors(SPEC)]
    assert not bad


def test_references_and_examples_are_right():
    assert apidoc.check(SPEC) == []


def test_the_lines_are_those_of_its_examples():
    for verb in COMMANDS:
        message = apidoc.messages(SPEC, COMMANDS[verb])[0]
        for line, example in zip(message.get("x-lines", []), message.get("examples", [])):
            _, said, args = wire.parse_request(line)
            assert said == verb and args == {k: str(v) for k, v in example["payload"].items()}, line
    for key, message in SPEC["channels"]["gameLog"]["messages"].items():
        for line, example in zip(message.get("x-lines", []), message.get("examples", [])):
            got = wire.parse_line(line)
            if isinstance(got, wire.Event):
                assert (got.name, got.data) == (message["name"], example["payload"]), line
            elif got.kind == "ok":
                assert got.data == example["payload"], line


def test_every_command_has_an_example():
    assert not [verb for verb in COMMANDS if not apidoc.messages(SPEC, COMMANDS[verb])[0].get("examples")]


def test_the_page_is_made_from_the_file_as_it_is_now():
    page = (HERE / "asyncapi.html").read_text(encoding="utf-8")
    assert page == apidoc.page(SPEC), "make it again: python -m arkparse.bridge.apidoc src/arkparse/bridge/asyncapi.yaml"


def test_the_page_for_github_is_made_from_the_file_as_it_is_now():
    page = (HERE / "asyncapi.md").read_text(encoding="utf-8")
    assert page == apidoc.markdown_page(SPEC), "make it again: python -m arkparse.bridge.apidoc src/arkparse/bridge/asyncapi.yaml"


def test_every_link_of_the_page_for_github_leads_somewhere():
    page = re.sub(r"^```.*?^```", "", apidoc.markdown_page(SPEC), flags=re.M | re.S)
    there = set(re.findall(r'<a id="([^"]+)"', page))
    for title in re.findall(r"^#+ (.+)$", page, re.M):                  # GitHub's own anchors
        there.add(re.sub(r"[^\w\- ]", "", title.strip().lower()).replace(" ", "-"))
    links = set(re.findall(r"\]\(#([^)]+)\)", page))
    assert len(links) > 40 and not links - there


def test_a_cell_of_the_page_for_github_holds_no_table():
    """Rows packed into one text have a table of their own: it stands below. A ``|`` doesn't end the cell."""
    row = {"kind": "Item #", "means": "One thing", "cells": [{"name": "id", "means": "a | b", "pattern": "a|b"}], "example": "x~y"}
    spec = {"info": {"title": "T", "version": "1"}, "channels": {"c": {"messages": {"m": {"payload": {"properties": {"rows": {
        "type": "string", "description": "Packed", "x-rows": [row]}}}}}}}, "operations": {"go": {"action": "receive", "channel": {"$ref": "#/channels/c"}}}}
    page = apidoc.markdown_page(spec)
    assert "| `rows` | text | Packed<br>*(see below the table)* |\n\n**`rows`:**\n\n##### Item \\#\n\nOne thing" in page
    assert r"| `id` | a \| b | `a\|b` |" in page and "```\nx~y\n```" in page


def test_the_page_needs_nothing_from_elsewhere():
    page = apidoc.page(SPEC)
    for word in ("<script src", "<link", "<img", "@import", "url("):
        assert word not in page
    ids = set(re.findall(r'id="([^"]+)"', page))
    assert not set(re.findall(r'href="#([^"]+)"', page)) - ids


# -- the client

def test_the_error_codes_are_those_of_the_wire():
    assert list(SPEC["x-error-codes"]) == list(wire.ERROR_CODES)


def test_the_readme_is_of_this_version_and_explains_every_error():
    readme = (HERE / "README.md").read_text(encoding="utf-8")
    assert f"mod version **{SPEC['info']['version']}**" in readme
    table = readme.partition("\n## Errors\n")[2].partition("\n## ")[0]
    first = "".join(row.split("|")[1] for row in table.splitlines() if row.startswith("| "))
    assert not set(wire.ERROR_CODES) - set(re.findall(r"`(\w+)`", first))


def test_the_commands_are_those_of_the_fake_mod_and_the_client():
    fake = FakeMod(version=VERSION)
    assert set(COMMANDS) == set(fake.verbs)
    assert set(COMMANDS) == {name[3:] for name in vars(FakeMod) if name.startswith("_v_")}
    source = inspect.getsource(client_module)
    called = {node.args[0].value for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
              and node.func.attr in ("call", "_filled") and node.args and isinstance(node.args[0], ast.Constant)}
    assert called <= set(COMMANDS)
    assert set(COMMANDS) - called <= {"batch"}                      # sent without `call`


@pytest.mark.parametrize("verb, version", sorted(SINCE.items()))
def test_commands_came_with_the_version_the_fake_mod_says(verb, version):
    message = apidoc.messages(SPEC, COMMANDS[verb])[0]
    assert tuple(int(n) for n in message["x-since"].split(".")) == version


def literal_names(function):
    """Names the code of a function can put into a command: keys of its dicts, `x["name"] = ..`, dict(name=..) and update(name=..)."""
    out = set()
    for node in ast.walk(ast.parse(textwrap.dedent(inspect.getsource(function)))):
        if isinstance(node, ast.Dict):
            out |= {k.value for k in node.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)}
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store) and isinstance(node.slice, ast.Constant):
            out.add(node.slice.value)
        elif isinstance(node, ast.Call) and (getattr(node.func, "id", "") == "dict" or getattr(node.func, "attr", "") == "update"):
            out |= {k.arg for k in node.keywords if k.arg}
    return {n for n in out if isinstance(n, str)}


#: What each method of the client sends: its command, and names in its code that are something else than an argument.
METHODS = {
    "config": ("config", ()), "perf": ("perf", ("since", "rows")), "structure": ("structure", ()), "state": ("state", ()), "take": ("take", ()), "cryo": ("cryo", ()),
    "gene_scanner": ("scanner", ()), "inventory": ("inv", ()), "track_config": ("track", ()), "history": ("history", ("rows",)), "deathcaches": ("deathcache", ()),
    "gear": ("gear", ()), "repair": ("gear", ("repaired",)), "stat_points": ("statpoints", ()), "character": ("char", ()), "set_character": ("char", ()), "craft_points": ("statpoints", ()), "engrams": ("engram", ()), "drop_engrams": ("engram", ("taken", "without", "refused", "left")), "unlock_engrams": ("engram", ("done", "had", "refused")), "hide_engrams": ("engram", ("unknown",)), "hidden_engrams": ("engram", ()), "engrams_now": ("engram", ("hidden", "used")), "eggs": ("query", ("level",)), "move_chibi_xp": ("chibi", ()), "set_chibi_xp": ("chibi", ()),
    "mark_chibi": ("chibi", ()), "bring_chibi": ("chibi", ()), "bags": ("bag", ()), "bring_bag": ("bag", ()), "safe_put": ("safe", ()), "safe_give": ("safe", ()), "safe_list": ("safe", ("rows",)),
    "get": ("get", ()), "set_bag_chance": ("loot", ()), "reset_loot": ("loot", ()), "pod": ("get", ("class", "owner", "dino", "saddle")), "reset_stats": ("stats", ()), "tp": ("tp", ()), "notify": ("notify", ()),
    "hurt": ("hurt", ()), "buff": ("buff", ()), "cheat": ("cheat", ()), "clear": ("clear", ()), "find": ("query", ()), "query": ("query", ()), "destroy": ("destroy", ()), "destroy_count": ("destroy", ("cls",)),
    "wall": ("wall", ()), "near": ("near", ("id",)), "watch": ("watch", ()), "unwatch": ("unwatch", ()), "zone": ("zone", ()), "zones": ("zone", ()), "zone_off": ("zone", ()), "order": ("order", ()), "made": ("made", ()),
    "keep_dino": ("dino", ()), "dino": ("dino", ()), "link": ("link", ()), "track": ("track", ()), "untrack": ("track", ()), "hello": ("hello", ()), "chibis": ("chibi", ()), "chibi_state": ("chibi", ()), "my_chibi": ("chibi", ()),
    "spawn_dino": ("spawn", ()), "_filled": ("fill", ("id", "added", "failed", "unequipped", "held")), "loot": ("loot", ()), "players": ("players", ("day", "time", "boot")),
}


@pytest.mark.parametrize("method", sorted(METHODS))
def test_an_argument_the_client_sends_is_in_the_file(method):
    verb, other = METHODS[method]
    missing = literal_names(getattr(BridgeClient, method)) - told(verb) - set(other)
    assert not missing, f"BridgeClient.{method} sends {sorted(missing)} with {verb}: add them to asyncapi.yaml"


def test_no_method_of_the_client_is_left_out_above():
    """A new method has to be put into METHODS, else nobody looks at its arguments."""
    calls = {name for name, what in vars(BridgeClient).items() if inspect.isfunction(what) and "self.call(" in inspect.getsource(what)}
    elsewhere = {"call", "batch", "stored_events", "spawn_structure", "stats", "breeding", "set_loot"}        # looked at below, or by the watching client
    assert calls - set(METHODS) - elsewhere == set()


def test_arguments_made_in_other_places():
    changes = literal_names(spec_module.dino_change_args)
    assert changes and not changes - told("dino") and not changes - told("spawn")
    assert not literal_names(DinoSpec.to_args) - told("spawn")
    assert not literal_names(StructureSpec.to_args) - told("spawn")
    assert not literal_names(StructureSpec.edit_args) - told("structure")
    assert not literal_names(lootlines.lines) - told("loot")
    assert client_module.TRACK_CFG <= told("track")
    assert client_module.TRACK_CFG == set(CFG)
    assert set(SEC_DEFAULTS) <= told("config")


def test_defaults_are_those_of_the_fake_mod():
    for verb, defaults in (("track", CFG), ("config", {k: v for k, v in SEC_DEFAULTS.items() if k != "enabled"})):
        fields = apidoc.whole(SPEC, arguments(verb))["properties"]
        assert {k: fields[k]["default"] for k in defaults} == defaults


def test_events_are_those_of_the_client():
    events = {apidoc.messages(SPEC, op)[0]["name"] for op in apidoc.operations(SPEC, "send").values()}
    assert client_module.TRACK_EVENTS - {"all"} <= events
    assert {"death", "damage", "destroyed", "broken", "damaged", "watching", "enter", "leave", "built"} <= events


# -- the client at work: what goes over the line fits the file, and so does what comes back

def as_typed(value, schema):
    """A value as it stood in the line, as the type the file says."""
    kinds = schema.get("type", [])
    if {"integer", "number"} & set([kinds] if isinstance(kinds, str) else kinds):
        try:
            number = float(value)
            return int(number) if number.is_integer() else number
        except ValueError:
            pass
    return value


def fits(verb, args):
    whole = apidoc.whole(SPEC, arguments(verb), strict=True)
    forms = whole.get("oneOf", [whole])
    if verb == "spawn":
        forms = [f for f in forms if f["properties"]["kind"]["const"] == args.get("kind")]
    typed = {k: as_typed(v, forms[0]["properties"].get(k, {})) for k, v in args.items()}
    return [e.message for e in jsonschema.Draft7Validator(forms[0]).iter_errors(typed)]


def answer_fits(verb, data):
    """What is wrong with an answer, by the form of it that fits best."""
    problems = []
    for message in apidoc.messages(SPEC, COMMANDS[verb], reply=True):
        if not message.get("x-common"):
            judge = jsonschema.Draft7Validator(apidoc.whole(SPEC, message["payload"], strict=True))
            problems.append([f"{'/'.join(map(str, e.absolute_path))}: {e.message[:300]}" for e in judge.iter_errors(data)])
    return min(problems, key=len)


class Watching(FakeMod):
    """A fake mod that holds every line in and out against the file."""

    def __init__(self, **more):
        super().__init__(**more)
        self.wrong, self.seen = [], set()

    def _handle(self, req_id, verb, args):
        out = super()._handle(req_id, verb, args)
        self.seen.add(verb)
        self.wrong += [f"{verb} {args}: {m}" for m in fits(verb, args)]
        for line in out:
            got = wire.parse_line(line)
            if isinstance(got, wire.Reply) and got.req_id == req_id and got.kind == "ok":
                self.wrong += [f"answer of {verb} {args}: {m}" for m in answer_fits(verb, got.data)]
            elif isinstance(got, wire.Reply) and got.kind == "err" and got.code not in SPEC["x-error-codes"]:
                self.wrong.append(f"{verb}: error code {got.code}")
        return out


def test_what_the_client_sends_and_gets_fits_the_file():
    mod = Watching(players=[1, 2], version=VERSION)
    c = BridgeClient(mod)
    c.hello()
    c.config(deny=[], queue_ms=5, one_log=False, zone_rules_s=2)
    ours = Owner(team=60001, player_id=1, player_name="Ann", tribe_name="Pack")
    rex = c.spawn_dino(DinoSpec(RAPTOR, Transform.at(0, 0, 0), base_points={"HEALTH": 10}, owner=ours, name="Rusty", tag="a", colors=[1, 2, 3, 4, 5, 6], gene_traits=["Fast[1]"], exact_traits=True), keep=True)
    c.made("a")
    c.dino(rex.id, heal=True, tamed_points={"HEALTH": 3}, imprint_pct=50, baby_age=0.5, neutered=False, mutations_male=1, to=Transform.at(1, 2, 3))
    c.dino(area=(0, 0, 500, 0), of_team=60001, damage=5, by_player=1)
    box = c.spawn_structure(StructureSpec(BOX, Transform.at(0, 0, 0), owner=ours, health_pct=50, locked=True, items=[ItemSpec(INGOT, 5)]))
    turret = c.spawn_structure(StructureSpec(TURRET, Transform.at(100, 0, 0), owner=ours), parent=box.id)
    c.structure(turret.id, range_=1, targets=2, on=True, add_tag="t")
    c.structure(area=(0, 0, 500), of_team=60001, heal=True)
    c.link(box.id, turret.id)
    c.state(area=(0, 0, 500), team=60001)
    c.query(0, 0, 500, z=0, kind="structure", team=60001, limit=5)
    list(c.find("dino", team=60001, page=1))
    c.near(0, 0, 0, 500, kill=None, bodies=100)
    c.order(rex.id, follow=1, stance="passive")
    for kind, what in (("dino", rex.id), ("structure", box.id), ("player", 1), ("tribe", 60001)):
        c.get(what, kind)
    c.breeding(rex.id)
    c.give(1, [ItemSpec(INGOT, 100), ItemSpec(SHIRT, 1)])
    c.fill(box.id, [ItemSpec(INGOT, 10)], kind="structure", clear=True, listing=True)
    items = c.inventory(player=1, goods=True)
    c.get(items[0]["id"], "item", where="player")
    c.take(INGOT, 5, player=1)
    c.gear(1), c.repair(1), c.repair(1, everything=True)
    c.stat_points(1), c.craft_points(1, True), c.craft_points(1, False)
    c.character(1), c.set_character(1, extra=20, points=[5] + [0] * 11, xp=100, engram_points=8, hexagons=5, now={"HEALTH": 40})
    c.engrams(1), c.unlock_engrams(1, ["/Game/x/PrimalItemStructure_Campfire.PrimalItemStructure_Campfire_C"], force=True, quiet=True)
    c.hide_engrams(["Campfire"]), c.hidden_engrams(), c.engrams_now(), c.engrams_now("/Game/x/PrimalItemStructure_Campfire.PrimalItemStructure_Campfire_C"), c.hide_engrams([f"An_Engram_With_A_Long_Name_{k}" for k in range(40)])
    mod.eggs_laid = [{}]
    c.eggs(wild=True)
    c.chibi_state(1), c.bags(1), c.deathcaches(1), c.safe_list()
    kept = c.safe_put(1, next(i["id"] for i in c.inventory(player=1) if "Ingot" in i["class"]), 2)
    c.safe_give(1, kept["key"])
    c.gene_scanner(1, RAPTOR, ["Fast[1]"])
    c.players(), c.players(["live"]), c.players(())
    c.notify("Hello", secs=5, color=(1, 0, 0)), c.notify("Hello", area=(0, 0, 500, 0), h=100)
    c.tp(1, (1, 2, 3)), c.hurt(1, 5)
    c.buff(1, add=RAPTOR), c.buff(1, remove=RAPTOR)
    c.cheat(1, "cheat god") if mod.players[1].get("admin") else None
    c.track(["death", "tame_death", "tame_owner"]), c.track_config(log=["death"], save=True, afk=100, records=1, forget=True), c.untrack()
    sub = c.watch(rex.id, on=("death", "damage"))["sub"]
    c.unwatch(sub)
    c.watch(kind="structure", everywhere=True, on=("damaged", "broken"), team=60001, every=5, renew=60)
    c.zone("a", (0, 0, 500), height=(0, 100), every=1, no_building=True, no_wild=True, free=[60001])
    c.zone("b", corners=[(0, 0), (0, 10), (10, 0)])
    c.zones(), c.zone_off("a"), c.zone_off()
    c.stored_events(), c.history(1), c.stats("p1"), c.reset_stats("p1"), c.perf(reset=True)
    c.wall(BOX, [(0, 0, 0, 0), (300, 0, 0, 90)], rows=2, step=300, owner=ours, health=10, tag="w")
    c.clear(0, 0, 0, 100), c.clear(0, 0, 0, 100, dryrun=True), c.clear(0, 0, 0, 100, regrow=True)
    c.loot(), c.set_bag_chance(RAPTOR, 0.5), c.reset_loot()
    c.batch([("tp", {"player": 1, "to": "0:0:0"}), ("notify", {"player": 1, "text": "Hi there"})])
    c.cryo(rex.id, player=1)
    c.pod(next(i["id"] for i in c.inventory(player=1) if "Cryopod" in i["class"]))
    c.destroy(tag="w", kind="structure", dryrun=True), c.destroy_count(tag="w", kind="structure")
    assert not mod.wrong, "\n".join(mod.wrong)
    assert set(COMMANDS) - mod.seen <= {"cheat", "batch"}


def test_events_of_the_fake_mod_fit_the_file():
    mod = FakeMod(players=[1, 2], version=VERSION)
    c = BridgeClient(mod)
    c.hello()
    c.track(["all"])
    ours = Owner(team=60001)
    rex = c.spawn_dino(DinoSpec(RAPTOR, Transform.at(0, 0, 0), owner=ours))
    c.watch(rex.id, on=("death", "damage", "destroyed"))
    c.dino(rex.id, damage=5)
    mod.kill_dino(rex.id, by=2)
    mod.hit_player(1, 5, by=2)
    mod.tick(100)
    mod.kill_player(1, by=2)
    mod.respawn(1)
    mod.logout(2)
    messages = {}
    for op in apidoc.operations(SPEC, "send").values():
        message = apidoc.messages(SPEC, op)[0]
        messages.setdefault(message["name"], []).append(jsonschema.Draft7Validator(apidoc.whole(SPEC, message["payload"], strict=True)))
    seen = set()
    for event in c.events():
        seen.add(event.name)
        assert event.name in messages
        wrong = [[e.message[:200] for e in judge.iter_errors(event.data)] for judge in messages[event.name]]
        assert not min(wrong, key=len), (event.name, event.data)
    assert {"death", "kill", "pvp_hit", "session", "respawn"} <= seen


# -- the checks do catch what they are for

def test_a_forgotten_argument_is_noticed():
    assert fits("tp", {"player": "1", "to": "0:0:0", "gently": "1"})
    assert fits("tp", {"player": "1"})
    assert fits("state", {"id": "s1", "limit": "500"})
    assert not fits("tp", {"player": "1", "to": "0:0:0"})


def test_check_finds_what_is_wrong():
    payload = {"type": "object", "properties": {"ts": {"type": "integer"}}, "oneOf": [{"properties": {"a": {"type": "integer"}}, "required": ["a"]}, {"properties": {"b": {"type": "string"}}, "required": ["b"]}]}
    def problems(example, **more):
        return apidoc.check({"channels": {"c": {"messages": {"m": {"payload": payload, "examples": [{"payload": example}], **more}}}}})
    assert problems({"ts": 1, "a": 2}) == [] == problems({"ts": 1, "b": "x"})
    assert problems({"ts": 1, "a": 2, "c": 3}) and problems({"ts": 1, "a": "x"})
    assert problems({"ts": 1, "a": 2}, **{"x-lines": []})
    assert apidoc.check({"channels": {"c": {"$ref": "#/nowhere"}}})
    assert apidoc.check({"operations": {"o": {"x-errors": ["odd"]}}, "x-error-codes": {}})


def test_text_from_the_file_is_never_markup():
    assert apidoc.markdown("<b> `<i>` **a `b` c** [x](javascript:1)") == "<p>&lt;b&gt; <code>&lt;i&gt;</code> <strong>a <code>b</code> c</strong> [x](javascript:1)</p>"
    assert "<table" in apidoc.markdown("| a | b |\n|---|---|\n| 1 | 2 |")


def test_several_messages_of_a_command_are_told_apart():
    ask = lambda n: {"title": f"Way {n}", "summary": f"Says {n}", "x-since": f"0.{n}", "payload": {"type": "object", "properties": {f"a{n}": {"type": "string"}}}}
    spec = {"info": {"title": "T", "version": "1"}, "channels": {"c": {"messages": {"one": ask(1), "two": ask(2)}}},
            "operations": {"do": {"action": "receive", "channel": {"$ref": "#/channels/c"}, "messages": [{"$ref": "#/channels/c/messages/one"}, {"$ref": "#/channels/c/messages/two"}]}}}
    page = apidoc.page(spec)
    assert "Way 1" in page and "Says 2" in page and "since 0.2" in page
    spec["operations"]["do"]["messages"].pop()
    assert "Way 1" not in apidoc.page(spec)
