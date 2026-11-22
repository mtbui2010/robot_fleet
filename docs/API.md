# robot_fleet API

`python -m robot_fleet serve --config fleet.yaml --host 127.0.0.1 --port 8100`. The OpenAPI (`/openapi.json`) is the contract for the dashboard (robotapp generates TypeScript types from it). Reading never starts a plan: only `POST /fleet/requests` does. CORS allows `http(s)://localhost` and `127.0.0.1` on any port.

Plan states: `understanding | awaiting_approval | running | done | failed | stopped | refused`.
Goal states: `pending | ready | released | running | done | failed | canceled`. Robot states: `idle | busy | lost`.

| Route | Purpose |
|---|---|
| `GET /fleet/robots` | robots: id, url, real, state, active_goal (`plan:goal`), `holding` (what its last goal left in its hand, null if nothing), `est_s` (goal kind -> median measured seconds, successes only), `health` (goal kind -> `{state: neutral\|ok\|failing, failed_in_row, counted}`), manifest summary |
| `GET /fleet/history` | read only: `{source: "measured by robot_fleet", records: [{robot, kind, status, duration_s, started, code, epoch}], warnings, persisted}`; the numbers behind `est_s` / `health` (docs/SPEC.md section 4b) |
| `POST /fleet/requests` | `{text, lang?}` -> `{plan_id, state}`; understanding runs in the background |
| `GET /fleet/plans`, `GET /fleet/plans/{id}` | plan view (404 if unknown) |
| `POST /fleet/plans/{id}/approve` | `{operator}`; 409 unless `awaiting_approval` |
| `POST /fleet/plans/{id}/answer` | `{text}`; relayed to the asking robot on its understanding socket (`{"text": ...}`), or, with `policy.relay_run_questions`, to the robot whose question during a running goal waits (oldest first), else stored; the `answer` event says `relayed` |
| `POST /fleet/plans/{id}/reject` | `{operator}`; the person says no at the read-back: plan `stopped`, goals `canceled`; 409 unless `awaiting_approval` |
| `POST /fleet/stop` | stop-all: cancel on every robot in parallel (5 s each); plans `stopped` |
| `POST /fleet/locks/{resource}/release` | operator frees a lock held by a lost robot's goal (404 if none) |
| `GET /fleet/config` | the declared fleet: robots (id, url, real), places, exclusive, policy, `persisted` |
| `PUT /fleet/robots/{id}` | `{url, real, places?}` add or replace a robot; `real` is required (422 without it) |
| `DELETE /fleet/robots/{id}` | remove a robot; 404 unknown; 409 while a goal runs on it or its goals hold locks |
| `WS /ws/fleet` | read-only event stream |

## Examples
```
POST /fleet/requests   {"text": "put the cup on the table", "lang": "en"}
-> {"plan_id": "p1", "state": "understanding"}

GET /fleet/plans/p1
-> {"plan_id": "p1", "text": "...", "state": "awaiting_approval", "approved_by": null,
    "goals": [{"goal_id": "g1", "goal": {"type": "on", "object": "cup", "from": "x@r", "to": "table@room"},
               "after": [], "robot": "a", "state": "ready", "outcome": null, "choice": null}],
    "questions": [], "warnings": []}
   (robot is the preview before approval, the real robot afterwards; `choice` is set once a robot has the goal:
    {mode: first_idle|earliest_finish|within_margin|waited_out, why: "earliest finish 62 s vs 95 s", est_s, other_s, avoided: [robot ids], last_resort})

POST /fleet/plans/p1/approve   {"operator": "keti"}      -> the plan view, state "running"
                                                          -> 409 {"detail": "plan p1 is running, not awaiting approval"}

POST /fleet/stop
-> {"results": [{"robot": "a", "ok": true, "cancelled": ["g1"], "errors": {}, "warning": ""},
                {"robot": "b", "ok": true, "cancelled": [], "errors": {}, "warning": "b: nothing was cancelled while a goal was running there"}],
    "warnings": ["b: nothing was cancelled while a goal was running there"]}

POST /fleet/locks/living_table/release  -> {"resource": "living_table", "goal_id": "p1:g1"}
```
A goal's outcome: `{started, status: success|failed|aborted, code, msg, run_id, duration_s}`; `code` is the robot's failure code or `lost` (robot unreachable / stream ended without `done`), `busy` / `refused`.

