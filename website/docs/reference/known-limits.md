# Known limits

All items are written as current behaviour. Each has a source.

## Not in the demo

SOURCE: `docs/SPEC.md` section 8.

- Automatic reassignment of a goal.
- Joint goals (two robots on one goal).
- Handover from one robot's hand to another.
- Collision avoidance between robots.
- A team gate in the planner library.
- A dead-man timer on the robot, as a fleet feature.
- Shared object memory. Each robot keeps its own.
- An allocator with rules beyond feasibility and load. Measured assignment exists as an opt-in (`policy.assign`).

## Not tested on real robots

- `docs/fleet_seams.md` (robot_agent): "No real robot and no real LLM ran any of this (fake agent, scripted LLM)."
- `docs/dialogue.md`: the scripted dialogue is "Not run on real or simulated robots yet." Newer notes may exist in `demos/results*` (not checked).
- `docs/SPEC.md` section 4b: the earliest-finish table uses fake latencies. "Not measured on real robots."

## Seams

SOURCE: `docs/fleet_seams.md` (robot_agent).

- A key older than the last 50 finished runs is forgotten by the robot. The manager's journal and the run record on disk are the record then.
- If the socket that started a run closes, the robot cancels the run. A second observer's close cancels nothing. So a resend helps while the first socket is open, not after a lost connection.
- Goals and `goals_only` need `planner: "sage"` on the robot. Without it the robot runs the prompt on its default path and **executes** it. The SPEC's message list did not send `planner` at one point. Whether the current spoke code sends it for every message: not verified here. `docs/SPEC.md` section 5 shows it in the `run_goal` message.
- A question the person must answer cannot be switched off on the robot, only capped by `clarify_rounds`.

## Manager behaviour

- A lost robot's locks stay held. Only `POST /fleet/locks/{resource}/release` frees them. The manager never frees them by time.
- A failed goal is not given to another robot. A new plan or a new request is needed.
- A robot may fail a goal and still hold an object. The manager gives new work to another robot first and says so. It does not make the robot put the object down.
- Understanding questions: if nobody answers within 120 s (`answer_timeout`), the plan is `refused` (`unanswered`).
- The estimated robots in the read-back mirror the scheduler. The scheduler decides at run time. They can differ.
- `relay_run_questions` is off by default. A question during a running goal is not seen by the manager unless it is on.

## Generality limits

- Only `en.json` is in the voice packs of this checkout. Other languages fall back to English or say nothing.
- Robots must be `robot_agent` processes. See [Generality](../concepts/generality.md#what-generality-does-not-claim).
- `liveness_s` and `max_wait_s` are ASSUMED values.

## Packaging

SOURCE: `docs/CHANGELOG.md`, 2026-11-23, and `pyproject.toml`. The package data lists only `voice_packs/*.json`, so `compat/*.json` is not in it. This matters for a non-editable install. Such an install was not tried.

## Docs that were not checked

- The proposal notes named in the SPEC (`docs/proposals/multi_robot_orchestration.md` in robot_agent, "uncommitted there") were not read for this site.
- The two concept pages [Dialogue and the LLM + behaviour tree](../concepts/dialogue-and-llm-bt.md) and [Assigning work, conflicts and failures](../concepts/assigning-work.md) have their own limits.
