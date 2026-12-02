#!/usr/bin/env bash
# install/ensure_env.sh [install|ensure|python]   make the python environment of robot_fleet ready. Safe to re-run, no sudo, no docker.
#   install  (make install)  create the env if absent, then pip install only what is missing; prints what it did.
#   ensure   (make run | test | ci | lint)  the same, but silent and fast when the env is ready.
#   python   print the python this would use (no output else, nothing is created); the Makefile reads its PY from it.
# Which env (the same words as kcare_robot and symbolic_robot):
#   default                      the shared conda env `sym` (python 3.12): reused when it exists, created when it does not
#   CONDA_ENV=<name>             another conda env      ENV_PREFIX=<path>   an env by path (created when absent, needs conda)
#   USE_CURRENT=1                the python3 that is active now        PY=<python>   that python (implies USE_CURRENT)
#   USE_EXISTING=1               never create an env: fail and list the existing ones
#   FORCE=1                      allow the conda base env or the system python (refused otherwise)
#   no conda on PATH             the old way: $VENV (default .venv) made with the system python3
# Installed: fastapi uvicorn httpx websockets pyyaml pydantic>=2 pytest anyio (only the missing ones), this repo (pip install -e . --no-deps,
# only in its own .venv or a main checkout: a git worktree runs from PYTHONPATH, so it never repoints a shared env), and robot_agent from
# ROBOT_AGENT_DIR (default ../robot_agent) with --no-deps, unless `import robot_agent.contract` already works.
set -euo pipefail

