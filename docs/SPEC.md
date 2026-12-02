# robot_fleet: design and contracts (demo, v0.1)

Status: DEMO. Decided by the owner (2026-11-21): two-tier design A (the manager decides WHO and WHEN with rules, no LLM; each robot decides HOW with its own planner and recovery), typed goals as the unit of dispatch, one robot understands the request and returns the goal list, no automatic reassignment of a started goal, stop in place, separate object memory per robot, `robot_fleet` imports only `robot_agent.contract`, robotapp rule 1 is extended to this API. Research and red-team notes: `docs/proposals/multi_robot_orchestration.md` in robot_agent (uncommitted there).

## 1. Picture
```
 operator / dashboard (robotapp)
          |  REST + WS  (this repo: robot_fleet.api)
   +------v-------+   per robot: HTTP + WebSocket of robot_agent (the "spoke")
   | fleet manager|-----------------------+------------------------+
   +--------------+                       |                        |
   registry, goal graph, scheduler,   Robot A (kcare_robot)   Robot B (kcare_robot)
   locks, approval, stop-all          own ENV/map/memory       own ENV/map/memory
```
Two robots of the same skills, same real space, DIFFERENT maps: the manager never uses coordinates; it uses logical place names mapped to each robot's own ENV key.

## 2. Data: `fleet.yaml` (declared, labelled)

An empty file is valid: a fleet with no robots (labelled `assumed`); robots are then added at runtime (section 6) and written back into the file.

