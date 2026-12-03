---
hide:
  - toc
---

# Where robot_fleet fits

In the body, this repo is the **many bodies** part. Think of one person who gives work to several people. Each of them has their own senses, brain and hands. robot_fleet is the one who says who does what, and when. It never moves a robot.

!!! abstract "In this page"
    - robot_fleet sits one level above whole bodies. It has no block of its own in the body figure.
    - It decides who does which goal and when. Each robot decides how.
    - Seven boxes show the inside. Six design points show what is special, each with a file and line.

## The body, and the fleet above it

The figure shows **one** robot. robot_fleet stands outside it and talks to the Brain (`robot_agent`) of each robot. Click a block to read about it on the central page: [The robot as a body](https://mtbui2010.github.io/robot_agent/start/body/). The part about this repo is [Many bodies](https://mtbui2010.github.io/robot_agent/start/body/#fleet).

<figure style="overflow-x:auto"><svg class="fd" role="img" aria-label="The robot as a body" width="770" height="233.2" viewBox="0 0 770 233.2"><defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" class="ah"/></marker></defs><text class="hd" x="10" y="20">SENSES</text><text class="hd" x="166" y="20">BRAIN</text><text class="hd" x="330" y="20">NERVES</text><text class="hd" x="488" y="20">SKILLS</text><text class="hd" x="646" y="20">BODY</text><path class="edge" d="M122,68.0 C144.0,68.0 144.0,68.0 166,68.0" marker-end="url(#arr)"/><rect class="lbg" x="128.6" y="59.0" width="30.8" height="16" rx="3"/><text class="lab" x="144.0" y="71.0" text-anchor="middle">asks</text><path class="edge" d="M226.0,97.5 L226.0,154.2" marker-end="url(#arr)"/><rect class="lbg" x="202.2" y="116.85" width="55.6" height="16" rx="3"/><text class="lab" x="230.0" y="128.85" text-anchor="middle">consults</text><path class="edge" d="M286,68.0 C308.0,68.0 308.0,68.0 330,68.0" marker-end="url(#arr)"/><rect class="lbg" x="286.4" y="59.0" width="43.2" height="16" rx="3"/><text class="lab" x="308.0" y="71.0" text-anchor="middle">orders</text><path class="edge" d="M444,68.0 C466.0,68.0 466.0,68.0 488,68.0" marker-end="url(#arr)"/><rect class="lbg" x="447.5" y="59.0" width="37.0" height="16" rx="3"/><text class="lab" x="466.0" y="71.0" text-anchor="middle">calls</text><path class="edge" d="M545.0,97.5 L545.0,161.7" marker-end="url(#arr)"/><rect class="lbg" x="533.6" y="120.6" width="30.8" height="16" rx="3"/><text class="lab" x="549.0" y="132.6" text-anchor="middle">uses</text><path class="edge dash" d="M602,68.0 C624.0,68.0 624.0,68.0 646,68.0" marker-end="url(#arr)"/><rect class="lbg" x="611.7" y="59.0" width="24.6" height="16" rx="3"/><text class="lab" x="624.0" y="71.0" text-anchor="middle">sim</text><path class="edge" d="M703.0,97.5 L703.0,161.7" marker-end="url(#arr)"/><rect class="lbg" x="694.7" y="120.6" width="24.6" height="16" rx="3"/><text class="lab" x="707.0" y="132.6" text-anchor="middle">has</text><a class="blk" href="https://mtbui2010.github.io/robot_agent/start/body/#senses"><title>Senses, voice: details</title><rect class="nb " x="10" y="38.5" width="112" height="59" rx="6"/><text class="t" x="66.0" y="57.5" text-anchor="middle">Senses, voice</text><text class="s" x="66.0" y="72.5" text-anchor="middle">robotapp</text><text class="s" x="66.0" y="87.5" text-anchor="middle">talks to people</text></a><a class="blk" href="https://mtbui2010.github.io/robot_agent/start/body/#brain"><title>Brain: details</title><rect class="nb " x="166" y="38.5" width="120" height="59" rx="6"/><text class="t" x="226.0" y="57.5" text-anchor="middle">Brain</text><text class="s" x="226.0" y="72.5" text-anchor="middle">robot_agent</text><text class="s" x="226.0" y="87.5" text-anchor="middle">commands</text></a><a class="blk" href="https://mtbui2010.github.io/robot_agent/start/body/#understanding"><title>Understanding: details</title><rect class="nb " x="166" y="154.2" width="120" height="74" rx="6"/><text class="t" x="226.0" y="173.2" text-anchor="middle">Understanding</text><text class="s" x="226.0" y="188.2" text-anchor="middle">embodiplan</text><text class="s" x="226.0" y="203.2" text-anchor="middle">vision, language,</text><text class="s" x="226.0" y="218.2" text-anchor="middle">speech servers</text></a><a class="blk" href="https://mtbui2010.github.io/robot_agent/start/body/#nerves"><title>Nerves: details</title><rect class="nb " x="330" y="38.5" width="114" height="59" rx="6"/><text class="t" x="387.0" y="57.5" text-anchor="middle">Nerves</text><text class="s" x="387.0" y="72.5" text-anchor="middle">robot_agent</text><text class="s" x="387.0" y="87.5" text-anchor="middle">bus, connections</text></a><a class="blk" href="https://mtbui2010.github.io/robot_agent/start/body/#skills"><title>Skills: details</title><rect class="nb " x="488" y="38.5" width="114" height="59" rx="6"/><text class="t" x="545.0" y="57.5" text-anchor="middle">Skills</text><text class="s" x="545.0" y="72.5" text-anchor="middle">kcare_robot</text><text class="s" x="545.0" y="87.5" text-anchor="middle">aiworker_robot</text></a><a class="blk" href="https://mtbui2010.github.io/robot_agent/start/body/#vla"><title>VLA skill: details</title><rect class="nb " x="488" y="161.7" width="114" height="59" rx="6"/><text class="t" x="545.0" y="180.7" text-anchor="middle">VLA skill</text><text class="s" x="545.0" y="195.7" text-anchor="middle">vlaserve</text><text class="s" x="545.0" y="210.7" text-anchor="middle">practised motion</text></a><a class="blk" href="https://mtbui2010.github.io/robot_agent/start/body/#body"><title>Body frame: details</title><rect class="nb " x="646" y="38.5" width="114" height="59" rx="6"/><text class="t" x="703.0" y="57.5" text-anchor="middle">Body frame</text><text class="s" x="703.0" y="72.5" text-anchor="middle">robot_body</text><text class="s" x="703.0" y="87.5" text-anchor="middle">limits, reflexes</text></a><a class="blk" href="https://mtbui2010.github.io/robot_agent/start/body/#eyes"><title>Eyes: details</title><rect class="nb " x="646" y="161.7" width="114" height="59" rx="6"/><text class="t" x="703.0" y="180.7" text-anchor="middle">Eyes</text><text class="s" x="703.0" y="195.7" text-anchor="middle">cameras and</text><text class="s" x="703.0" y="210.7" text-anchor="middle">sensors</text></a></svg></figure>

The fleet commands each robot in the [autonomous mode](https://mtbui2010.github.io/robot_agent/start/body/#mode-auto): it sends goals with the planner name `sage` (`robot_fleet/spoke.py:18`). Without that name the robot would take its older open-loop path and run the prompt as it is (`spoke.py:16-17`).

## What it is, for a new reader

robot_fleet is one small service (port 8100 by default) that sits above several robots. A person gives it one request. It splits the request into goals, picks a robot for each goal, and keeps two robots from using the same place at once.

It does **not** plan motions, run a camera, or talk to a robot's hardware. Each robot is a separate `robot_agent` process, and that process decides how to do its goal.

SOURCE: `CLAUDE.md` (first paragraph) and `docs/SPEC.md`.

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

**Who calls it, whom it calls.** The robotapp Fleet tab calls it at `http://localhost:8100` (`robotapp/docs/architecture.md:36-37`; the default URL is in `robotapp/frontend/lib/fleet.ts:15`). It calls each robot's `robot_agent` over HTTP and WebSocket (`robot_fleet/spoke.py:1`).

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
