# Fleet manager on two SYMBOLIC home robots (framework check, 2026-11-21)

Purpose: check the manager (understand, read-back, approve, schedule, locks, failure, stop) on robots that need no simulator container.
The symbolic robots (repo `symbolic_robot`, domain `home`) do not move anything: every skill returns an outcome drawn from declared
probabilities over a small symbolic world and advances a SIMULATED clock. Nothing waits in real time, so a goal's wall time is the
robot's LLM planning, not the skills.

## What runs where
| | robot a | robot b |
|---|---|---|
| process | `python -m symbolic_robot run --robot home` (started with `make run`) | the same, second instance |
| port | 127.0.0.1:8011 (bound to localhost only) | 127.0.0.1:8012 |
| house (world) | `senior_flat` (default of the domain) | `senior_flat` |
| profile | `ideal` (no random failures; durations and the capacity / safety rules stay) | `ideal` |
| seed | 1 | 2 |
| robot_agent code | `/media/keti/workdir/remote_dir/fleet_sim_code/robot_agent` (commit 8002347: the fleet seams) | same |
| pid file / log / site | `symbolic_robot/run/.server-8011.pid`, `run/server-8011.log`, `run/site-8011` | `...-8012...` |
| LLM | Ollama `http://127.0.0.1:11434`, model `hl-understand-p3-s700` (the home domain's `default_model`; planner, understanding and reader) | same Ollama (shared, loaded once) |

Two servers are two SEPARATE symbolic worlds, like two houses with the same layout: an object moved in a is not moved in b. The manager's
`sticky_chains: true` keeps a chain on one object on one robot for that reason. No object is handed from one robot to the other.

Why `ideal`: `real` draws failures (hardware 1.9 % per motion call, navigation, grasp ...: `symbolic_robot/domains/home/profiles/real/skills.yaml`)
and would make a case fail at random. In `ideal` a goal fails only for a reason the world declares (case 7: the nightstand has no free spot).
`stress` was not used. Not run with `real`; a run with failures is a different experiment.

## Start / check / stop (what I ran)
```bash
cd /media/keti/workdir/remote_dir/symbolic_robot
RA=/media/keti/workdir/remote_dir/fleet_sim_code/robot_agent
make run ROBOT=home PORT=8011 SEED=1 PROFILE=ideal HOST=127.0.0.1 ROBOT_AGENT_DIR=$RA
make run ROBOT=home PORT=8012 SEED=2 PROFILE=ideal HOST=127.0.0.1 ROBOT_AGENT_DIR=$RA
# (env.local.mk points ROBOT_AGENT_DIR at the real robot's checkout: the command line overrides it)
curl -s 127.0.0.1:8011/robot/manifest | head -c 200        # the seam the fleet needs
make status PORT=8011 ; make status PORT=8012
# stop (only these two; by pid file)
make terminate PORT=8011 ; make terminate PORT=8012
```
After a (re)start the robot's LLM is not ready for about 25 s (the first understanding loads the model, longer when the GPU is busy; the first
call right after the start answered "Unknown LLM backend": retry).

World reset between cases (done by the runner, `reset_worlds`): `POST /agent/sim_command/send {"cmd":"reset"}` (objects back, robot on the dock,
robot_agent's memory FILES erased) and `PUT /agent/world {arrived: dock@living, found: null, holding: null, opened: [], on: []}`. The second call is
needed: the reset does not clear the robot_agent's in-memory belief, which leaked from one case into the next in my first pass (a robot that still
"found" the glasses never asked where they were). The first pass is kept in `results_symbolic/extra/first_pass_belief_leak/`.

## Manager config
`demos/fleet.symbolic.yaml` (two robots) and `demos/fleet.symbolic_one.yaml` (robot a only). `real: false`, `approval: auto` in the file; the
cases are played with `approval: required` in memory (the person approves: the conversation is part of the video). `places` map 16 logical
places to the ENV keys, read from `symbolic_robot/domains/home/houses/senior_flat.yaml` (the same keys `GET /robot/manifest` lists). `exclusive`
(ASSUMED, not a world fact): kitchen_counter, living_coffee_table, bedroom_nightstand, kitchen_fridge. `sticky_chains: true`.

