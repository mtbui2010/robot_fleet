"""Test helper: a fake conda and a fake python in a temp dir, so install/ensure_env.sh and `make -n` are tested without installing anything."""

import shutil
import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# the fake python: logs every call, answers the few things ensure_env.sh asks, creates a fake venv on `-m venv DIR`
FAKE_PYTHON = """#!/bin/bash
echo "python $*" >> "$FAKE_LOG"
case "$1" in
  -V) echo "Python 3.12.1" ;;
  -m) if [ "$2" = venv ]; then mkdir -p "$3/bin"; cp "$0" "$3/bin/python"; fi ;;
  -c) case "$2" in *sys.prefix*) dirname "$(dirname "$0")" ;; esac ;;
  *missing_deps.py) printf '%s' "${FAKE_MISSING:-}" | tr ',' '\\n' ;;
esac
exit 0
"""

# the fake conda: `info --base` prints $FAKE_BASE, `create -p X` makes X/bin/python, `env list` prints two lines
FAKE_CONDA = """#!/bin/bash
echo "conda $*" >> "$FAKE_LOG"
case "$1" in
  info) [ "$2" = "--base" ] && echo "$FAKE_BASE" ;;
  create) while [ $# -gt 0 ]; do [ "$1" = "-p" ] && prefix=$2; shift; done
          mkdir -p "$prefix/bin"; cp "$FAKE_TEMPLATE" "$prefix/bin/python"; chmod +x "$prefix/bin/python" ;;
  env) echo "# conda environments:"; echo "sym   /fake/envs/sym" ;;
esac
exit 0
"""

# the only real tools the script and make need: the fake PATH holds links to these (so no real conda or python3 leaks in)
TOOLS = "bash env dirname sed grep cat mkdir cp chmod awk head tr sort hostname uname make cut printf ls true false sh seq date rm"


def _write(path: Path, text: str) -> Path:
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


class FakeWorld:
    """tmp/bin has a fake conda (optional) and python3; tmp/base is the fake conda base; the log records every call."""

    def __init__(self, tmp: Path, conda: bool = True):
        self.tmp = tmp
        self.bin = tmp / "bin"
        self.bin.mkdir()
        self.base = tmp / "base"
        self.log = tmp / "calls.log"
        self.log.write_text("")
        self.template = _write(tmp / "python_template", FAKE_PYTHON)
        _write(self.bin / "python3", FAKE_PYTHON)
        if conda:
            _write(self.bin / "conda", FAKE_CONDA)
        for tool in TOOLS.split():
            found = shutil.which(tool)
            if found and not (self.bin / tool).exists():
                (self.bin / tool).symlink_to(found)

    def make_env(self, prefix: Path) -> Path:
        """An existing fake env: prefix/bin/python."""
        (prefix / "bin").mkdir(parents=True, exist_ok=True)
        return _write(prefix / "bin" / "python", FAKE_PYTHON)

    def env(self, **extra) -> dict:
        env = {"PATH": str(self.bin), "FAKE_LOG": str(self.log), "FAKE_BASE": str(self.base),
               "FAKE_TEMPLATE": str(self.template), "HOME": str(self.tmp), "LANG": "C"}
        env.update({k: str(v) for k, v in extra.items()})
        return env

    def calls(self) -> str:
        return self.log.read_text()

    def run(self, args, cwd=ROOT, **extra) -> subprocess.CompletedProcess:
        return subprocess.run(args, cwd=cwd, env=self.env(**extra), capture_output=True, text=True)

    def script(self, mode, **extra) -> subprocess.CompletedProcess:
        return self.run(["bash", str(ROOT / "install" / "ensure_env.sh"), mode], **extra)


def copy_project(dst: Path) -> Path:
    """A small copy of the repo (Makefile, install, tools, demos yaml) so a test can add or remove fleet.yaml."""
    dst.mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "Makefile", dst / "Makefile")
    for folder in ("install", "tools"):
        if (ROOT / folder).is_dir():
            shutil.copytree(ROOT / folder, dst / folder)
    (dst / "demos").mkdir()
    for f in (ROOT / "demos").glob("fleet.*.yaml"):
        shutil.copy(f, dst / "demos" / f.name)
    return dst
