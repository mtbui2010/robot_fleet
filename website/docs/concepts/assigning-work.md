---
sources: [robot_fleet:docs/SPEC.md, robot_fleet:docs/API.md, robot_fleet:docs/CHANGELOG.md, robot_fleet:robot_fleet/graph.py, robot_fleet:robot_fleet/scheduler.py, robot_fleet:robot_fleet/locks.py, robot_fleet:robot_fleet/orchestrator.py, robot_fleet:robot_fleet/config.py, robot_agent:docs/fleet_seams.md]
verified_at: {robot_fleet: b356270}
---

# Assigning work, conflicts and failures

The manager decides **who** does each goal and **when**. It uses fixed rules and no LLM. This page shows how a plan becomes goals for single robots, how two robots avoid each other, and what happens when something goes wrong.

!!! abstract "In this page"
    - Goals that share an **object** or a **place** are ordered. All other goals are independent and can run in parallel on different robots.
    - A robot is chosen only if it can do the goal and knows every place the goal uses. Default rule: the least loaded robot, then the lowest id.
    - **Exclusive places** are locked: only one goal at a time. A busy robot refuses a second goal. A goal is sent with a key that makes a resend safe.
    - A **failed** goal cancels the goals that depend on it. Independent goals go on. A started goal is **never** moved to another robot.
    - Everything is shown with a recorded run of two symbolic robots. Not run on real robots.

## The idea in plain words

Think of a kitchen with two cooks and one oven. The head cook writes the order of the work. Two jobs that use the same bowl must wait for each other. Two jobs that need the oven take turns. If a cook leaves the room, the head cook does not give the half-finished dish to someone else. The head cook says "this job failed" and goes on with the jobs that do not need that dish.

The **manager** is the head cook. It never cooks: it never moves a robot (SOURCE: `docs/SPEC.md` section 4).

## From a plan to goals for each robot

The plan starts as a list of typed goals from the understanding robot (see [Dialogue and the LLM + behaviour tree](dialogue-and-llm-bt.md)). Then four things happen in order. Each step filters the choice of the next (SOURCE: `docs/SPEC.md` section 4b).

### 1. The goal graph

Each goal has a **footprint**: the objects and the logical places it uses. A **logical place** is a name in `fleet.yaml` such as `kitchen_counter`. Each robot maps it to its own map key. The manager never uses coordinates.

Goal j comes **after** goal i (i is earlier in the list) when:

- they share an object, or
- they share a place or container, or
- an order hint says so.

An order hint exists only when the request text contains a word listed in `policy.order_words`. The default list is empty. So by default **only shared resources order goals**, not words like "then" (SOURCE: `graph._hints_from_text`, `config.py`). A cycle is an error.

Two options change what counts as shared:

- `per_robot_objects`: an object that exists once **per robot**, for example a wall section each robot works on. Goals on it are not ordered and not tied to one robot (SOURCE: `docs/CHANGELOG.md`, 2026-11-22). Default: empty list.
- `policy.sticky_chains` (default `true`): a goal that shares an object with an earlier goal stays on the robot of that earlier goal. Reason: robots have separate object memory (SOURCE: `docs/SPEC.md`).

A goal whose predecessors are all `done` is `ready`. Others stay `pending`.

### 2. Which robots can take a goal

A robot is **feasible** for a goal when both are true (SOURCE: `scheduler.feasible_robots`):

- The goal kind is possible for it. A robot that reports `goal_kinds` in `GET /robot/manifest` answers for itself. For a robot that reports none, an old table (`compat/needs_v1.json`) is used.
- Every logical place of the goal maps to a key for that robot.

If any goal has no feasible robot, the plan is `refused` before the person sees a read-back.

### 3. Locks on exclusive places

`exclusive` lists logical places that only one robot may use at a time. A lock is held by one goal from release until the goal is done, failed or canceled. The lock table takes all locks of a goal or none, in sorted order. So two robots cannot block each other in a circle (SOURCE: `locks.py`). A goal that cannot get its locks stays `ready` and tries again later.

### 4. The choice among free robots