MODE=${1:-install}
case "$MODE" in install|ensure|python) ;; *) echo "usage: install/ensure_env.sh [install|ensure|python]"; exit 2 ;; esac
TAG="[robot_fleet]"
ROOT=$(cd "$(dirname "$0")/.." && pwd)
CONDA_ENV=${CONDA_ENV:-sym}                       # the shared env of the owner's repos
PYTHON_VERSION=${PYTHON_VERSION:-3.12}
ENV_PREFIX=${ENV_PREFIX:-}
USE_CURRENT=${USE_CURRENT:-0}; USE_EXISTING=${USE_EXISTING:-0}; FORCE=${FORCE:-0}
PY=${PY:-}
VENV=${VENV:-.venv}
case "$VENV" in /*) ;; *) VENV="$ROOT/$VENV" ;; esac       # a relative VENV is relative to this checkout
RA_DIR=${ROBOT_AGENT_DIR:-$ROOT/../robot_agent}
[ -z "$PY" ] || USE_CURRENT=1                     # a python the user names is used as it is
CONDA_BIN=${CONDA_EXE:-}
[ -x "$CONDA_BIN" ] || CONDA_BIN=$(command -v conda || command -v mamba || true)

# the conda base folder: CONDA_BASE when given, else ask conda (`mamba info --base` prints a report, so conda first)
conda_base() {
  if [ -n "${CONDA_BASE:-}" ]; then echo "$CONDA_BASE"; return; fi
  [ -n "$CONDA_BIN" ] || return 0
  "$CONDA_BIN" info --base 2>/dev/null | head -1
}

# ── 1. which python ──────────────────────────────────────────────────────────
OWN_VENV=0                                        # 1: the env is this checkout's own .venv (the no-conda fallback)
DERIVED=0                                         # 1: the prefix is <conda base>/envs/<name>, which can never be the base itself
if [ "$USE_CURRENT" = 1 ]; then
  ENV_PY=${PY:-$(command -v python3 || true)}
elif [ -n "$ENV_PREFIX" ]; then
  ENV_PY="$ENV_PREFIX/bin/python"
elif [ -n "$CONDA_BIN" ] || [ -n "${CONDA_BASE:-}" ]; then
  ENV_PREFIX="$(conda_base)/envs/$CONDA_ENV"
  ENV_PY="$ENV_PREFIX/bin/python"; DERIVED=1
else
  ENV_PREFIX="$VENV"; ENV_PY="$VENV/bin/python"; OWN_VENV=1
fi
if [ "$MODE" = python ]; then echo "${ENV_PY:-python3}"; exit 0; fi

# ── 2. refuse the conda base env and the system python (unless FORCE=1) ──────
risky=""
case "$ENV_PY" in /usr/bin/*|/bin/*) risky="the SYSTEM python" ;; esac
if [ -z "$risky" ] && [ "$OWN_VENV" = 0 ] && [ "$DERIVED" = 0 ]; then
  prefix=$ENV_PREFIX
  [ "$USE_CURRENT" != 1 ] || { [ ! -x "$ENV_PY" ] || prefix=$("$ENV_PY" -c 'import sys; print(sys.prefix)'); }
  base=$(conda_base || true)
  [ -z "$base" ] || [ "$prefix" != "$base" ] || risky="the conda base env"
fi
if [ -n "$risky" ] && [ "$FORCE" != 1 ]; then
  echo "$TAG $ENV_PY is $risky: refused. Use a conda env (CONDA_ENV=name) or confirm with FORCE=1."; exit 1
fi

# ── 3. create or reuse the env ───────────────────────────────────────────────
if [ "$USE_CURRENT" = 1 ]; then
  [ -x "$ENV_PY" ] || { echo "$TAG no python found ($ENV_PY)"; exit 1; }
  [ "$MODE" = ensure ] || echo "$TAG using the current python: $ENV_PY ($("$ENV_PY" -V 2>&1))"
elif [ -x "$ENV_PY" ]; then
  [ "$MODE" = ensure ] || echo "$TAG reusing the env at $ENV_PREFIX ($("$ENV_PY" -V 2>&1))"
elif [ "$USE_EXISTING" = 1 ]; then
  echo "$TAG USE_EXISTING=1 but there is no env at $ENV_PREFIX. Existing envs:"
  [ -z "$CONDA_BIN" ] || "$CONDA_BIN" env list | sed 's/^/        /'
  echo "        Pick one: make install CONDA_ENV=<name> USE_EXISTING=1   (or drop USE_EXISTING to create '$CONDA_ENV')"; exit 1
elif [ "$OWN_VENV" = 1 ]; then
  command -v python3 >/dev/null 2>&1 || { echo "$TAG python3 not found: install conda, or set PY=/path/to/python"; exit 1; }
  echo "$TAG no conda on PATH: making $VENV with the system python3"
  python3 -m venv "$ENV_PREFIX"
else
  [ -n "$CONDA_BIN" ] || { echo "$TAG conda (or mamba) not found: cannot create $ENV_PREFIX"; exit 1; }
  echo "$TAG creating the conda env at $ENV_PREFIX with python $PYTHON_VERSION ..."
  "$CONDA_BIN" create -y -p "$ENV_PREFIX" --override-channels -c conda-forge "python=$PYTHON_VERSION"
fi
[ -x "$ENV_PY" ] || { echo "$TAG no env was created at $ENV_PREFIX"; exit 1; }

# ── 4. what is missing (the check never sees PYTHONPATH: it asks what is INSTALLED) ──
todo=$(env -u PYTHONPATH "$ENV_PY" "$ROOT/install/missing_deps.py")
packages=$(printf '%s\n' "$todo" | grep -v '^@' | grep -v '^$' || true)
want_fleet=0; printf '%s\n' "$todo" | grep -qx '@robot_fleet' && want_fleet=1
want_agent=0; printf '%s\n' "$todo" | grep -qx '@robot_agent' && want_agent=1
# this repo is installed editable only into its own .venv or from a main checkout (.git is a folder); a worktree runs from PYTHONPATH
if [ "$want_fleet" = 1 ] && [ "$OWN_VENV" = 0 ] && [ ! -d "$ROOT/.git" ]; then
  [ "$MODE" = ensure ] || echo "$TAG note: this is a git worktree: robot_fleet is not installed editable (the Makefile puts it on PYTHONPATH)"
  want_fleet=0
fi
# robot_agent: only when its folder is a package; otherwise one note (the Makefile puts ROBOT_AGENT_DIR on PYTHONPATH when it is set)
if [ "$want_agent" = 1 ] && [ ! -f "$RA_DIR/pyproject.toml" ] && [ ! -f "$RA_DIR/setup.py" ]; then
  echo "$TAG note: robot_agent is not installed and $RA_DIR is no package folder (set ROBOT_AGENT_DIR=...): robot_fleet needs robot_agent.contract"
  want_agent=0
fi
if [ -z "$packages" ] && [ "$want_fleet" = 0 ] && [ "$want_agent" = 0 ]; then
  [ "$MODE" = ensure ] || echo "$TAG env ready: $ENV_PREFIX   next: make test   (or make run)"
  exit 0
fi

# ── 5. install only what is missing ──────────────────────────────────────────
pip() { "$ENV_PY" -m pip "$@"; }
if [ -n "$packages" ]; then
  # shellcheck disable=SC2086
  echo "$TAG pip install" $packages
  pip install -q --upgrade pip
  # shellcheck disable=SC2086
  pip install -q $packages
fi
if [ "$want_fleet" = 1 ]; then echo "$TAG pip install -e $ROOT --no-deps"; pip install -q -e "$ROOT" --no-deps; fi
if [ "$want_agent" = 1 ]; then echo "$TAG pip install -e $RA_DIR --no-deps"; pip install -q -e "$RA_DIR" --no-deps; fi
echo "$TAG env ready: $ENV_PREFIX   next: make test   (or make run)"
