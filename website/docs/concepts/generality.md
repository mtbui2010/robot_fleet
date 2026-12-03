# Generality

!!! abstract "In this page"
    - The manager has no robot, place, object or language in its code. All of them are declared in `fleet.yaml`.
    - Each robot is one `robot_agent` process. The manager reaches it only through documented seams.
    - The same manager code drives a symbolic robot and a simulated kcare robot. Only the file changes.
    - At the end: what this does **not** claim.

## The idea in plain words

Think of a conductor who has a list of musicians. The conductor does not know the instruments. The list says who is in the room and what each can play. A new musician is a new line in the list. The conductor does not change.

The manager is the conductor. `fleet.yaml` is the list. The rule in `CLAUDE.md` says it exactly: no robot, site, object or language facts in code. They are declared data, labelled with a `source` or marked `assumed`. With no data, the feature does nothing.

## What is declared in fleet.yaml

| Declared item | Key | Meaning |
|---|---|---|
| Robots | `robots: [{id, url, real}]` | Which robot_agent processes exist, where they listen, and whether they are real. |
| Logical places | `places` | A name the fleet uses, mapped to each robot's own place key. |
| Exclusive zones | `exclusive` | Logical places that only one robot may use at a time. |
| Policy | `policy` | What to do on failure, whether a person must approve, which robot understands requests, how to choose a robot. |
| Voice | `policy.fleet_voice`, `policy.robot_voice`, `voice_packs/<lang>.json` | Whether the fleet speaks, and the sentence templates per language. |
| Shared or private objects | `per_robot_objects` | Objects that exist once per robot. |

A **logical place** is a name such as `kitchen_counter`. Each robot maps it to its own key, for example `counter@kitchen`. Two robots may use different keys for one real place. The manager never uses coordinates.

SOURCE: `docs/SPEC.md` sections 1 and 2; `robot_fleet/config.py`. Full key list: [fleet.yaml](../reference/fleet-yaml.md).

## What a robot must offer: the seams

A **seam** is one documented place where two programs meet. The robot side is written in `docs/fleet_seams.md` of robot_agent. The manager needs these four.

| Seam | What the manager gets or sends |
|---|---|
| `GET /robot/manifest` | The robot's name, version, `plan_actions`, `capabilities`, its own `places`, and since the pack keys: `goal_kinds` and `question_kinds`. It starts nothing. |
| Goals with `client_ref` | A goal is sent with `client_ref {plan_id, goal_id, attempt, hash}`. A resend of the same key does not start a second run. |
| `busy: "refuse"` | If the robot already runs something, it answers `refused` with reason `busy`. Nothing is injected. |
| `WS /ws/events` | A read-only stream of run events. It never starts or cancels a run. |

SOURCE: `docs/fleet_seams.md` (robot_agent), `docs/SPEC.md` section 5. The same page says no real robot and no real language model ran any of these seams (fake agent, scripted model).

One more call is used: `POST /agent/cancel` for stop. And one run option, `goals_only`, makes a robot understand a request and return goals without acting.

## Goal kinds come from the robot

The manager once kept its own table of goal kinds. That table is now data. SOURCE: `docs/CHANGELOG.md`, 2026-11-23.

- A robot that reports `goal_kinds` in its manifest says itself which kinds it can take, what they need, and which slots are objects and places.
- A robot that reports none is judged by `robot_fleet/compat/needs_v1.json`. It is labelled "robot_agent before the pack schema".
- The changelog says a differential test against copies of the old code shows identical answers for robots with no `goal_kinds`. See `tests/test_manifest_needs.py`. This page did not run that test.

## The same manager, different robots

Two demo files declare two different kinds of robot. The manager code is the same.

| File | Robots | ENV keys look like | Source of the keys |
|---|---|---|---|
| `demos/fleet.symbolic.yaml` | two `symbolic_robot` home servers, ports 8011 and 8012 | `armchair@living`, `counter@kitchen` | The file's `source`: the house layout `senior_flat` of symbolic_robot. |
| `demos/fleet.sim.yaml` | two simulated kcare robots (MuJoCo houses), ports 8001 and 8002 | `sofa@living room`, `drawer@kitchen` | The file's `source`: the `sim_house` config of the simulator. The simulator was the repo `kcare_sim` when the file was written; it is now the `sim/` part of `kcare_robot`. The file itself still says `kcare_sim` and ports 8001 and 8002 (not updated to the current port plan; not run here). |

Both files set `real: false` for every robot. Both use `approval: auto`, which the loader allows only for non-real robots.