Order inside the manager (SOURCE: `docs/SPEC.md` section 4b):

1. Only free, feasible robots count. For a sticky chain, only the robot that holds the object's state.
2. A robot that **still holds** an object from a failed goal is chosen last.
3. With `avoid_failing: true`, a robot whose last `health_k` (default 2) counted outcomes of that goal kind all failed is chosen last.
4. Inside the best group: `assign: first_idle` (default: fewest assigned goals, then robot id), or `earliest_finish` (uses measured median times).

`earliest_finish` is opt-in. It uses only **measured** seconds. A robot without an estimate means `first_idle`. A goal waits for a better robot at most `max_wait_s` (120 s, ASSUMED by the owner, not measured). Offline test with **fake** latencies: with one robot 3x slower, six goals took 60 s with `first_idle` and 50 s with `earliest_finish`. For equal robots both gave 30 s (MEASURED in `tests/test_assign_sim.py`, fake latencies, not real robots).

The reason of each choice is in the plan view (`choice.why`) and the fleet says it only for `earliest_finish` and for an avoided robot.

## Parallel robots: a recorded example

These numbers come from `demos/results_symbolic/summary.md`. The robots are symbolic: they move nothing, and wall time is mostly the robots' LLM planning (SOURCE: `demos/symbolic_setup.md`). Two separate worlds, not two robots in one space.

| Task | What it tests | Wall time, 2 robots | Wall time, 1 robot |
|---|---|---|---|
| 01 | two independent goals | 115.2 s (robots a, b) | 149.8 s |
| 02 | a chain of 3 goals on one object | 140.9 s (robot a only) | 138.9 s |
| 04 | two goals that share a place | 116.5 s | 116.6 s |

MEASURED, one run each. One run per cell is not enough to claim a speed-up. The chain (02) used one robot, as the rule says. I did not look inside task 04 to see how its goals were ordered.

## Policy: what happens when a goal fails

`policy.on_fail` (SOURCE: `scheduler.on_outcome`):

- `continue_independent` (default): the goals that come after the failed goal (directly or through other goals) are `canceled`. Independent goals go on.
- `stop_all`: every goal that has not started is `canceled`.

A plan is `done` only when all goals are `done`. Otherwise, when nothing is left to run, it is `failed`.

### A real example

Task 07 of the symbolic run (`demos/results_symbolic/two/task_07.json`, 2026-11-21). The person asked for three things. Robot a had to put a red mug on the nightstand, then move the same mug to the bed. Robot b had to put a remote on the TV stand.

| Goal | Robot | End state | Why |
|---|---|---|---|
| g1 put mug on nightstand | a | `failed`, code `blocked` | "no free spot on nightstand@bedroom" |
| g2 move mug to bed | a (planned) | `canceled` | depends on g1 (same object) |
| g3 put remote on TV stand | b | `done` at 130.0 s | independent |

The fleet's last line was: "The plan ended with problems: 1 of 3 goals finished, 1 failed." Both first goals started at about 52.4 s. Robot b finished at 130.0 s. Robot a failed at 150.5 s. MEASURED, one run. In the same table, the one-robot run of that task ended with 0 of 3 goals done (`summary.md`).

The goal's outcome has this shape (SOURCE: `docs/API.md`): `{started, status: success|failed|aborted, code, msg, run_id, duration_s}`.

## Busy refuse, `client_ref` and the key token

The manager sends each goal with `busy: "refuse"` and a `client_ref`. Both come from the robot's fleet seams (SOURCE: `robot_agent` `docs/fleet_seams.md`).

**Busy refuse.** If a robot is already running something (for example started by a person on its own dashboard), it answers `{"event": "refused", "reason": "busy"}` and starts nothing. The manager sees `started: false`. The goal goes back to `ready`. That robot is not offered a goal again for 1 s (`BUSY_COOLDOWN_S`, SOURCE: `orchestrator.py`). The code treats **every** `refused` reason as "not started": a goal refused as `stale` or `conflict` also goes back to `ready`. The SPEC text says those are failures. I did not check which one a test covers.