## Cases and runner
`demos/tasks_symbolic.json` (10 cases), `demos/dialogues_symbolic.json` (scripted person for 8-10), runner `demos/run_symbolic.py`, table
`demos/summarize_symbolic.py`.
```bash
cd /media/keti/workdir/remote_dir/robot_fleet
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD:/home/keti/trung_workdir/ra_merge
PY=/media/keti/workdir/data/homeloop_lora/venv-bench/bin/python
$PY demos/run_symbolic.py --config demos/fleet.symbolic.yaml     --tag two            # all 10, two robots
$PY demos/run_symbolic.py --config demos/fleet.symbolic_one.yaml --tag one --only c01,c02,c03,c04,c05,c07   # one robot
$PY demos/summarize_symbolic.py                                                        # results_symbolic/summary.md
```
Every case is played by the dialogue driver (`demos/dialogue.py` Player/play): request, read-back, approve after 2 s, progress, done. Output
`results_symbolic/<tag>/task_NN.json`: `name, description, start_epoch (absolute, t_s = 0), timeline (user / fleet lines), states, trace, sim_log,
plans, goal_times, truth, ended, world_init, places`.
- `trace`: every robot event the spoke saw (understanding and run), reduced to `{t_s, robot, event, skill, args, status, world{arrived, holding, found, opened, on}}`, taken by wrapping each spoke's `run_goal` / `understand` in the runner (the manager is unchanged). `step_done` of the robot carries no skill name: the runner copies skill / args from the step's `step_start`.
- `sim_log`: the symbolic world's own call log per robot (skill, args, ok, code, simulated time `t_sim`, `dur`, wall time `t_wall`).
- `places`: per robot the ENV place list and the declared house layout: rooms (rect), doors, every place's `pos` (metres, the robot's approach pose) from the house file. The domain DOES declare coordinates.
- `truth`: after the case the world's own state is read; each `on` goal is checked on the robot that ran it (object at the goal's `to`). In a chain only the last goal is checked.

## Deterministic and not
Deterministic: the world (house, objects, capacities, the `ideal` profile, seeds 1 and 2), the manager's graph / scheduler / locks, what the
fleet says (templates), the skills' outcomes and simulated durations.
NOT deterministic: everything the LLM does (the understanding, the SAGE plan, whether the robot asks, wall time: GPU shared with other services,
the model partly on CPU). The same request can give a different goal list or a question in one run and not in the next (see the c09 note in the report).

## Findings of this check (details in the report; numbers in results_symbolic/summary.md)
Fixed in robot_fleet (with tests):
1. A real robot question that comes AFTER the `understand` event (`clarify` with `kind: where_source`, "I don't see the mug here. Where is it?") was taken for the robot's read-back and dropped; the manager closed the socket and nobody was asked (`orchestrator._ask_robot`). Now only `kind: confirm` (or no kind) after the goals is a read-back. Test: `tests/test_orchestrator.py::test_a_question_after_the_goals_is_relayed...`.
2. The spoken refusal started mid-word and repeated itself ("I cannot do this request. tanding failed on a: ..."): `narrator._why` now joins the distinct warnings and cuts at the end. Test: `tests/test_narrator.py::test_refusal_reason_is_whole_and_without_repeats`.
Not fixed (reported):
- The refusal reason of an unknown place came back from the robot as "It is too heavy for me to carry." (robot_agent, not the manager). The manager refused cleanly.
- `plan.warnings` of a refused plan lists the last failing robot twice (`_understand` appends the same text in the loop and again at the refusal).
- After a failed goal the robot may still hold the object (case 7, one robot): the next goal on that robot then fails too. The manager has no "put it down" step.
- A stop during the robot's LLM planning cancels nothing at skill level (the warning "cancelled nothing while a goal was running" is shown); the run ends `aborted` through the closed socket. A goal then shows `failed` (aborted) or `canceled`, depending on timing.
- The robot_agent's belief (`found`, `arrived`) survives a sim reset (see above).
Folders: `results_symbolic/two`, `one`; `extra/` holds earlier passes kept as evidence (belief leak, question dropped) and the chain that ended on the full nightstand.