```yaml
source: "owner, 2026-11-21"          # or: assumed: true      (no label: the file is refused)
robots:
  - id: a                             # unique, [a-z0-9_]+
    url: http://127.0.0.1:8001        # the robot_agent HTTP base of that robot
    real: false                       # default TRUE when absent
  - id: b
    url: http://127.0.0.1:8002
    real: false
places:                               # logical place -> each robot's own ENV key (may differ)
  living_table: {a: "table@living room", b: "table@living room"}
  kitchen_counter: {a: "counter@kitchen", b: "counter@kitchen"}
exclusive: [living_table]             # logical places only one robot may use at a time
policy:
  on_fail: continue_independent       # | stop_all
  approval: required                  # required | auto  (auto only allowed when every robot has real: false)
  understand_with: first_idle         # | <robot id>
  assign: first_idle                  # | earliest_finish   (section 4b; default = the rule before measured history)
  avoid_failing: false                # true: a robot whose last health_k outcomes of a goal kind all failed gets that kind last
  history_path: null                  # a JSON file for the measured history (section 4b); null = memory only
```
Other policy keys (all optional, defaults in section 4b): `est_window: 5`, `health_k: 2`, `wait_margin_s: 0.0`, `max_wait_s: 120.0` (ASSUMED).
Two more keys, both opt-in (2026-11-22, for a robot whose work is the same object type in separate places):
- top-level `per_robot_objects: [<object name>, ...]` (default `[]`): an object that exists once PER ROBOT (each robot works its own copy). `graph.footprint` gives such an object no shared footprint (compared case-insensitively; an entry may use fnmatch wildcards such as `*pex*`), so two goals on it are neither ordered after each other nor tied to one robot by `sticky_chains`; the places still order goals (one exclusive wall, one robot). With `[]` every object name is one shared object, as before.
- `policy.relay_run_questions: false` (default): when true, a robot's question WHILE it runs a goal (a `clarify`, or a `listen` request, on the goal's socket) is published as a `question` event (with `goal_id`; the fleet's voice says it), and `POST /fleet/plans/{id}/answer` sends the answer back on that goal's socket (`HttpSpoke.answer_run`, `{"text": ...}`; the `answer` event says `relayed`). An unanswered question ends the goal as failed `unanswered` after `answer_timeout` (120 s), as for a question while understanding. Several robots asking: the oldest question gets the next answer. A robot that says one question twice (clarify, then listen) is relayed once. Off: such questions are not seen by the manager, as before.
Loader: `robot_fleet.config.load(path) -> FleetConfig` (pydantic), validation errors name the field. `real` default true. `approval: auto` with any real robot is refused.

## 3. Core models (`robot_fleet/models.py`: already written, do not change a field name without telling the owner)
`Goal`, `GoalNode`, `Plan`, `Outcome`, `PlanState`, `GoalState`, `Release`. Goals are robot_agent's typed goals: `{type, object, from, to, ...}`; each gets a stable `goal_id` (`g1`, `g2`...).
`Choice` (`mode`, `why`, `est_s`, `other_s`, `avoided`, `last_resort`) says why a robot got a goal; `GoalNode.choice` and `Release.choice` / `Release.why` carry it, `GoalNode.waiting_since` is when the goal first waited for a better robot (section 4b).
`Outcome` also carries two facts read from the goal's run events by `worldnote.WorldNote` (the orchestrator reads the events of every spoke the same way): `holding` (the last `world.holding` the robot reported, None when it holds nothing or the events carried no world) and `moved` (a `step_start` was seen: False means the robot only planned). `Release.warning` is set when the chosen robot still holds an object (section 4).

## 4. Pure logic (no IO, no clock): `robot_fleet/graph.py`, `scheduler.py`, `locks.py`
- `footprint(goal, cfg) -> Footprint`: the logical resources a goal uses: `objects` (the object name), `places` (logical names of from/to found by reverse lookup in `cfg.places` for every robot; a place not in `cfg.places` is robot-private and conflicts with nothing), `containers` (an `in`/`open`/`close` target counts as a place).
- `build_graph(goals, cfg, order_hints) -> dict[goal_id, set[goal_id]]` (`after` edges). Rule (conservative): goal j after goal i (i earlier in the list) when they share an object, or a place/container footprint, or `order_hints` says i precedes j. Otherwise independent. Order hints come from the understood goal list order ONLY when the request text contains an ordering word given in `cfg.order_words` (default empty: then ONLY resource sharing orders goals). A cycle is an error.
- `Scheduler`: state machine over `Plan`: `ready()` goals = pending goals whose `after` are all `done`; `assign(goal, idle_robots)` picks the robot (feasibility: the robot's `plan_actions` cover `goals.missing_actions` rule; the goal's places exist in that robot's map: every logical place the goal uses maps to a key for that robot; then tie-break by fewest assigned goals, then robot id); `on_outcome(goal_id, Outcome)`; failure policy: failed goal -> its transitive dependents `canceled`; independent goals continue (`on_fail: continue_independent`) or all pending are `canceled` (`stop_all`); a goal in state `running` or `failed` is NEVER reassigned; the robot choice prefers a robot that holds nothing: the manager remembers per robot what its last goal's last event world says it still holds (`Orchestrator._holding`; shown as `holding` in `GET /fleet/robots`; cleared when a later goal of that robot ends with an empty hand; events without a `world` leave it unchanged), `next_releases(..., holding)` picks a holding robot only when no other feasible robot is free, and then the `Release` and `plan.warnings` carry "gN: robot x still holds <object> ...". The manager never puts the object down by itself (it never moves a robot); a goal still `released` but never started (robot refused: `busy`) may be assigned again.
- Assignment by MEASURED history (`assign.py`, `history.py`, `assign_feed.py`; section 4b): robot health and earliest finish. Both are opt-in; the defaults keep the rule above.
- `LockTable`: exclusive logical places, held per goal from release to done/failed/canceled; `try_acquire(goal_id, resources)` all-or-nothing in a fixed order (sorted names) so two robots cannot deadlock; `release(goal_id)`; a lock held by a goal whose robot is `lost` (no heartbeat) is NOT released by time: only `operator_release(resource)` frees it. No clock in this class: the caller passes nothing time-based.
Pure functions are unit-tested with plain data.

## 4b. Measured assignment (owner decision 2026-11-22): history, robot health, earliest finish
Every number comes from MEASURED outcomes of this manager; with no data the old rule (`first_idle`: fewest goals, then id) applies. The scheduler stays pure: the orchestrator passes `now`, the running goals' start epochs and the history snapshot as `assign.Facts` (`next_releases(..., holding, facts)`; `facts` is None unless the policy uses measured numbers).

`history.py` (`History`): records every finished goal `{robot, kind (goal type), status, duration_s, started, code, epoch}` (epoch = wall time, passed in), keeps the last records per (robot, kind) (at least 20), and when `policy.history_path` is set writes them atomically to that JSON file (`{"source": "measured by robot_fleet", "records": [...]}`) and loads it at start. A corrupt or wrong-shaped file is moved to `<path>.corrupt`, ignored, and a warning is kept (`GET /fleet/history` `warnings`, log). Pure queries: `median_duration(robot, kind, n)` (median of the last n SUCCESSFUL durations; None when there is none), `recent_failures(robot, kind, k)`. A goal ended by the operator's stop is not recorded.

Order of decisions for a READY goal (each step filters or orders before the next): feasibility, sticky chain, locks, tiers, then the policy.
1. Feasible free robots (sticky chain: only the robot that holds the object's state).
2. Tiers: a robot that still holds something is chosen last (existing rule); then, with `avoid_failing: true`, a robot whose last `health_k` (default 2) COUNTED outcomes of this goal kind all failed is chosen last (only when no other feasible free robot). Counted = `started` and (`success`, or `failed` with a code other than `lost`). A refusal (`busy`/`refused`), a user stop / `aborted` and `lost` neither count nor clear. A later success clears it; fewer than K counted outcomes is neutral. When the failing robot is chosen anyway: `Release.warning` ("gN: robot x failed its last 2 on goals and no other feasible robot was free", copied into `plan.warnings`) and the voice line `robot_unreliable` (once per plan, robot and kind). When a failing robot is passed over, the reason says "avoided x: failed last 2 on-goals" and the same voice line is said.
3. Inside the best tier, `assign: first_idle` (default) or `assign: earliest_finish`. For every feasible robot of the tier (idle ones, and busy ones running a goal this manager started): finish = busy_until + est(robot, kind); est = median of the last `est_window` (5) measured successful durations of that robot for that kind; busy_until = now when idle, else max(now, start of its running goal + est(robot, that goal's kind)), plus the time of the goals that already wait behind that robot in the same round (without this every goal would wait for the fastest robot and the others would never work). A feasible robot with NO estimate (for the kind, or for its running goal) means `first_idle` for this goal: never a guess. The robot with the smallest finish gets the goal; if it is busy, the goal WAITS (stays READY) only while the idle robot would finish later by MORE than `wait_margin_s`. `wait_margin_s` defaults to 0.0: the comparison uses only measured numbers, an invented margin would steer the choice by a guess; raise it to ignore small, noisy gains. A goal waits at most `max_wait_s` (default 120 s, ASSUMED by the owner, not measured) and then goes to the idle robot (`mode: waited_out`).
The reason is in `Release.why` / `Choice.why` and in the plan view (`choice`): "first idle", "earliest finish 62 s vs 95 s" (seconds from now), "waiting for b: it should finish 12 s sooner", "first idle: waited 120 s for b (max_wait_s)", "...; avoided b: failed last 2 on-goals". The fleet says it when the goal starts: `goal_chosen` ("Robot b takes it: it should finish first (about 60 s)."), only for an earliest-finish choice. `GET /fleet/robots` shows per robot `est_s` (goal kind -> median seconds) and `health` (goal kind -> `{state: neutral|ok|failing, failed_in_row, counted}`); `GET /fleet/history` shows the records.

Offline evidence (`tests/test_assign_sim.py`; FAKE latencies, not real robots; makespan of 6 independent goals after a warm-up plan that filled the history; `python tests/test_assign_sim.py` prints the table):
| robots (seconds per goal) | first_idle | earliest_finish |
|---|---|---|
| a 10, b 10 | 30 | 30 |
| a 10, b 20 (one 2x slower) | 40 | 40 |
| a 10, b 30 (3x slower) | 60 | 50 |
| a 10, b 20, c 40 | 40 | 40 |
| FakeSpoke a 0.1 s, b 0.3 s (real asyncio time) | 0.60 s (a 4, b 2) | 0.51 s (a 5, b 1) |

The gain appears when a robot is slow enough that giving it a goal ends the plan later than leaving it idle; at 2x, plain first_idle was already optimal for 6 goals. With an empty history both policies choose identically (tested). Not measured on real robots.

## 5. The spoke (`robot_fleet/spoke.py`): what the manager calls on a robot
Protocol `Spoke` (typing.Protocol, in `ports.py`; async):
- `manifest() -> RobotInfo` : `GET {url}/robot/manifest` -> `{robot, version, plan_actions: [..], capabilities: {..}, places: [ENV keys], site}`.
- `understand(text, lang) -> list[Goal]` : opens `WS {url}/ws/agent`, first message `{"prompt": text, "lang": lang, "options": {"goals_only": "1", "confirm_task": ...}}`; reads events until `done`; the goals are in the `understand` event (`goals`) and the `done` has `status: "understood"`. The robot may ASK the person (clarify events): the manager relays them to the operator (a `question` event on the hub, `POST .../answer`). The answer goes back on the SAME socket as `{"text": "<answer>"}` (robot_agent `api/agent.py` `_watch_client`: an event into the run, which answers the pending question): `HttpSpoke.answer(text) -> bool` (False when no understanding socket is open). The socket stays open while a question waits; `answer_timeout` (default 120 s, None = no limit) ends an unanswered question as a failed `done` with code `unanswered`. The robot's own read-back (a `clarify` AFTER the `understand` event) is NOT a question and is ignored: the fleet makes its own read-back (section 6b).
- `run_goal(goal, ref) -> AsyncIterator[Event]` : opens `WS {url}/ws/agent`, first message `{"prompt": "<goal text>", "goals": [goal], "planner": "sage", "options": {"accept_goals": "1"}, "client_ref": {"plan_id","goal_id","attempt","hash"}, "busy": "refuse"}`; yields every event; the last is `done` `{status: success|failed|aborted, code?, msg?}`. Robot answers (docs/fleet_seams.md of robot_agent): `{"event":"refused","reason":"busy"|"conflict"|"stale"|"bad_ref","run_id"}` (busy -> `Outcome(started=False)`; the others are failures); `{"event":"duplicate","run_id","state"}`: a run still going keeps streaming on the same socket, a finished one is read from `GET /runs/{id}` (`state`, `outcome`); never a second run.
- `cancel() -> CancelResult` : `POST {url}/agent/cancel` -> `{ok, cancelled, errors}`; `CancelResult.warning` is set when `ok` is false OR `cancelled` is empty while a goal was running there. EXCEPT a robot whose goal is RUNNING but has not made a step yet (no `step_start`): it is still planning, there is nothing to cancel; the orchestrator clears that warning and the `stop` event lists the robot in `planning` (section 6b).
- `status() -> dict` : `GET {url}/runs` (liveness: reachable and which run is active).
- `FakeSpoke` (tests): scripted per robot: latency, outcomes per goal (success / failed with a code / hang / refuse busy), `holds` (goal_id -> object in the hand in the `done` world; None: no world in the events), `plan_time` (seconds before the first `step_start`; its cancel cancels nothing until then), records calls, never opens a socket.
Robot-side seams are built in robot_agent by another stream and documented in `robot_agent/docs/fleet_seams.md` (same field names as above): `GET /robot/manifest`, `WS /ws/agent` accepting `goals`, `client_ref`, `busy`, option `goals_only`, read-only `WS /ws/events`.

## 6. Orchestrator and API (`robot_fleet/orchestrator.py`, `robot_fleet/api.py`)
Orchestrator (asyncio, one task per released goal): for a request: pick the understanding robot (`understand_with`), get goals, build the plan (graph + assignment preview), state `awaiting_approval`; on approve: loop {scheduler.ready() x idle robots -> acquire locks -> `run_goal`}; on every `Outcome` update state, release locks, release dependents; liveness: a robot unreachable for `liveness_s` (default 10 s, ASSUMED) is `lost`: its running goal is `failed(code=lost)`, never reassigned; `stop_all()`: `cancel()` on EVERY robot in parallel (asyncio.gather, per-robot timeout 5 s), the plan state becomes `stopped`, running goals `canceled`, result lists each robot's CancelResult with warnings; a stop ALSO closes the approval (a stopped plan cannot continue; a new request is a new plan).
REST (JSON; FastAPI; OpenAPI is the contract for robotapp):
- `GET /fleet/robots` -> robots with `id, url, real, state (idle|busy|lost), active_goal, manifest summary`.
- `POST /fleet/requests` `{text, lang?}` -> `{plan_id, state}`; understanding runs in the background; `GET /fleet/plans/{plan_id}` -> `{plan_id, text, state, goals: [{goal_id, goal, after, robot, state, outcome}], questions: [...], warnings: [...]}`.
- `POST /fleet/plans/{plan_id}/approve` (body `{operator: "..."}`; refused with 409 unless state is `awaiting_approval`; refused when `approval: auto` is not allowed).
- `POST /fleet/plans/{plan_id}/answer` `{text}` relays an answer to the robot that asked.
- `POST /fleet/stop` -> stop-all result.
- `POST /fleet/locks/{resource}/release` operator releases a lock held by a lost robot.
- `WS /ws/fleet`: every plan/goal/robot event as JSON `{event, plan_id?, goal_id?, robot?, ...}`; reading it never starts anything.
- Fleet editing at runtime (`api_edit.py`, pure part `fleet_edit.py`): `GET /fleet/config` -> `{robots: [{id, url, real}], places, exclusive, policy, persisted}`; `PUT /fleet/robots/{id}` `{url, real (required), places?}` adds or replaces a robot (422 when `real` is missing, the id/url is bad, or `approval: auto` would meet a real robot; 409 when the url of a busy robot changes); `DELETE /fleet/robots/{id}` (404 unknown; 409 while a goal is RUNNING/RELEASED on it or its goals hold locks). Every rule is a `FleetConfig` validator; the change is built as a new validated config, written back atomically when the manager has a yaml path (`persisted`), then copied in place into the live config that the scheduler, registry and orchestrator share, and `robots_changed` is published. A started goal is never reassigned; stored plans keep their history.
Reading never starts a plan: only `POST /fleet/requests` does.

## 6b. The fleet's voice (`voice.py`, `readback.py`, `narrator.py`, `voice_packs/<lang>.json`)
A refused plan lists each robot's understanding failure once and the final refusal once (`plan.warnings` has no duplicate).

DECISION (owner request 2026-11-21): ONE voice speaks for the fleet, "fleet". Reason: robots in one room that each talk overlap and the person cannot tell who says what. The manager turns its own events into short plain sentences (templates, no LLM, no robot or language fact in code: the wording is source-labelled data in `voice_packs/<lang>.json`; `lang` of the plan picks the pack, a missing pack or key falls back to English or says nothing) and publishes them as `{"event": "say", "speaker": "fleet", "text", "plan_id", "kind", "lang"}` on the hub and `/ws/fleet`. Kinds: `request`, `question` (names the robot that asked), `answer_relayed` / `answer_dropped`, `readback`, `approved`, `rejected`, `refused`, `goal_started` / `goal_done` / `goal_failed` (with the robot id and the reason), `plan_done` / `plan_failed`, `stop`, `stop_cancelled` / `stop_idle` / `stop_warning`, and
  - `goal_chosen` ("Robot b takes it: it should finish first (about 60 s).", when the goal starts, only for an earliest-finish choice) and `robot_unreliable` ("Robot b failed its last 2 on goals, so I give it such goals last.", once per plan, robot and kind, when a failing robot is passed over or chosen as the last resort; both in `voice_packs/<lang>.json`, section 4b);
  - `robot_holding` ("Robot a still holds <object> after the failure; I will give new work to another robot first.", once per plan, robot and object, after a failed goal that left the robot holding; `robot_holding_alone` without the second half when the fleet has one robot);
  - `goal_stopped` / `plan_stopped`: a goal that ended because of the operator's stop is CANCELED with its outcome (never `failed`, even when the robot's own `done aborted` arrives while the cancel call is still waiting) and is said "Stopped by the operator: robot a was working on ..."; the plan line says how many goals finished, failed, were stopped and were not started (not said for a plan dropped by `reject` or stopped before anything ran);
  - `stop_planning` ("Robot a was still planning and had not moved."): the `stop` event's `planning` list. The `stop` line is now published before the plan and goal lines of that stop.
- The read-back says which goals run in parallel on which robots, which come after which, and which robots are REAL ("Robot y is a real robot and will move for real"; a robot that does not declare `real` is real). The robots shown are an ESTIMATE that mirrors the scheduler (least loaded robot, a goal on an object of an earlier goal stays on that robot); the scheduler decides at run time.
- A robot's OWN lines (`say` / `speak` in its run events) are not forwarded: `policy.robot_voice: off` (default) | `failures` (only a failure, as a `say` with `speaker: <robot id>`) | `all`. A forwarded line always names its robot ("Robot a reports a problem: ...").
- `policy.fleet_voice: false` switches the fleet's voice off (no `say` events). A voice that raises never breaks the manager (a `voice_error` event instead).
- `Orchestrator.reject(plan_id, operator)` / `POST /fleet/plans/{id}/reject`: the person says no at the read-back; the plan is dropped (state `stopped`, goals `canceled`, nothing had moved). A changed request is a NEW request. See docs/dialogue.md.

## 7. Demo (`demos/`)
Two simulated kcare robots (kcare_sim, two containers or two houses), `fleet.yaml` for them, 10 tasks of 2 to 3 goals (parallel and sequential), run through the manager (two robots) and, for comparison, through one robot (the same manager with one robot): record per task: goals done / failed, wall time, which robot did which goal, locks waited, stop behaviour once. Results in `demos/results/`. `demos/dialogue.py` plays a scripted person against the manager and records the conversation for a video (docs/dialogue.md). Limits to state in the report: success is the robot's own claim (`done` status and its end check), not a simulator ground truth; two simulated houses are two separate worlds (no shared objects) unless the scene is shared.

## 8. What is NOT in the demo
Automatic reassignment, joint goals (two robots on one goal), hand-to-hand handover, collision avoidance between robots, a team gate in embodiplan, a dead-man timer on the robot, shared object memory, a rules allocator beyond feasibility + load.

## 9. Module signatures (the parallel streams code against these; keep them)
```python
# config.py (pydantic v2)
class RobotCfg(BaseModel): id: str; url: str; real: bool = True
class PolicyCfg(BaseModel): on_fail: Literal["continue_independent","stop_all"]="continue_independent"; approval: Literal["required","auto"]="required"; understand_with: str="first_idle"; liveness_s: float=10.0; order_words: list[str]=[]; assign: Literal["first_idle","earliest_finish"]="first_idle"; est_window: int=5; wait_margin_s: float=0.0; max_wait_s: float=120.0; avoid_failing: bool=False; health_k: int=2; history_path: str|None=None   # section 4b; sticky_chains/fleet_voice/robot_voice as in config.py; assign: Literal["first_idle","earliest_finish"]="first_idle"; est_window: int=5; wait_margin_s: float=0.0; max_wait_s: float=120.0; avoid_failing: bool=False; health_k: int=2; history_path: str|None=None   # section 4b
class FleetConfig(BaseModel): source: str|None; assumed: bool=False; robots: list[RobotCfg]; places: dict[str, dict[str,str]]={}; exclusive: list[str]=[]; policy: PolicyCfg=PolicyCfg()
    def robot_key(self, logical: str, robot_id: str) -> str|None      # the robot's ENV key of a logical place
    def logical_of(self, robot_id: str, key: str) -> str|None          # reverse lookup
def load(path) -> FleetConfig                                           # raises ConfigError (names the field); no label -> ConfigError; approval auto with a real robot -> ConfigError
# graph.py (pure)
@dataclass(frozen=True) class Footprint: objects: frozenset[str]; places: frozenset[str]   # places are LOGICAL names
def footprint(goal: Goal, cfg: FleetConfig) -> Footprint
class GraphError(Exception)
def build_plan(plan_id: str, text: str, goals: list[Goal], cfg: FleetConfig, order_hints: list[tuple[int,int]]|None=None, lang="en") -> Plan   # nodes g1..gN, after edges, state PENDING/READY for roots; raises GraphError on a cycle
# locks.py (pure)
class LockTable:
    def try_acquire(self, goal_id: str, resources: Iterable[str]) -> bool      # all-or-nothing, sorted order
    def release(self, goal_id: str) -> list[str]                                # resources freed
    def holder(self, resource: str) -> str|None
    def operator_release(self, resource: str) -> str|None                       # returns the goal id that held it
    def held_by(self, goal_id: str) -> frozenset[str]
# scheduler.py (pure)
class Scheduler:
    def __init__(self, cfg: FleetConfig)
    def refresh(self, plan: Plan) -> None                                       # PENDING -> READY when every `after` is DONE
    def next_releases(self, plan: Plan, robots: dict[str, RobotInfo], idle: set[str], locks: LockTable, holding: dict[str,str]|None=None, facts: Facts|None=None) -> list[Release]   # sets state RELEASED, node.robot, node.attempt+=1, takes the locks of the goal's exclusive logical places
    def mark_started(self, plan: Plan, goal_id: str) -> None                    # RELEASED -> RUNNING
    def on_outcome(self, plan: Plan, goal_id: str, outcome: Outcome, locks: LockTable) -> list[str]   # DONE/FAILED; frees locks; started=False -> back to READY (not RUNNING); on FAILED: dependents CANCELED (policy) -> returns the canceled ids
    def stop_all(self, plan: Plan, locks: LockTable) -> list[str]               # RUNNING/RELEASED/READY/PENDING -> CANCELED, plan STOPPED, frees locks
    def plan_state(self, plan: Plan) -> PlanState
    def feasible_robots(self, goal: Goal, robots: dict[str, RobotInfo]) -> list[str]   # plan_actions cover the goal kind (see robot_agent goals.GOAL_KINDS needs: on=Pick+Place, in=Pick+(PutIn|Place), open=Open, close=Close, go=MoveTo) and every logical place the goal uses maps to a key for that robot
# registry.py
class Registry:
    def __init__(self, cfg: FleetConfig, spokes: dict[str, Spoke] | None = None)    # None: HttpSpoke per robot
    spokes: dict[str, Spoke]
    async def refresh(self) -> dict[str, RobotInfo]                             # manifest of every robot; an unreachable robot is omitted and listed in .lost
    lost: set[str]
# talk.py: Talk (the open understanding socket + pending question); spoke.HttpSpoke.answer(text) -> bool
# voice.py / readback.py / narrator.py: section 6b
# fakes.py
class FakeSpoke:  # implements ports.Spoke, no sockets
    def __init__(self, robot_id, *, plan_actions=("MoveTo","Find","Pick","Place","PutIn","Open","Close"), places=(), outcomes: dict[str, Outcome]|None=None, latency=0.0, understand_goals: list[dict]|None=None, busy=False, hang=False)
    calls: list[tuple]      # ("run_goal", goal_id, attempt) / ("cancel",) / ("understand", text)
# orchestrator.py
class Orchestrator:
    def __init__(self, cfg, registry, scheduler, locks, sink: Sink, *, clock=time.monotonic)
    plans: dict[str, Plan]
    async def submit(self, text: str, lang: str = "en") -> str                  # plan_id; understanding in a background task
    async def approve(self, plan_id: str, operator: str) -> None                # ApprovalError unless AWAITING_APPROVAL
    async def answer(self, plan_id: str, text: str) -> None
    async def stop_all(self) -> list[CancelResult]
    async def wait(self, plan_id: str, timeout: float|None=None) -> Plan        # until a terminal state
    def robots_view(self) -> list[dict]
# api.py: def create_app(orchestrator: Orchestrator) -> FastAPI   (routes of section 6); __main__.py: `python -m robot_fleet serve --config fleet.yaml --port 8100`
```
Test runner: `/media/keti/workdir/data/homeloop_lora/venv-bench/bin/python -m pytest tests -q -p no:warnings` with `PYTHONPATH=/media/keti/workdir/remote_dir/robot_fleet:/home/keti/trung_workdir/ra_merge`.

Async tests: mark them `@pytest.mark.anyio` (the `anyio_backend` fixture in tests/conftest.py gives asyncio); do NOT use pytest-asyncio (not installed in the shared venv; do not pip-install into shared venvs).
