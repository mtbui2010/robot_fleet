# robot_fleet: the fleet manager above several robot_agent robots.
#
#   make run [FLEET=symbolic] [CONFIG=fleet.yaml] [PORT=8100] [HOST=127.0.0.1] [RESTART=1]
#                                 first ensure-env (below), then stop the instance this Makefile started on $(PORT) (as `make terminate`; RESTART=0
#                                 leaves a running one alone), warn about robots that do not answer (preflight, never blocks), start the manager in the
#                                 background and wait until it answers. CONFIG defaults to fleet.yaml when that file exists, else demos/fleet.$(FLEET).yaml
#                                 (one line says which); an explicit CONFIG= that does not exist is an error. `make fleets` lists the presets and what each needs.
#   make terminate [PORT=8100]    stop the instance `make run` started on $(PORT) (by its pid file only: never by name)
#   make install                  make the python env ready (ensure-env): create it when absent, pip install only what is missing
#   make test | lint | ci         tests / architecture lint (CLAUDE.md rules 1 and 2: tools/lint_arch.py) / lint then tests; each first runs ensure-env
#   make fleets | status | logs | help
#
# ensure-env (install/ensure_env.sh; run, test, lint, ci call it, AUTO_INSTALL=0 skips it): the shared conda env `sym` (python 3.12) is reused, or created when absent;
#   never conda base or the system python unless FORCE=1. Another env, with the same words as kcare_robot: CONDA_ENV=<name> | ENV_PREFIX=<path> | USE_CURRENT=1 |
#   PY=<python>; USE_EXISTING=1 never creates (it fails with the env list). No conda on PATH: .venv with the system python3, as before.
# Variables: FLEET=symbolic  CONFIG=fleet.yaml  PORT=8100  HOST=127.0.0.1  RESTART=1  AUTO_INSTALL=1  RUN_ROOT=run  VENV=.venv  ROBOT_AGENT_DIR=../robot_agent
# HOST stays 127.0.0.1 on purpose: the manager can approve motions of real robots and has no authentication; HOST=0.0.0.0 (LAN, URL printed) is opt-in.
# This machine's values (PY, ROBOT_AGENT_DIR, ...) go in env.local.mk (not committed). A second manager: make run PORT=8101 CONFIG=other.yaml
# A robot that does not declare `real: false` is treated as REAL (every motion needs the operator's approval). A robot may declare `start_hint` (how to start it).

-include env.local.mk
AUTO_INSTALL    ?= 1
RESTART         ?= 1
FLEET           ?= symbolic
PORT            ?= 8100
HOST            ?= 127.0.0.1
RUN_ROOT        ?= run
VENV            ?= .venv
ROBOT_AGENT_DIR ?=
HERE            := $(CURDIR)
# robot_agent: the folder next to this checkout, unless env.local.mk or the command line set it
ifeq ($(ROBOT_AGENT_DIR),)
  ifneq ($(wildcard ../robot_agent),)
    ROBOT_AGENT_DIR := $(abspath ../robot_agent)
  endif
endif
export PYTHONPATH := $(HERE)$(if $(ROBOT_AGENT_DIR),:$(ROBOT_AGENT_DIR))$(if $(PYTHONPATH),:$(PYTHONPATH))
export PYTHONDONTWRITEBYTECODE := 1

# the python: PY from env.local.mk / the command line / the environment wins; else install/ensure_env.sh decides (sym env, CONDA_ENV, ENV_PREFIX, .venv ...)
PY_USER := $(if $(filter undefined,$(origin PY)),,$(PY))
ENVSH    = CONDA_ENV="$(CONDA_ENV)" ENV_PREFIX="$(ENV_PREFIX)" USE_CURRENT="$(USE_CURRENT)" USE_EXISTING="$(USE_EXISTING)" FORCE="$(FORCE)" \
           PY="$(PY_USER)" ROBOT_AGENT_DIR="$(ROBOT_AGENT_DIR)" VENV="$(VENV)" bash install/ensure_env.sh
# asked once, only when a recipe needs it (`make help` stays instant)
PY_AUTO  = $(eval PY_AUTO := $(shell $(ENVSH) python))$(PY_AUTO)
ifeq ($(origin PY),undefined)
  PY = $(PY_AUTO)
endif

# the fleet config: fleet.yaml when it exists, else the preset demos/fleet.$(FLEET).yaml; an explicit CONFIG= is used as given
PRESETS := $(sort $(patsubst demos/fleet.%.yaml,%,$(wildcard demos/fleet.*.yaml)))
ifeq ($(origin CONFIG),undefined)
  CONFIG_IS_DEFAULT := 1
  ifneq ($(wildcard fleet.yaml),)
    CONFIG      := fleet.yaml
    CONFIG_NOTE := config: fleet.yaml$(if $(filter command line,$(origin FLEET)), (FLEET=$(FLEET) is ignored while fleet.yaml exists))
  else ifeq ($(origin FLEET),command line)
    CONFIG      := demos/fleet.$(FLEET).yaml
    CONFIG_NOTE := no fleet.yaml: using $(CONFIG) (cp it to fleet.yaml to edit; FLEET=sim picks another preset)
  else
    # no fleet.yaml and no preset asked for: an EMPTY fleet.yaml (no robots), the robots are added in the dashboard and saved into it
    CONFIG        := fleet.yaml
    CONFIG_CREATE := 1
    CONFIG_NOTE   := no fleet.yaml: created an empty one (a fleet with no robots: add them in the dashboard; FLEET=$(FLEET) uses a preset instead)
  endif
endif

