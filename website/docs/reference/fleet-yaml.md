# fleet.yaml

The one file that declares the fleet. SOURCE: `robot_fleet/config.py` (pydantic models) and `docs/SPEC.md` section 2. Errors name the field.

## Label rule

A file with content must have a `source` string, or `assumed: true`. A file with neither is refused. An empty file (or one with only comments) is valid: a fleet with no robots, and `robots` may be left out of a labelled file (`robot_fleet/config.py:121`). When the manager writes the file back after a runtime edit, it keeps these two keys. It does not keep YAML comments.

## Example

This is the shape from `docs/SPEC.md`, with its values.

```yaml
source: "owner, 2026-11-21"
robots:
  - id: a
    url: http://127.0.0.1:8001
    real: false
  - id: b
    url: http://127.0.0.1:8002
    real: false
places:
  living_table: {a: "table@living room", b: "table@living room"}
  kitchen_counter: {a: "counter@kitchen", b: "counter@kitchen"}
exclusive: [living_table]
policy:
  on_fail: continue_independent
  approval: required
  understand_with: first_idle
```

## Top-level keys

| Key | Type and default | Meaning |
|---|---|---|
| `source` | string | Where the file's facts come from. |
| `assumed` | bool, `false` | Set `true` instead of `source` when the facts are guesses. |
| `robots` | list, required | Each entry: `id` (`[a-z0-9_]+`, unique), `url`, `real` (default **true**). |
| `places` | map, `{}` | logical place to `{robot id: that robot's own place key}`. |
| `exclusive` | list, `[]` | Logical places that one robot at a time may use. Each must be in `places`. |
| `per_robot_objects` | list, `[]` | Object names that exist once per robot. Case-insensitive. Wildcards such as `*pex*` are allowed. |
| `policy` | map | See below. |

## policy keys

| Key | Values and default | Meaning |
|---|---|---|
| `on_fail` | `continue_independent` (default) or `stop_all` | What happens to independent goals when one fails. Dependents of a failed goal are canceled. |
| `approval` | `required` (default) or `auto` | `auto` is refused while any robot is real. |
| `understand_with` | `first_idle` (default) or a robot id | Which robot reads a request. An unknown id is refused. |
| `liveness_s` | `10.0` | Seconds before an unreachable robot is `lost`. ASSUMED. |
| `order_words` | `[]` | Words in a request that mean "in this order". Empty: only shared objects and places order goals. |
| `sticky_chains` | `true` | A goal on an object that an earlier goal used runs on the same robot. Needed when robot worlds are separate. |
| `fleet_voice` | `true` | `false` publishes no `say` events. |
| `robot_voice` | `off` (default), `failures`, `all` | Which of a robot's own lines are forwarded, always labelled with the robot id. |
| `assign` | `first_idle` (default) or `earliest_finish` | How a ready goal gets a robot. |
| `est_window` | `5` | Number of recent measured successful durations used for an estimate. |
| `wait_margin_s` | `0.0` | A goal waits for a busy, better robot only if the idle one would be later by more than this. |
| `max_wait_s` | `120.0` | Cap of that wait. ASSUMED. |
| `avoid_failing` | `false` | `true`: a robot whose last `health_k` counted outcomes of a goal kind all failed gets that kind last. |
| `health_k` | `2` | The number K above. |
| `history_path` | `null` | A JSON file for measured history. `null`: memory only. |
| `relay_run_questions` | `false` | `true`: a robot's question during a running goal goes to the person. |

Defaults are the values in `config.py` of this checkout. The choice rules behind `assign`, `avoid_failing` and the waits are in [Assigning work, conflicts and failures](../concepts/assigning-work.md).

## Rules the loader enforces

- Robot ids are unique and match `[a-z0-9_]+`.
- `approval: auto` with any `real` robot is an error.
- `understand_with` must be `first_idle` or a known robot id.
- Every name in `exclusive` must be in `places`.
- A robot that does not say `real` is real.

## Related files

| File | Role |
|---|---|
| `demos/fleet.symbolic.yaml` | Two symbolic home robots, 16 logical places, 4 exclusive. |
| `demos/fleet.sim.yaml` | Two simulated kcare robots, 11 logical places, 4 exclusive. |
| `robot_fleet/voice_packs/en.json` | Sentence templates. Add `ko.json` and so on for other languages. |
| `robot_fleet/compat/needs_v1.json` | Goal needs for robots that report no `goal_kinds`. |
