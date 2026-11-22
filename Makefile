# robot_fleet: the fleet manager above several robot_agent robots.
#
#   make install                  create .venv and install robot_fleet (+ test tools); robot_agent comes from ROBOT_AGENT_DIR (env.local.mk)
#   make run [CONFIG=fleet.yaml] [PORT=8100] [HOST=127.0.0.1]
#                                 stop the instance this Makefile started on $(PORT) (make terminate), then start the manager in the
#                                 background and wait until it answers
#   make terminate [PORT=8100]    stop the instance `make run` started on $(PORT) (by its pid file only: never by name)
#   make status | logs | test | ci | help
#
# Variables: CONFIG=fleet.yaml  PORT=8100  HOST=127.0.0.1  PY=python3  VENV=.venv  RUN_ROOT=run  ROBOT_AGENT_DIR=<a robot_agent checkout>
# This machine's values (ROBOT_AGENT_DIR, ...) go in env.local.mk (not committed). A second manager: make run PORT=8101 CONFIG=other.yaml
# `fleet.yaml` is machine specific (not committed): start from demos/fleet.sim.yaml or demos/fleet.symbolic.yaml. A robot that does not
# declare `real: false` is treated as REAL (every motion needs the operator's approval).

-include env.local.mk
PY              ?= python3
VENV            ?= .venv
CONFIG          ?= fleet.yaml
PORT            ?= 8100
HOST            ?= 127.0.0.1
RUN_ROOT        ?= run
ROBOT_AGENT_DIR ?=
HERE            := $(CURDIR)
VPY             := $(if $(wildcard $(VENV)/bin/python),$(VENV)/bin/python,$(PY))
export PYTHONPATH := $(HERE)$(if $(ROBOT_AGENT_DIR),:$(ROBOT_AGENT_DIR))$(if $(PYTHONPATH),:$(PYTHONPATH))
export PYTHONDONTWRITEBYTECODE := 1

PID_FILE := $(RUN_ROOT)/.fleet-$(PORT).pid
LOG_FILE := $(RUN_ROOT)/fleet-$(PORT).log

.PHONY: install run terminate status logs test ci help
# one shell per recipe, so `exit` ends the whole recipe
SHELL := /bin/bash
.ONESHELL:
.SILENT:

help:
	sed -n '1,14p' Makefile | sed 's/^# \{0,1\}//'

install:
	command -v "$(PY)" >/dev/null 2>&1 || { echo "python not found: $(PY) (set PY=... or env.local.mk)"; exit 1; }
	if [ ! -x "$(VENV)/bin/python" ]; then "$(PY)" -m venv "$(VENV)"; fi
	"$(VENV)/bin/python" -m pip install -q --upgrade pip
	"$(VENV)/bin/python" -m pip install -q fastapi uvicorn httpx websockets pyyaml "pydantic>=2" pytest anyio
	"$(VENV)/bin/python" -m pip install -q -e . --no-deps
	if [ -n "$(ROBOT_AGENT_DIR)" ]; then "$(VENV)/bin/python" -m pip install -q -e "$(ROBOT_AGENT_DIR)" --no-deps
	else echo "ROBOT_AGENT_DIR is not set (env.local.mk): robot_fleet imports robot_agent.contract, so make it importable (PYTHONPATH or ROBOT_AGENT_DIR)"; fi
	"$(VENV)/bin/python" -c "import robot_fleet; print('robot_fleet installed in $(VENV)')"
	"$(VENV)/bin/python" -c "import robot_agent.contract" 2>/dev/null && echo "robot_agent.contract importable" || echo "WARNING: robot_agent.contract is not importable yet"

# `run` includes `terminate`: a second `make run` restarts the manager this Makefile started; it never touches a process it did not start
run: terminate
	[ -f "$(CONFIG)" ] || { echo "config not found: $(CONFIG). Create it (cp demos/fleet.sim.yaml fleet.yaml and edit) or pass CONFIG=..."; exit 1; }
	command -v "$(VPY)" >/dev/null 2>&1 || { echo "python not found: $(VPY) (run make install)"; exit 1; }
	if ss -ltn 2>/dev/null | grep -q ":$(PORT) "; then
	  echo "port $(PORT) is already in use by another process (not started by this Makefile): choose another PORT=..."; exit 1; fi
	mkdir -p "$(RUN_ROOT)"
	setsid nohup "$(VPY)" -m robot_fleet serve --config "$(CONFIG)" --host $(HOST) --port $(PORT) > "$(LOG_FILE)" 2>&1 & echo $$! > "$(PID_FILE)"
	echo "starting robot_fleet: pid $$(cat $(PID_FILE)), port $(PORT), config $(CONFIG) (log: $(LOG_FILE)) ..."
	for i in $$(seq 1 40); do
	  if ! kill -0 "$$(cat $(PID_FILE))" 2>/dev/null; then echo "the manager exited; last log lines:"; tail -n 15 "$(LOG_FILE)"; exit 1; fi
	  if curl -s -m 2 -o /dev/null -f "http://127.0.0.1:$(PORT)/fleet/robots"; then
	    echo "up: http://$(HOST):$(PORT)   (events: ws://$(HOST):$(PORT)/ws/fleet)   Stop: make terminate$(if $(filter-out 8100,$(PORT)), PORT=$(PORT))"; exit 0; fi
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

test:
	"$(VPY)" -m pytest -q -p no:warnings -p no:cacheprovider tests

# there is no lint in this repo: ci = the tests
ci: test
