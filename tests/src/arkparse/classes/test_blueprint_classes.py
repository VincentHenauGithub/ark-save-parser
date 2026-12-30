"""arkparse.classes: the blueprint lists are well formed, reachable, and know every
vanilla (/Game/) class of the Dragontopia test saves; the generator that maintains
them adds nothing on a second run."""
import ast
import re
import shutil
import sys
from pathlib import Path

import pytest

from arkparse import AsaSave
from arkparse.api.dino_api import DinoApi
from arkparse.api.equipment_api import EquipmentApi
from arkparse.classes import Classes
from arkparse.classes.dinos import Alphas
from arkparse.classes.egg_species import EGG_SPECIES

ROOT = Path(__file__).resolve().parents[4]
CLASSES_DIR = ROOT / "src" / "arkparse" / "classes"
GENERATOR = ROOT / "wip" / "classes" / "generator"
TEST_DATA = ROOT / "tests" / "test_data"
MODULES = sorted(p for p in CLASSES_DIR.glob("*.py") if p.name != "__init__.py")

BLUEPRINT = re.compile(r'"(/[^"]*_C)"')


def _blueprints(text: str) -> set:
    return set(BLUEPRINT.findall(text))


@pytest.mark.parametrize("module", MODULES, ids=lambda p: p.name)
def test_no_class_or_attribute_is_declared_twice(module: Path):
    """A second `class Misc` (or a second `rex = ...` in one class) silently shadows
    the first, and its blueprints drop out of every list."""
    tree = ast.parse(module.read_text(encoding="utf-8"))

    def check(body, where):
        classes, attrs = [], []
        for node in body:
            if isinstance(node, ast.ClassDef):
                classes.append(node.name)
                check(node.body, f"{where}.{node.name}")
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                attrs.append(node.target.id)
            elif isinstance(node, ast.Assign):
                attrs += [t.id for t in node.targets if isinstance(t, ast.Name)]
        twice = sorted({n for n in classes if classes.count(n) > 1} |
                       {n for n in attrs if attrs.count(n) > 1 and n != "all_bps"})
        assert not twice, f"{where}: declared more than once: {twice}"

    check(tree.body, module.stem)


def test_every_blueprint_is_in_classes_all_bps():
    """Whatever a module writes down is reachable from Classes.all_bps, which the
    class dumps and the APIs' filters go by. egg_species.py isn't a list of classes but
    tells which dino an egg holds: those of mods are in it, and stay out of the lists."""
    written = set().union(*(_blueprints(p.read_text(encoding="utf-8")) for p in MODULES))
    written -= {bp for bp in EGG_SPECIES.values() if not bp.startswith("/Game/")}
    missing = sorted(written - set(Classes.all_bps))
    assert not missing, f"{len(missing)} blueprint(s) not in Classes.all_bps, e.g. {missing[:5]}"


DRAGONTOPIA_SAVES = [TEST_DATA / "set_1" / "Dragontopia_WP" / "Dragontopia_WP.ark",
                     TEST_DATA / "set_6" / "Dragontopia_WP" / "Dragontopia_WP.ark"]


@pytest.mark.parametrize("path", DRAGONTOPIA_SAVES, ids=["set_1", "set_6"])
def test_dragontopia_save_classes_are_all_known(path: Path):
    """Every /Game/ class in a Dragontopia save (the map, its dragons, structures and
    items, and the vanilla content it carries) is in arkparse.classes. Classes of
    separately installed mods stay out of the core library."""
    if not path.exists():
        pytest.skip(f"{path} is not in test_data")
    present = AsaSave(path).get_all_present_classes()
    unknown = sorted(c for c in present if c.startswith("/Game/") and c not in set(Classes.all_bps))
    assert not unknown, f"{len(unknown)} unknown /Game/ class(es), e.g. {unknown[:5]}"


