# HTTP and WebSocket API

SOURCE: `docs/API.md` and `docs/SPEC.md` section 6. The OpenAPI document at `/openapi.json` of a running manager is the contract for the dashboard. It was not read for this page.

Reading never starts a plan. Only `POST /fleet/requests` does.

## States

| Thing | States |
|---|---|
| Plan | `understanding`, `awaiting_approval`, `running`, `done`, `failed`, `stopped`, `refused` |
| Goal | `pending`, `ready`, `released`, `running`, `done`, `failed`, `canceled` |
| Robot | `idle`, `busy`, `lost` |

## Routes

| Route | Purpose |
|---|---|
| `GET /fleet/robots` | Each robot: id, url, real, state, active goal, what it holds, `est_s`, `health`, manifest summary. |
| `GET /fleet/history` | Read only. The measured records behind `est_s` and `health`. |
| `POST /fleet/requests` | Body `{text, lang?}`. Returns `{plan_id, state}`. Understanding runs in the background. |
| `GET /fleet/plans`, `GET /fleet/plans/{id}` | Plan view. 404 if unknown. |
| `POST /fleet/plans/{id}/approve` | Body `{operator}`. 409 unless `awaiting_approval`. |
| `POST /fleet/plans/{id}/reject` | Body `{operator}`. The plan is `stopped`. 409 unless `awaiting_approval`. |
| `POST /fleet/plans/{id}/answer` | Body `{text}`. Goes to the robot that asked. |
| `POST /fleet/stop` | Cancel on every robot in parallel (5 s each). Plans become `stopped`. |
| `POST /fleet/locks/{resource}/release` | The operator frees a lock held by a lost robot's goal. 404 if none. |
| `GET /fleet/config` | The declared fleet and `persisted`. |
| `PUT /fleet/robots/{id}` | Body `{url, real, places?}`. Adds or replaces a robot. `real` is required (422 without it). |
| `DELETE /fleet/robots/{id}` | Removes a robot. 409 while a goal runs on it or it holds locks. |
| `WS /ws/fleet` | Read-only event stream. |

## Example

```
POST /fleet/requests   {"text": "put the cup on the table", "lang": "en"}
-> {"plan_id": "p1", "state": "understanding"}

POST /fleet/plans/p1/approve   {"operator": "keti"}
-> the plan view, state "running"
-> 409 {"detail": "plan p1 is running, not awaiting approval"}   (when called again)
```

SOURCE: `docs/API.md`. These answers are copied from the doc, not recorded from a run.

## A goal's outcome

`{started, status, code, msg, run_id, duration_s}`. `status` is `success`, `failed` or `aborted`. `code` is the robot's failure code, or `lost`, `busy` or `refused`.

## WebSocket events on /ws/fleet

First message: `{"event": "hello", "robots": [...]}`. Then one JSON per change.

| Event | Fields |
|---|---|
| `plan_state` | `plan_id`, `state` |
| `goal_state` | `plan_id`, `goal_id`, `robot`, `state`, `outcome`, `choice` |
| `robot_state` | `robot`, `state`, `plan_id`, `goal_id` |
| `stop` | `robots`, `planning`, `warnings`, `results` |
| `approved`, `rejected` | `plan_id`, `operator` |
| `question`, `answer` | `plan_id`, `robot`, `text` or `relayed` |
| `lock_held`, `lock_released` | the resource and holder |
| `robots_changed` | `change` (`added`, `edited`, `deleted`), `id`, `robots` |
| `say` | the fleet's voice, see below |

Anything the client sends on this socket is ignored.

## The fleet's voice

One voice speaks for the fleet. Two robots that talk in one room overlap, so a robot's own lines are not forwarded unless `policy.robot_voice` says so.

```json
{"event": "say", "speaker": "fleet", "plan_id": "p1", "kind": "readback", "lang": "en",
 "text": "I plan to put the cup on the table ... Shall I start?"}
```

Wording comes from `voice_packs/<lang>.json`. The dialogue itself is explained in [Dialogue and the LLM + behaviour tree](../concepts/dialogue-and-llm-bt.md).

## Editing rules

- `real` has no default in a `PUT`. A real robot with `approval: auto` is 422.
- `places` in a `PUT` replaces all keys of that robot. If you leave it out, the robot keeps its keys.
- The same url keeps the connection. A new url on a busy robot is 409.
- A write-back goes to a temp file, then a rename. If it fails (500), nothing is applied.
- Without a config path the change lives in memory and `persisted` is false.

## The other side: what the manager calls on a robot

See [Generality](../concepts/generality.md#what-a-robot-must-offer-the-seams) and `docs/fleet_seams.md` in robot_agent: `GET /robot/manifest`, `WS /ws/agent`, `POST /agent/cancel`, `GET /runs`, `WS /ws/events`.
