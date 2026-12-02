"""Print what this python still needs, one per line: pip specs of missing packages, then `@robot_fleet` / `@robot_agent` markers.

Run by install/ensure_env.sh with the env's own python. Prints nothing when the env is ready. Imports are only tested, never kept.
"""
import importlib

# import name -> pip spec (what `make install` installs when the import fails)
PACKAGES = {
    "fastapi": "fastapi",
    "uvicorn": "uvicorn",
    "httpx": "httpx",
    "websockets": "websockets",
    "yaml": "pyyaml",
    "pydantic": "pydantic>=2",
    "pytest": "pytest",
    "anyio": "anyio",
}


def importable(name: str) -> bool:
    """True when `import name` works in this python."""
    try:
        importlib.import_module(name)
    except Exception:
        return False
    return True


def pydantic_is_v2() -> bool:
    """The code needs pydantic 2 (the spec `pydantic>=2`)."""
    import pydantic
    return int(str(pydantic.VERSION).split(".")[0]) >= 2


def main() -> None:
    for module, spec in PACKAGES.items():
        if not importable(module) or (module == "pydantic" and not pydantic_is_v2()):
            print(spec)                                   # a package to pip install
    if not importable("robot_fleet"):
        print("@robot_fleet")                             # this repo itself: pip install -e . --no-deps
    if not importable("robot_agent.contract"):
        print("@robot_agent")                             # the sibling robot_agent: pip install -e <ROBOT_AGENT_DIR> --no-deps


if __name__ == "__main__":
    main()