def test_dragontopia_equipment_is_classified():
    eq = Classes.equipment
    assert set(eq.armor.draconic.all_bps) <= set(eq.armor.all_bps)
    for bp in eq.armor.draconic.all_bps:
        assert EquipmentApi.bp_to_class(bp) is EquipmentApi.Classes.ARMOR
    assert EquipmentApi.bp_to_class(eq.shield.alchemy) is EquipmentApi.Classes.SHIELD
    assert eq.weapons.advanced.weapon_dragonfire_launcher in eq.weapons.all_bps
    assert EquipmentApi.bp_to_class(eq.weapons.advanced.weapon_dragonfire_launcher) is EquipmentApi.Classes.WEAPON
    for saddle in (eq.saddles.qilin, eq.saddles.x_wing, eq.saddles.classic_dragon_fire):
        assert EquipmentApi.bp_to_class(saddle) is EquipmentApi.Classes.SADDLE
    # A wearable backpack, not armour: it stays out of the armour-rating lookup.
    assert eq.utilities.incubator_backpack not in eq.armor.all_bps


def test_tools_that_are_weapons_and_gear_that_is_a_saddle_are_classified():
    eq = Classes.equipment
    for bp in [eq.weapons.advanced.tek_sniper, *eq.misc.weapons]:
        assert bp in eq.weapons.all_bps
        assert EquipmentApi.bp_to_class(bp) is EquipmentApi.Classes.WEAPON
    for bp in [*eq.mek.all_bps, *eq.mek.extras, *eq.arma_doggo_gear.all_bps]:
        assert bp in eq.saddles.all_bps
        assert EquipmentApi.bp_to_class(bp) is EquipmentApi.Classes.SADDLE
    # Tools without a damage of their own stay tools, and an Armadoggo's gear is no saddle.
    assert eq.misc.empty_cryopod not in eq.weapons.all_bps
    assert not set(eq.arma_doggo_gear.gear) & set(eq.saddles.all_bps)


def test_dragontopia_creatures_are_classified():
    dinos = Classes.dinos
    for bp in dinos.dragons.all_bps + [Alphas.alpha_qilin, Alphas.classic_dragon_fire_alpha]:
        assert DinoApi.is_applicable_bp(bp), bp
    assert Alphas.alpha_qilin in dinos.all_bps
    # The vessels Dragontopia and Galaxy Wars add are creatures too.
    for bp in (Classes.world.vehicles.drop_ship_bp, Classes.world.vehicles.brig_air_ship_bp,
               Classes.world.vehicles.sloop_air_ship_bp):
        assert DinoApi.is_applicable_bp(bp), bp


def test_dragontopia_structures_are_classified():
    placed = Classes.structures.placed
    for bp in (placed.misc.potion_station, placed.misc.watchtower_volcano, placed.lights.dt_wall,
               placed.ships.shipyard_air_large, placed.stone.sky_platfom):
        assert bp in Classes.all_bps, bp


def test_generator_adds_nothing_on_a_second_run(tmp_path: Path, monkeypatch):
    """The generator folds the class dumps into the modules in place; with every
    dumped class already written down it must leave the modules as they are."""
    copy = tmp_path / "classes"
    shutil.copytree(CLASSES_DIR, copy, ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.syspath_prepend(str(GENERATOR))
    for name in ("build", "fixups", "patch", "categorize", "emit", "grouping", "naming", "sources", "spec"):
        sys.modules.pop(name, None)
    import build
    import fixups
    monkeypatch.setattr(build, "CLASSES_DIR", copy)
    monkeypatch.setattr(fixups, "CLASSES_DIR", copy)

    build.build()

    changed = [p.name for p in sorted(copy.glob("*.py"))
               if p.read_text(encoding="utf-8") != (CLASSES_DIR / p.name).read_text(encoding="utf-8")]
    assert not changed, f"a second generator run changed {changed}"


def test_vehicle_parts_and_companion_gear_are_kinds_of_their_own():
    for bp in Classes.equipment.arma_doggo_gear.gear:
        assert EquipmentApi.is_applicable_bp(bp)
        assert EquipmentApi.bp_to_class(bp) is EquipmentApi.Classes.COMPANION_GEAR
    for bp in Classes.items.vehicle_parts.battle_rig:
        assert EquipmentApi.is_applicable_bp(bp)
        assert EquipmentApi.bp_to_class(bp) is EquipmentApi.Classes.VEHICLE_PART
    for tool in (Classes.equipment.misc.shovel, Classes.equipment.misc.gene_scanner):
        assert tool not in Classes.equipment.weapons.all_bps
