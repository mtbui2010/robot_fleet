# robot_fleet

The fleet manager above several `robot_agent` robots (one robot per process). It decides WHO does which goal and WHEN; each robot decides HOW (its own planner, recovery and safety). Design and contracts: [docs/SPEC.md](docs/SPEC.md).

## Rules
1. Imports: only `robot_agent.contract` from robot_agent (never the engine, never embodiplan). Talk to robots over their HTTP/WebSocket API.
2. No robot, site, object or language facts in code: they are declared data in `fleet.yaml` (labelled `source` or `assumed`). No data = the feature does nothing.
3. A robot that does not declare `real` is REAL: every motion needs the operator's approval of the plan first.
4. Never reassign a goal that has started. Stop = stop in place, all robots in parallel; an empty or failed cancel is shown as a warning.
5. Pure logic (graph, scheduler, locks) has no IO and no clock: unit tests are plain.
6. Tests: no network except in the demo; fake robots (`FakeSpoke`) for the manager; `make ci` (lint + tests) before every commit; docs and CHANGELOG with every feature.
7. Commit messages say what and why; commits end with the Co-Authored-By Sonnet and Claude-Session lines of the session; never push without the owner's word.

## Commands
`make run` (first ensure-env: shared conda env `sym`, or `CONDA_ENV`/`ENV_PREFIX`/`USE_CURRENT`/`PY`; `AUTO_INSTALL=0` skips; includes `make terminate`, `RESTART=0` skips; config `fleet.yaml`, else `demos/fleet.$(FLEET).yaml` when `FLEET=` is given, else an empty `fleet.yaml` (no robots, added in the dashboard); `make fleets` lists the presets; `PORT=8100`, `HOST=127.0.0.1` on purpose: it can approve real motions, `0.0.0.0` is opt-in), `make install`, `make terminate`, `make status | logs | test | lint | ci`. `make lint` = `tools/lint_arch.py` (rules 1 and 2; names: `tools/forbidden_names.txt`). Every repo of the owner has `make install`, `make run` (with `make terminate` inside) and `make terminate` (skill dev-feature).
