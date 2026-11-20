# robot_fleet API

`python -m robot_fleet serve --config fleet.yaml --host 127.0.0.1 --port 8100`. The OpenAPI (`/openapi.json`) is the contract for the dashboard (robotapp generates TypeScript types from it). Reading never starts a plan: only `POST /fleet/requests` does. CORS allows `http(s)://localhost` and `127.0.0.1` on any port.

Plan states: `understanding | awaiting_approval | running | done | failed | stopped | refused`.
Goal states: `pending | ready | released | running | done | failed | canceled`. Robot states: `idle | busy | lost`.

| Route | Purpose |
|---|---|
| `GET /fleet/robots` | robots: id, url, real, state, active_goal (`plan:goal`), manifest summary |
| `POST /fleet/requests` | `{text, lang?}` -> `{plan_id, state}`; understanding runs in the background |
| `GET /fleet/plans`, `GET /fleet/plans/{id}` | plan view (404 if unknown) |
| `POST /fleet/plans/{id}/approve` | `{operator}`; 409 unless `awaiting_approval` |
| `POST /fleet/plans/{id}/answer` | `{text}`; relayed to the asking robot if its spoke supports it, else stored |
| `POST /fleet/stop` | stop-all: cancel on every robot in parallel (5 s each); plans `stopped` |
| `POST /fleet/locks/{resource}/release` | operator frees a lock held by a lost robot's goal (404 if none) |
| `WS /ws/fleet` | read-only event stream |

## Examples
```
POST /fleet/requests   {"text": "put the cup on the table", "lang": "en"}
-> {"plan_id": "p1", "state": "understanding"}

GET /fleet/plans/p1
-> {"plan_id": "p1", "text": "...", "state": "awaiting_approval", "approved_by": null,
    "goals": [{"goal_id": "g1", "goal": {"type": "on", "object": "cup", "from": "x@r", "to": "table@room"},
               "after": [], "robot": "a", "state": "ready", "outcome": null}],
    "questions": [], "warnings": []}
   (robot is the preview before approval, the real robot afterwards)

POST /fleet/plans/p1/approve   {"operator": "keti"}      -> the plan view, state "running"
                                                          -> 409 {"detail": "plan p1 is running, not awaiting approval"}

POST /fleet/stop
-> {"results": [{"robot": "a", "ok": true, "cancelled": ["g1"], "errors": {}, "warning": ""},
                {"robot": "b", "ok": true, "cancelled": [], "errors": {}, "warning": "b: nothing was cancelled while a goal was running there"}],
    "warnings": ["b: nothing was cancelled while a goal was running there"]}

POST /fleet/locks/living_table/release  -> {"resource": "living_table", "goal_id": "p1:g1"}
```
A goal's outcome: `{started, status: success|failed|aborted, code, msg, run_id, duration_s}`; `code` is the robot's failure code or `lost` (robot unreachable / stream ended without `done`), `busy` / `refused`.

## WebSocket events (`/ws/fleet`)
First message `{"event": "hello", "robots": [...]}`, then one JSON per change:
`{"event": "plan_state", "plan_id", "state"}`, `{"event": "goal_state", "plan_id", "goal_id", "robot", "state", "outcome"}`, `{"event": "robot_state", "robot", "state", "plan_id", "goal_id"}`, `{"event": "stop", "robots", "warnings", "results"}`; also `approved`, `question`, `answer`, `lock_held`, `lock_released`. Anything the client sends is ignored.

## Notes
- Lock holders are `plan_id:goal_id` (goal ids repeat across plans).
- A lost robot's goal fails with code `lost`; its locks stay held until `POST /fleet/locks/{resource}/release`.
- With `approval: auto` and every robot `real: false`, a plan starts without the approve call; otherwise approval is always required.
