"""tools/lint_arch.py: rule 1 (only robot_agent.contract is imported) and rule 2 (no robot or site names in code), on throwaway trees and on this repo."""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("lint_arch", ROOT / "tools" / "lint_arch.py")
lint = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lint)


def tree(tmp_path, code, name="mod.py"):
    pkg = tmp_path / "robot_fleet"
    pkg.mkdir(exist_ok=True)
    (pkg / name).write_text(code)
    return tmp_path


@pytest.mark.parametrize("code", ["from robot_agent.contract import Goal\n", "import robot_agent.contract\n",
                                  "from robot_agent import contract\n", "import os\n"])
def test_allowed_imports_pass(tmp_path, code):
    assert lint.check_imports(tree(tmp_path, code)) == []


@pytest.mark.parametrize("code", ["import robot_agent\n", "from robot_agent.core import x\n", "import robot_agent.core.pack\n",
                                  "from robot_agent import engine\n", "import embodiplan\n", "from embodiplan.plan import P\n"])
def test_forbidden_imports_are_reported_with_file_and_line(tmp_path, code):
    found = lint.check_imports(tree(tmp_path, "import os\n" + code))
    assert len(found) == 1 and "mod.py:2" in found[0]


def test_a_forbidden_name_in_code_is_reported_case_insensitively_by_word(tmp_path):
    root = tree(tmp_path, 'X = "Kcare robot"\nY = kcarefoo\n')
    found = lint.check_names(root, ["kcare"], set())
    assert len(found) == 1 and "mod.py:1" in found[0]


def test_an_allowlisted_file_and_name_is_not_reported(tmp_path):
    root = tree(tmp_path, '# example: kcare\n')
    assert lint.check_names(root, ["kcare"], {("robot_fleet/mod.py", "kcare")}) == []


def test_data_file_parsers_skip_comments_and_blank_lines(tmp_path):
    f = tmp_path / "n.txt"
    f.write_text("# why\nkcare\n\n  Kaair  # trailing\n")
    assert lint.read_names(f) == ["kcare", "kaair"]
    a = tmp_path / "a.txt"
    a.write_text("# header\nrobot_fleet/x.py kcare  the reason\n")
    assert lint.read_allow(a) == {("robot_fleet/x.py", "kcare")}


def test_the_forbidden_names_file_has_the_robot_and_site_names():
    names = lint.read_names(ROOT / "tools" / "forbidden_names.txt")
    assert {"kcare", "kaair", "mobile_pose"} <= set(names)


def test_this_repo_is_clean():
    assert lint.main(ROOT) == 0


def test_main_returns_nonzero_and_prints_on_a_violation(tmp_path, capsys):
    root = tree(tmp_path, "import embodiplan\n")
    (root / "tools").mkdir()
    (root / "tools" / "forbidden_names.txt").write_text("kcare\n")
    (root / "tools" / "forbidden_allow.txt").write_text("")
    assert lint.main(root) == 1 and "embodiplan" in capsys.readouterr().out
