# Conversation with the fleet (demo, for a video)

A person gives work; the fleet asks back, reads the plan back, asks for approval, reports progress and the result. Everything the fleet says is a `say` event (docs/API.md); the manager decides with rules, no LLM.

## The flow
1. `POST /fleet/requests` -> `say request` ("Understood: ... I am working out a plan.").
2. The understanding robot may ask: `question` event and `say question` ("Robot a asks: Which fruit?"). The person answers with `POST /fleet/plans/{id}/answer {text}`; `HttpSpoke.answer` sends `{"text": ...}` on the robot's understanding socket (the same way robotapp's chat answers a robot's question: an event into the run); `say answer_relayed`. No answer within `answer_timeout` (120 s) ends the understanding: the plan is `refused` (`unanswered`).
3. The robot's own read-back ("Is that right?") is ignored; the fleet reads its plan back: `say readback` ("I plan to A on robot x and B on robot y in parallel, then C on robot x. Robot y is a real robot and will move for real. Shall I start?").
4. `POST .../approve` -> `say approved`; or `POST .../reject` (the person says no) -> `say rejected`, and the person asks again (a new plan).
5. `say goal_started` / `goal_done` / `goal_failed` (each with the robot id), then `plan_done` / `plan_failed`. A failed goal that leaves its robot holding something adds `robot_holding` (once); the scheduler gives new work to a robot that holds nothing first. With `policy.assign: earliest_finish` a goal that starts on a robot chosen by measured time adds `goal_chosen` ("Robot b takes it: it should finish first (about 60 s)."); with `policy.avoid_failing: true` a robot that failed its last 2 goals of that kind is given such goals last and the fleet says `robot_unreliable` once ("Robot b failed its last 2 on goals, so I give it such goals last."). Both lines are English pack data (`voice_packs/<lang>.json`; a language without them speaks English) and are not said under the default policy.
6. `POST /fleet/stop` -> `say stop` and which robots stopped, a line for a robot that was still planning (`stop_planning`), a warning line for every failed cancel, then `goal_stopped` for each goal that was running and `plan_stopped` (finished / failed / stopped / not started).

## One voice
Only the fleet speaks. A robot's own `say` lines are not forwarded (`policy.robot_voice: off`); `failures` forwards a robot's failure line and `all` every line, always labelled with the robot id. Reason: two robots talking in one room overlap. Wording: `robot_fleet/voice_packs/<lang>.json` (source-labelled data; add `ko.json` for another language, missing keys fall back to English). Off: `policy.fleet_voice: false`.

## The scripted person: `demos/dialogue.py`
```
python demos/dialogue.py --config demos/fleet.sim_two_humble.yaml [--only clear_two_goals,ambiguous_fruit,change_mind_and_stop] [--out-dir demos/results]
```
Plays `demos/dialogues.json` (a person simulation: every user line is in the file) against an in-process manager (same construction as `run_demo.py`; `approval: required` is forced in memory). A turn: `{do: request|answer|approve|reject|stop, say, wait?: question|awaiting_approval|running|goal_running|done, delay_s?, timeout_s?, optional?}`. A wait that can no longer come true (the plan was refused) ends the script, stops every robot and records `ended: "aborted: ..."`; an `optional` turn (the robot may not ask) is skipped and the timeline says so.

Scenarios: `clear_two_goals` (two independent goals, read-back, "yes, go ahead", progress, done), `ambiguous_fruit` (the robot asks which one, the person answers, then approves), `change_mind_and_stop` ("no, only the first one" at the read-back, a new request, approval, then "stop everything" mid-run: the stop result is spoken).

Output `demos/results/dialogue_<name>.json`:
```
{"name", "description", "ended": "terminal" | "aborted: ...",
 "timeline": [{"t_s": 0.0, "who": "user"|"fleet"|<robot id>|"system", "text", "plan_id", "kind"}],   # in order of happening
 "states":   [{"t_s", "event": "plan_state"|"goal_state"|"robot_state"|"approved"|"rejected"|"question"|"answer"|"stop"|"lock_held", ...}],
 "plans":    [plan views at the end]}
```
`t_s` is seconds since the manager was built (monotonic). Tests: `tests/test_dialogue.py` (FakeSpoke, one robot asks one question). Not run on real or simulated robots yet.

A robot question that comes after the goals (clarify `kind: where_source`) is relayed as a question; only a clarify with `kind: confirm` (or without a kind) after the goals is the robot's read-back and is ignored. Symbolic-robot cases: `demos/symbolic_setup.md`.

A robot question DURING a goal (not while understanding) is relayed only with `policy.relay_run_questions: true` (docs/SPEC.md section 2): the same `question` event and `say question` line, the same answer endpoint. The scripted person of `demos/dialogue.py` waits for it with `wait: question` only before the plan runs (its `hopeless` rule stops at `running`); a driver that talks to a running manager over HTTP (pex_case `pexcase/person.py`) may wait for it at any time.
