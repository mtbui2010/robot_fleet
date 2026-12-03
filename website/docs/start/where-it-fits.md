# Where robot_fleet fits

!!! abstract "In this page"
    - robot_fleet is in the **PEOPLE** block of the shared map.
    - It decides who does which goal and when. It never moves a robot.
    - Seven boxes show the inside. Six design points show what is special, each with a file and line.

Full map of the repos (PEOPLE, BRAIN, ROBOT REPOS, BODY, WORLD): [the common map](https://mtbui2010.github.io/robot_agent/start/map/).

## What it is, for a new reader

robot_fleet is one small service (port 8100 by default) that sits above several robots. A person gives it one request. It splits the request into goals, picks a robot for each goal, and keeps two robots from using the same place at once.

It does **not** plan motions, run a camera, or talk to a robot's hardware. Each robot is a separate `robot_agent` process, and that process decides how to do its goal.

The map has five blocks: PEOPLE (robotapp, robot_fleet, robot_teleop), BRAIN (robot_agent, embodiplan, and the AI servers), ROBOT REPOS (kcare_robot, aiworker_robot, symbolic_robot), BODY (robot_body) and WORLD (the real robot over ROS 2, or a simulator). robot_fleet talks to the BRAIN block only, one `robot_agent` per robot.

SOURCE: `CLAUDE.md` (first paragraph) and `docs/SPEC.md`. The block names come from the common map (checked against the framework notes of 2026-12-03).

## Inside the repo

```mermaid
flowchart TB
  UI["dashboard<br/>(robotapp, or a script)"] -- "REST + WS /ws/fleet" --> API["api.py, api_edit.py"]
  API --> ORCH["orchestrator.py<br/>one task per plan"]
  ORCH --> PURE["graph.py, scheduler.py, locks.py<br/>pure: no IO, no clock"]
  ORCH --> SP["registry.py + spoke.py<br/>HttpSpoke per robot"]
  SP -- "HTTP /robot/manifest, /agent/cancel<br/>WS /ws/agent" --> R["robot_agent<br/>one process per robot"]
  CFG["fleet.yaml<br/>read by config.py"] --> ORCH
  API -. "PUT /fleet/robots/{id}<br/>saved back to the file" .-> CFG
```

SOURCE: routes in `robot_fleet/api.py:106-165` and `robot_fleet/api_edit.py:63-80`; paths in `robot_fleet/spoke.py:37`, `:67`, `:91`; default port in `robot_fleet/__main__.py`. The seven boxes group the modules listed on [Architecture](architecture.md).

**Who calls it, whom it calls.** The robotapp Fleet tab calls it at `http://localhost:8100` (`robotapp/docs/architecture.md:36-37`; the editor code is `robotapp/frontend/components/FleetEditor.tsx:9-10`). It calls each robot's `robot_agent` over HTTP and WebSocket (`robot_fleet/spoke.py:1`).

## What is special about the design

1. **It imports only the contract of robot_agent.** Rule 1 says never the engine, never embodiplan (`CLAUDE.md`, rule 1). `make lint` runs `tools/lint_arch.py` for rules 1 and 2 (`CLAUDE.md`, Commands). The manager talks to robots over the network (`robot_fleet/spoke.py:9-10` imports `httpx` and `websockets`, not robot_agent).
2. **Robots, places and policy are data.** `robot_fleet/config.py:1` says no robot or site fact lives in code. A robot that does not say `real` is treated as real (`config.py:22`). `approval: auto` is refused while any robot is real (`config.py:81-82`).
3. **A fleet may start with no robots.** An empty `fleet.yaml` is a valid fleet (`config.py:121-122`). Robots are then added at runtime with `PUT /fleet/robots/{id}` (`api_edit.py:67`) and saved back into the file. See [Run the fleet manager](run-the-fleet.md).
4. **The decision logic is pure.** `graph.py` and `locks.py` import no network or file module (`graph.py:5-11`, `locks.py:3-5`). Rule 5 forbids IO and a clock there (`CLAUDE.md`, rule 5). Tests use `FakeSpoke`, so no network is needed (`CLAUDE.md`, rule 6).
5. **Locks are all-or-nothing, in sorted order.** `locks.py:13-14` sorts the wanted places before it takes them. A fixed order is the usual way to avoid a deadlock (the code comment does not say this; not checked).
6. **A started goal is never reassigned, and a goal asks a busy robot to refuse.** `CLAUDE.md` rule 4. The goal message carries `"busy": "refuse"` (`spoke.py:173`).

## Read in this order

1. [Key ideas](key-ideas.md): the six ideas in plain words.
2. [Architecture](architecture.md): the modules and one request step by step.
3. [Run the fleet manager](run-the-fleet.md): start it, with or without a `fleet.yaml`.
4. [Generality](../concepts/generality.md): why the manager knows no robot.
5. [Assigning work, conflicts and failures](../concepts/assigning-work.md): how a goal gets a robot.
6. [fleet.yaml](../reference/fleet-yaml.md) and [Known limits](../reference/known-limits.md).

## Real output

This command was run on 2026-12-02 in a checkout of this repo. It only prints help and starts no server.

```text
$ python3 -I -c "import sys; sys.path.insert(0,'.'); sys.argv=['robot_fleet','serve','--help']; from robot_fleet.__main__ import main; main()"
usage: robot_fleet serve [-h] --config CONFIG [--host HOST] [--port PORT]

options:
  -h, --help       show this help message and exit
  --config CONFIG
  --host HOST
  --port PORT
```

Not run for this page: `make run`, any request to the API, any robot. Screenshots of the dashboard: to capture.