There is also a third use in the changelog: a case study with water pipes (`per_robot_objects`, "PEX case study"). It is named in `docs/CHANGELOG.md`. Its results are not repeated here (not verified).

## What is data and what is code

| Question | Data (`fleet.yaml` or a data file) | Code (`robot_fleet/*.py`) |
|---|---|---|
| Which robots exist? | `robots` | The registry reads the list. |
| Where is "the kitchen counter" for robot b? | `places` | `FleetConfig.robot_key` looks it up. |
| Which places are shared? | `exclusive` | `LockTable` holds them all-or-nothing. |
| What can a robot do? | The robot's own manifest | `can_take` reads the manifest. |
| What does a goal kind touch? | The robots' `goal_kinds`, or `compat/needs_v1.json` | `kinds.py` and `graph.footprint` read it. |
| What does the fleet say? | `voice_packs/<lang>.json` | `narrator.py` fills templates. |
| Who must approve? | `policy.approval`, `real` | The orchestrator waits in `awaiting_approval`. |
| How is a robot chosen? | `policy.assign` and measured history | `scheduler.py` and `assign.py` apply the rule. |
| How are goals ordered? | `policy.order_words` (default empty) | `graph.py` builds edges from shared objects and places. |
| How are sockets used, and what is a conflict? | nothing | `spoke.py`, `scheduler.py`, `locks.py`. This is the part that is code. |

Code is the **mechanism**: the graph, the scheduler, the locks, the sockets, the approval gate. Data is the **world**: who, where, what is shared, what is said.

## Add a robot: one entry in fleet.yaml

1. Start a `robot_agent` process for the new robot. One process is one robot.
2. Add it to `robots` with a unique `id` (letters, digits, underscore), its `url`, and `real`. If it is real, say `real: true` or leave `real` out. A missing `real` means real.
3. In `places`, add the robot's own key under each logical place it can reach. A logical place with no key for this robot means the robot cannot take goals that use it.
4. Add a new logical place to `exclusive` if the robot shares a surface with another robot.
5. Reload the manager, or call `PUT /fleet/robots/{id}` at run time. The edit refreshes the manifests, and the new robot can take a ready goal at once.

```yaml
robots:
  - id: c
    url: http://127.0.0.1:8003
    real: false
places:
  kitchen_counter: {a: "counter@kitchen", b: "counter@kitchen", c: "bench@kitchen"}
```

SOURCE: `docs/SPEC.md` section 2 and `docs/API.md` ("Editing the fleet"). The example values are made up for this page. Whether robot c exists and works: not verified.

No manager code changes. If the new robot's package reports `goal_kinds`, even a goal kind the manager has never heard of can be assigned. SOURCE: `docs/CHANGELOG.md`, 2026-11-23.

## Where the language model and the behaviour tree meet

The manager itself has no language model. SOURCE: `docs/SPEC.md`, first paragraph. The model sits **inside the robot**. The `goals_only` run option makes one robot read the person's words and return typed goals. The manager then turns those goals into a graph with plain rules. Each robot runs its goal with its own planner (`planner: "sage"` is sent in the goal message). So the language meets the plan at one place: the robot's understand step, which hands typed goals up to the manager.

How this works in a dialogue, and what the behaviour tree does on the robot, is on its own page: [Dialogue and the LLM + behaviour tree](dialogue-and-llm-bt.md).

## What generality does NOT claim

- **Not every robot.** A robot must be a `robot_agent` process with the seams above. For a robot without them, an adapter would be needed. No such adapter is in this repo (inference, not verified).
- **Not tested on many robots.** The documents name a symbolic robot, a simulated kcare robot and a pipe case study. This page did not run any of them. How many kinds of robot were really driven: not verified.
- **Not real robots.** The seams page says no real robot ran them. `docs/dialogue.md` says the dialogue demo was "not run on real or simulated robots yet".
- **Not free of assumptions.** `liveness_s` (10 s) and `max_wait_s` (120 s) are marked ASSUMED in the docs. The voice pack is labelled "assumed: wording written for the 2026-11-21 fleet dialogue demo".
- **Not every kind of work.** The demo does not do joint goals, handover between robots, collision avoidance, shared object memory or automatic reassignment. SOURCE: `docs/SPEC.md` section 8.
- **Not automatic world knowledge.** The manager does not learn places. A person or a file must declare them. A place that is not declared in `places` is private to a robot and conflicts with nothing.
- **Not language-free by itself.** Wording lives in `voice_packs/<lang>.json`. Only `en.json` is in this checkout. A missing key falls back to English or says nothing.
