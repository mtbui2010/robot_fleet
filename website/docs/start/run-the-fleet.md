# Run the fleet manager

!!! warning "Not run for this site"
    No command on this page was run while writing it. The commands come from `Makefile`, `docs/API.md` and the demo notes. A real robot moves for real. Read rule 3 in `CLAUDE.md` first.

## What you need

- A checkout of `robot_fleet` and a checkout of `robot_agent`.
- One or more `robot_agent` processes that are already running. One process is one robot.
- Optional: a `fleet.yaml` that names them. Start from `demos/fleet.symbolic.yaml` or `demos/fleet.sim.yaml`. The real `fleet.yaml` is machine specific and not committed.

## Is fleet.yaml required?

No. An empty or missing `fleet.yaml` means a fleet with no robots yet. SOURCE: `robot_fleet/config.py:121` (an empty file loads as a fleet labelled `assumed`) and `docs/CHANGELOG.md`.

- `make run` with no `fleet.yaml` and no `FLEET=` creates an empty `fleet.yaml` and prints a note (`Makefile`, `CONFIG_CREATE`). Then you add the robots in the dashboard. Each add is `PUT /fleet/robots/{id}` and is saved into the file (`docs/SPEC.md`, section 6).
- `make run FLEET=sim` (or another preset from `make fleets`) uses `demos/fleet.<name>.yaml` when there is no `fleet.yaml`.
- A file that has content still needs a `source` label or `assumed: true`, or it is refused.

## Install and run

```bash
make install            # prepares the python env: the shared conda env `sym` (.venv only without conda)
                        # robot_agent comes from ROBOT_AGENT_DIR (default ../robot_agent)
make run                # no fleet.yaml: creates an empty one (no robots); add robots in the dashboard
make run CONFIG=fleet.yaml PORT=8100   # an explicit config, as before
make status
make logs
make terminate          # stops only the manager that make run started on that port
```

SOURCE: header of `Makefile`. `make run` runs `make terminate` first (unless `RESTART=0`), so it restarts the manager it started before. It then warns about robots that do not answer (`preflight`). It never stops a process by name.

The Python entry point behind `make run`:

```bash
python -m robot_fleet serve --config fleet.yaml --host 127.0.0.1 --port 8100
```

SOURCE: `robot_fleet/__main__.py` and `docs/API.md`. The OpenAPI document is then at `/openapi.json`.

## Check that it sees the robots

```bash
curl http://127.0.0.1:8100/fleet/robots
```

SOURCE: `docs/API.md`. The answer lists each robot with `state` `idle`, `busy` or `lost`. A robot that is not reachable is shown as `lost`. What it prints on your machine: not verified.

## Send a request

```bash
curl -X POST http://127.0.0.1:8100/fleet/requests \
     -H 'content-type: application/json' \
     -d '{"text": "put the cup on the table", "lang": "en"}'
# -> {"plan_id": "p1", "state": "understanding"}
```

Then read the plan with `GET /fleet/plans/p1`. When the state is `awaiting_approval`, approve it:

```bash
curl -X POST http://127.0.0.1:8100/fleet/plans/p1/approve \
     -H 'content-type: application/json' -d '{"operator": "your-name"}'
```

SOURCE: the examples in `docs/API.md`. A call to approve in any other state returns 409.

## Stop

`POST /fleet/stop` tells every robot to cancel, in parallel, and the robots stop in place. A cancel that fails or cancels nothing is shown as a warning.

## The demos

| Demo | Needs | Notes |
|---|---|---|
| `demos/fleet.symbolic.yaml` and `demos/symbolic_setup.md` | two `symbolic_robot` home servers on ports 8011 and 8012 | Symbolic worlds. No ROS, no physics. |
| `demos/fleet.sim.yaml` and `demos/sim_setup.md` | two simulated kcare houses in containers, ports 8001 and 8002 as written in the file. The simulator it names, `kcare_sim`, is now the `sim/` part of `kcare_robot`, so the commands in `sim_setup.md` are out of date (not checked against the new `kcare_robot`). | The config comment says the actuation of robot a was stuck (see `sim_setup.md`). |
| `demos/dialogue.py` | an in-process manager with fake or real robots | Plays a scripted person. SOURCE: `docs/dialogue.md` says it was "not run on real or simulated robots yet". |

## Tests

`make test` and `make ci` (lint and tests). SOURCE: `CLAUDE.md`, rule 6. The manager tests use `FakeSpoke`, so they need no network. Results: not verified here.

## Safety reminders

- Two clients that drive the same robot is unsafe. The manager's busy refuse protects a robot from a second goal from the manager. It does not stop a person from starting a run on that robot from another tool (not verified).
- Do not set `approval: auto` unless every robot is `real: false`. The loader refuses it otherwise.