**`client_ref`.** It has four fields: `plan_id`, `goal_id`, `attempt` and `hash` (a SHA-256 of the goal's content). The robot keeps the key `(plan_id, goal_id)`. It answers a resend safely:

| The robot sees | Answer |
|---|---|
| a new key | start the goal |
| same key, same hash, run still going | `duplicate`: keep streaming that run. No second run |
| same key, same hash, run ended | `duplicate`: read the result from `GET /runs/{id}` |
| same key, other hash | `refused: conflict` |
| same key, lower `attempt` | `refused: stale` |

**The per-process token.** Plan ids (`p1`, `p2`) repeat in every manager process. A robot keeps its list of keys. Without a fix, a second run with the same ids was answered `duplicate` or `conflict`. So the manager sends `plan_id` as `<token>-p1`, where the token is 3 random bytes (6 hex characters) made when the manager starts (SOURCE: `orchestrator.py`, `self._token`). A new manager process gives new keys. A robot remembers only the last 50 finished runs (SOURCE: `fleet_seams.md`).

## When one robot fails or is lost

**A goal fails.** The robot's `done` has status `failed` and a code. The goal is `failed`. Dependents are canceled by policy. The manager never gives the same goal to another robot (SOURCE: `CLAUDE.md` rule 4). If the failed robot still holds an object, the manager says so once and gives new work to robots with free hands first. It never puts the object down itself.

**A robot is lost.** There are two ways the manager finds out:

- The robot's event stream ends without a `done`. The goal fails with code `lost`.
- The liveness check: while a robot has a goal or is `lost`, the manager probes it every `liveness_s / 2`. If it is silent for `liveness_s` (default 10 s, ASSUMED), the robot is `lost` and its goal fails with code `lost`.

In the second case the goal's **locks stay held**. Time does not free them. The operator frees them with `POST /fleet/locks/{resource}/release`, because the robot may still be moving (SOURCE: `docs/API.md`, `orchestrator._lose`). In the first case the code releases the locks. A lost robot that answers again and holds no goal returns to `idle`.

**Understanding fails.** The manager tries the next robot, because understanding moves nothing. If all fail, the plan is `refused`, each failure is listed once.

**Stop.** `POST /fleet/stop` cancels on every robot in parallel, 5 s each. A failed or empty cancel is shown as a warning. A robot that was still planning and had not moved is named in `planning`. Goals that the stop ended are `canceled`, not `failed`.

## Retries

- The manager does **not** retry a goal that started and failed. The retry happens inside the robot (its ladder or its tree), not in the manager.
- A goal that did not start (`busy`) goes back to `ready` and gets a new `attempt` number when it is released again.
- A resend of the same key is the robot's `duplicate` rule, not a second run.
- The person can make a new request after a failure. It is a new plan.

## What the manager does NOT do

From `docs/SPEC.md` section 8 ("What is NOT in the demo") and the rules in `CLAUDE.md`:

- No automatic **reassignment** of a goal that started.
- No **joint goals** (two robots on one goal) and no hand-to-hand handover.
- No **collision avoidance** between robots. Exclusive places are the only guard.
- No **shared object memory**. Each robot has its own map and memory.
- It never **moves a robot** or puts down what a robot holds.
- It does not use coordinates and bundles no robot, site or object facts in code. These are declared data in `fleet.yaml`.
- It does not use an LLM to assign work.
- A rules allocator **beyond** feasibility, load, measured history and health is not there.

!!! warning "Honest limits"
    - Recorded runs use symbolic robots and a scripted person. They are a check of the framework, not of real motion.
    - Success is the robot's own claim (`done` and its end check), not simulator ground truth (SOURCE: `docs/SPEC.md` section 7).
    - Two simulated houses are two worlds. No object is shared between robots.
    - `liveness_s`, `max_wait_s` and the exclusive places in the demo config are ASSUMED values.
    - I did not run the manager. Every statement is from the code, the docs, and the recorded logs named above.

Back to: [Dialogue and the LLM + behaviour tree](dialogue-and-llm-bt.md).