## Editing the fleet (runtime)
```
GET /fleet/config
-> {"robots": [{"id": "a", "url": "http://127.0.0.1:8001", "real": false}],
    "places": {"living_table": {"a": "table@living room"}},      # logical place -> robot id -> that robot's ENV key
    "exclusive": ["living_table"],
    "policy": {"on_fail": "continue_independent", "approval": "required", "understand_with": "first_idle",
               "liveness_s": 10.0, "order_words": [], "sticky_chains": true,
               "assign": "first_idle", "est_window": 5, "wait_margin_s": 0.0, "max_wait_s": 120.0,
               "avoid_failing": false, "health_k": 2, "history_path": null},
    "persisted": true}                       # true: edits are written back to the yaml the manager started with

PUT /fleet/robots/b   {"url": "http://127.0.0.1:8002", "real": false, "places": {"living_table": "desk@living room"}}
-> the robot view of GET /fleet/robots plus "persisted":
   {"id": "b", "url": "...", "real": false, "state": "idle|lost", "active_goal": null, "manifest": {...} | null, "persisted": true}

DELETE /fleet/robots/b
-> {"id": "b", "persisted": true, "warnings": []}
-> 409 {"detail": "robot b cannot be removed now: goal p1:g1 is running on it; goal p1:g1 holds the locks ['living_table']"}
```
- `real` has no default: a body without it is 422. A real robot while `policy.approval` is `auto` is 422 (the config's own rule).
- `places`: this robot's ENV key per logical place. Given: it replaces ALL this robot's keys (a place not named loses the key, a new logical place is created). Omitted: an existing robot keeps its keys. An empty key is 422.
- An edit with the same url keeps the connection; a new url builds a new one and is 409 while the robot has a goal RUNNING/RELEASED or holds locks.
- Delete removes the robot's keys from `places` but keeps the logical places (and `exclusive`). If `policy.understand_with` named it, it becomes `first_idle` and `warnings` says so. Plans already stored keep their goals' `robot` (history); a goal that has started is never reassigned.
- Write-back: temp file in the same folder, then rename; `source` and `assumed` are kept; comments of the yaml are not. If the write fails (500) nothing is applied. Without a path (`create_app(orch)` with no `config_path`) the change lives in memory and `persisted` is false.
- Every change refreshes the manifests (a new robot can take a READY goal at once) and publishes `{"event": "robots_changed", "change": "added|edited|deleted", "id", "robots": [robot views]}`.

## WebSocket events (`/ws/fleet`)
First message `{"event": "hello", "robots": [...]}`, then one JSON per change:
`{"event": "plan_state", "plan_id", "state"}`, `{"event": "goal_state", "plan_id", "goal_id", "robot", "state", "outcome", "choice"}`, `{"event": "robot_state", "robot", "state", "plan_id", "goal_id"}`, `{"event": "stop", "robots", "planning", "warnings", "results"}`; also `approved`, `rejected` (`{plan_id, operator}`), `question` (`{plan_id, robot, text}`; a question during a goal, with `policy.relay_run_questions`, also has `goal_id`), `answer` (`{plan_id, robot, relayed}`), `lock_held`, `lock_released`, `robots_changed` (see "Editing the fleet"). Anything the client sends is ignored.

## The fleet's voice (`say` events)
```
{"event": "say", "speaker": "fleet", "plan_id": "p1", "kind": "readback", "lang": "en",
 "text": "I plan to put the cup on the table in the hall on robot a and put the book on the shelf in the hall on robot b in parallel. Robot b is a real robot and will move for real. Shall I start?"}
{"event": "say", "speaker": "fleet", "plan_id": "p1", "kind": "question", "text": "Robot a asks: Which fruit?"}
{"event": "say", "speaker": "a",     "plan_id": "p1", "kind": "robot_failure", "text": "Robot a reports a problem: I dropped it"}   (only with policy.robot_voice failures | all)
```
Decision: ONE voice, the fleet. Two robots talking in one room overlap, so a robot's own lines are not forwarded by default (`policy.robot_voice: off | failures | all`, default `off`); a forwarded line is always labelled with its robot id (`speaker` and the text). `policy.fleet_voice: false` publishes no `say`. `kind`: `request question answer_relayed answer_dropped readback approved rejected refused goal_started goal_chosen robot_unreliable goal_done goal_failed goal_stopped plan_done plan_failed plan_stopped robot_holding robot_holding_alone stop stop_cancelled stop_idle stop_planning stop_warning robot_line robot_failure`. Details: docs/SPEC.md section 6b, docs/dialogue.md.

## Notes
- Lock holders are `plan_id:goal_id` (goal ids repeat across plans).
- A lost robot's goal fails with code `lost`; its locks stay held until `POST /fleet/locks/{resource}/release`.
- With `approval: auto` and every robot `real: false`, a plan starts without the approve call; otherwise approval is always required.