LAN_IP ?= $(shell hostname -I 2>/dev/null | awk '{print $$1}')
PID_FILE := $(RUN_ROOT)/.fleet-$(PORT).pid
LOG_FILE := $(RUN_ROOT)/fleet-$(PORT).log
ENSURE   := $(if $(filter 0,$(AUTO_INSTALL)),,ensure-env)
# `run` first runs the `terminate` recipe (same code, no copy), unless RESTART=0
STOPOLD  := $(if $(filter 0,$(RESTART)),,terminate)

.PHONY: install ensure-env run terminate status logs test lint ci fleets help
# one shell per recipe, so `exit` ends the whole recipe
SHELL := /bin/bash
.ONESHELL:
.SILENT:

help:
	awk 'NF == 0 {exit} {sub(/^# ?/, ""); print}' Makefile

install:
	$(ENVSH) install

ensure-env:
	$(ENVSH) ensure

fleets:
	echo "presets (make run FLEET=<name>; default $(FLEET); fleet.yaml wins when it exists):"
	for f in demos/fleet.*.yaml; do
	  n=$${f#demos/fleet.}; n=$${n%.yaml}
	  needs=$$(sed -n 's/^# needs: *//p' "$$f" | head -n 1)
	  printf '  %-16s %s\n' "$$n" "$${needs:-(no needs line)}"
	done

# `run` includes `terminate`: a second `make run` restarts the manager this Makefile started; it never touches a process it did not start
run: $(ENSURE) $(STOPOLD)
	$(if $(CONFIG_CREATE),: > "$(CONFIG)")
	if [ ! -f "$(CONFIG)" ]; then
	  $(if $(CONFIG_IS_DEFAULT),echo "config not found: $(CONFIG) (FLEET=$(FLEET)). Presets: $(PRESETS); or cp one to fleet.yaml",echo "config not found: $(CONFIG). Create it (cp demos/fleet.symbolic.yaml fleet.yaml and edit) or pass CONFIG=...")
	  exit 1; fi
	$(if $(CONFIG_NOTE),echo "$(CONFIG_NOTE)")
	$(if $(filter 0,$(RESTART)),[ ! -f "$(PID_FILE)" ] || ! kill -0 "$$(cat $(PID_FILE))" 2>/dev/null || { echo "already running: pid $$(cat $(PID_FILE)) on port $(PORT) (make terminate PORT=$(PORT) to stop it, or make run without RESTART=0 to restart)"; exit 0; })
	command -v "$(PY)" >/dev/null 2>&1 || { echo "python not found: $(PY) (run make install, or set PY=...)"; exit 1; }
	"$(PY)" -m robot_fleet preflight --config "$(CONFIG)" || true
	if ss -ltn 2>/dev/null | grep -q ":$(PORT) "; then
	  echo "port $(PORT) is already in use by another process (not started by this Makefile): choose another PORT=..."; exit 1; fi
	mkdir -p "$(RUN_ROOT)"
	setsid nohup "$(PY)" -m robot_fleet serve --config "$(CONFIG)" --host $(HOST) --port $(PORT) > "$(LOG_FILE)" 2>&1 & echo $$! > "$(PID_FILE)"
	echo "starting robot_fleet: pid $$(cat $(PID_FILE)), port $(PORT), config $(CONFIG) (log: $(LOG_FILE)) ..."
	for i in $$(seq 1 40); do
	  if ! kill -0 "$$(cat $(PID_FILE))" 2>/dev/null; then echo "the manager exited; last log lines:"; tail -n 15 "$(LOG_FILE)"; exit 1; fi
	  if curl -s -m 2 -o /dev/null -f "http://127.0.0.1:$(PORT)/fleet/robots"; then
	    echo "up: http://$(HOST):$(PORT)   (events: ws://$(HOST):$(PORT)/ws/fleet)   Stop: make terminate$(if $(filter-out 8100,$(PORT)), PORT=$(PORT))"
	    $(if $(filter 0.0.0.0,$(HOST)),echo "    from the network: http://$(or $(LAN_IP),127.0.0.1):$(PORT)")
	    exit 0; fi
	  sleep 0.5; done
	echo "no answer after 20 s: see $(LOG_FILE)"; exit 1

terminate:
	if [ ! -f "$(PID_FILE)" ]; then echo "no pid file for port $(PORT) ($(PID_FILE)): nothing started by this Makefile"
	  ss -ltnp 2>/dev/null | grep ":$(PORT) " | sed 's/^/    but something listens: /'; exit 0; fi
	pid=$$(cat "$(PID_FILE)")
	if kill -0 $$pid 2>/dev/null; then
	  kill $$pid; for i in $$(seq 1 20); do kill -0 $$pid 2>/dev/null || break; sleep 0.5; done
	  if kill -0 $$pid 2>/dev/null; then echo "still alive: sending SIGKILL"; kill -9 $$pid; fi
	  echo "stopped pid $$pid (port $(PORT))"
	else echo "pid $$pid was not running"; fi
	rm -f "$(PID_FILE)"

status:
	if [ -f "$(PID_FILE)" ] && kill -0 "$$(cat $(PID_FILE))" 2>/dev/null; then
	  echo "running: pid $$(cat $(PID_FILE)), port $(PORT)"; curl -s -m 3 "http://127.0.0.1:$(PORT)/fleet/robots" || true; echo
	else echo "not running (port $(PORT))"; ss -ltnp 2>/dev/null | grep ":$(PORT) " | sed 's/^/    but something listens: /'; fi

logs:
	tail -n 40 -f "$(LOG_FILE)"

test: $(ENSURE)
	"$(PY)" -m pytest -q -p no:warnings -p no:cacheprovider tests

# lint: the architecture rules of CLAUDE.md (1: only robot_agent.contract is imported; 2: no robot or site names in code)
lint: $(ENSURE)
	"$(PY)" tools/lint_arch.py

ci: lint test
