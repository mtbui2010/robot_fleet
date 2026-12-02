"""Architecture lint for robot_fleet (CLAUDE.md rules 1 and 2). `python tools/lint_arch.py`: prints one line per violation, exit 1 if any.

Rule 1: from robot_agent only `robot_agent.contract` may be imported; never its engine, never embodiplan (checked with ast).
Rule 2: no robot, site or object names in the code of robot_fleet/*.py: the names are data in tools/forbidden_names.txt, the
        justified exceptions in tools/forbidden_allow.txt. It can only find names it is told about; it is a net, not a proof.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ALLOWED_IMPORT = "robot_agent.contract"      # the only module of robot_agent robot_fleet may import
FORBIDDEN_ROOTS = ("robot_agent", "embodiplan")


def package_files(root: Path):
    """The python files of the package robot_fleet (tests and demos are not checked)."""
    return sorted((root / "robot_fleet").rglob("*.py"))


def _is_allowed(module: str) -> bool:
    """`robot_agent.contract` and anything below it."""
    return module == ALLOWED_IMPORT or module.startswith(ALLOWED_IMPORT + ".")


def _forbidden(module: str) -> bool:
    """True for robot_agent (except its contract) and embodiplan."""
    top = module.split(".")[0]
    return top in FORBIDDEN_ROOTS and not _is_allowed(module)


def imported_modules(tree: ast.AST):
    """Yield (line, module) for every import; `from robot_agent import contract` counts as robot_agent.contract."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            for alias in node.names:
                yield node.lineno, f"{node.module}.{alias.name}" if node.module == "robot_agent" else node.module


def check_imports(root: Path) -> list[str]:
    """Rule 1: one line per forbidden import in robot_fleet/."""
    found = []
    for path in package_files(root):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for line, module in imported_modules(tree):
            if _forbidden(module):
                found.append(f"{path.relative_to(root)}:{line}: rule 1: imports {module} (only {ALLOWED_IMPORT} is allowed)")
    return found


def read_names(path: Path) -> list[str]:
    """Names from a data file: one per line, `#` starts a comment, lower-cased."""
    names = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        word = raw.split("#", 1)[0].strip().lower()
        if word:
            names.append(word)
    return names


def read_allow(path: Path) -> set[tuple[str, str]]:
    """Exceptions: `<file> <name>  <reason>` per line (the reason is for people); returns {(file, name)}."""
    allowed = set()
    for raw in path.read_text(encoding="utf-8").splitlines():
        parts = raw.split("#", 1)[0].split()
        if len(parts) >= 2:
            allowed.add((parts[0], parts[1].lower()))
    return allowed


def check_names(root: Path, names: list[str], allow: set[tuple[str, str]]) -> list[str]:
    """Rule 2: one line per forbidden name (whole word, any case) in robot_fleet/*.py, comments and strings included."""
    found = []
    for path in package_files(root):
        rel = str(path.relative_to(root))
        for number, text in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for name in names:
                if (rel, name) not in allow and re.search(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])", text, re.IGNORECASE):
                    found.append(f"{rel}:{number}: rule 2: the name '{name}' is data, not code (tools/forbidden_names.txt)")
    return found


def main(root: Path | None = None) -> int:
    """Run both checks on `root` (default: the repo of this file); return 1 when anything is reported."""
    root = Path(root) if root else Path(__file__).resolve().parents[1]
    tools = root / "tools"
    problems = check_imports(root) + check_names(root, read_names(tools / "forbidden_names.txt"), read_allow(tools / "forbidden_allow.txt"))
    for line in problems:
        print(line)
    print(f"lint_arch: {len(problems)} problem(s)" if problems else "lint_arch: ok (rule 1: imports, rule 2: names)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
