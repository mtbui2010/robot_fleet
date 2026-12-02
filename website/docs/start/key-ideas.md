# Key ideas

!!! abstract "In this page"
    - Six ideas explain the design.
    - Each idea has a place in the repo where you can check it.

## 1. Two tiers: who and when, then how

The manager decides **who** does which goal and **when**. It uses rules and no language model. Each robot decides **how** to do its goal, with its own planner and recovery.

SOURCE: `docs/SPEC.md`, first paragraph ("two-tier design A").

## 2. The unit of work is a typed goal

A goal is a small record such as `{type: on, object: cup, from: "", to: "table@living room"}`. The manager sends goals, not motion commands. A robot turns a goal into steps by itself.

SOURCE: `docs/SPEC.md` section 3 and `docs/API.md`.

## 3. The manager knows no robot

Robots, places, exclusive zones, policy and voice wording are declared data. The manager code has no robot name, no site name and no object name. If the data is missing, the feature does nothing.

SOURCE: rule 2 in `CLAUDE.md`. See [Generality](../concepts/generality.md).

## 4. A robot is reached only through documented seams

A **seam** here means one documented place where two programs meet. The manager calls a robot only through `GET /robot/manifest`, goal messages with `client_ref`, the `busy: refuse` answer, and `/ws/events`. The seams are written in `docs/fleet_seams.md` of robot_agent.

SOURCE: `docs/SPEC.md` section 5.

## 5. A person approves before a real robot moves

A robot that does not declare `real: false` is treated as real. A plan for it waits for approval. The fleet reads the plan back in plain sentences first.

SOURCE: rule 3 in `CLAUDE.md`; `config.py` refuses `approval: auto` when any robot is real.

## 6. A started goal is never moved to another robot

If a goal has started and then fails, the manager does not give it to another robot. Stop means stop in place, on all robots at the same time.

SOURCE: rule 4 in `CLAUDE.md`.

## Where the pure logic lives

The graph, the scheduler and the lock table have no input or output and no clock. Plain unit tests cover them. The orchestrator passes in the time and the measured history.

SOURCE: rule 5 in `CLAUDE.md`; `docs/SPEC.md` section 4.
