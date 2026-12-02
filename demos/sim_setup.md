# Simulated kcare robots for the fleet manager

## Default: the two ROS releases of kcare_sim (`demos/fleet.sim.yaml`, `make run FLEET=sim`)
Two terminals in the kcare_sim checkout, one per release (each is its own container, ROS domain and house; stop one: `make terminate ROS_DISTRO=<release>`):
| robot id | command (in kcare_sim) | container | API (URL in the preset) | ROS domain |
|---|---|---|---|---|
| `humble` | `make run ROS_DISTRO=humble` | `kcare_sim_humble` | http://127.0.0.1:8001 | 31 |
| `jazzy` | `make run ROS_DISTRO=jazzy` | `kcare_sim_jazzy` | http://127.0.0.1:8002 | 32 |

Then here: `make run FLEET=sim`. The manager runs preflight first: a robot that does not answer is a WARNING with the `start_hint` of the preset (the command above); the manager starts anyway.
The two houses are two SEPARATE worlds (as below). `make fleets` lists all presets and what each needs.

## The older pair: two HUMBLE sims (`demos/fleet.sim_two_humble.yaml`, `fleet.sim_one.yaml`)
Robot a is the `humble` robot above (8001). Robot b is a second humble house, started in kcare_sim with
`make run SIM=mujoco ROS_DISTRO=humble KCARE_SIM_CONTAINER=kcare_sim_b ROS_ID=78 PORT=8003` (8002 is jazzy's default port, so b uses 8003; the first setup of 2026-11-21 used 8002).
The tables and results below are from that setup (2026-11-21; domains 77/78 and port 8002 for B were its values then).

## What runs (2026-11-21 setup)
| | robot A | robot B |
|---|---|---|
| container | `kcare_sim_humble` (existing, not touched) | `kcare_sim_b` (new, same image `kcare-sim:humble`) |
| API (robot_agent / kcare_robot) | http://127.0.0.1:8001 | http://127.0.0.1:8002 |
| ROS_DOMAIN_ID | 77 | 78 |
| SIM_ROOT in the container | `/sim` | `/sim/inst2` (own mjcf, config, out, kcare_sim_configs; code, assets, venv by symlink) |
| ROBOT_AGENT_HOST | (hostname) `omen30L-keti` | `sim_b` |
| logs | `kcare_sim/sim/out/house/{bridge,kcare}.log` | `kcare_sim/sim/inst2/out/house/{bridge,kcare}.log` |
| object memory / world state | `kcare_sim/sim/kcare_sim_configs/common/{object_memory,world_state}.omen30L-keti.json` | `kcare_sim/sim/inst2/kcare_sim_configs/common/{...}.sim_b.json` |
| run records | `.../common/run_records/omen30L-keti`, `task_runs/omen30L-keti` | `inst2/kcare_sim_configs/common/{run_records,task_runs}/sim_b` |
| robot_agent logs | `kcare_sim/sim/data/logs/omen30L-keti` | `kcare_sim/sim/data/logs/sim_b` |

Shared on purpose: the `/sim` mount (code, assets, venvs), the data folder `/nas`, Ollama (:11434), visionserve, vlaserve.
NOT shared: ROS (domains 77/78), MuJoCo world, kcare configs, object memory, runs. **Two containers are two SEPARATE houses**: an object moved in B does not move in A, places are the same keys but different worlds. I found no way to share one scene (the bridge owns one MuJoCo world); a fleet demo therefore shows scheduling and parallel work, not hand-over of an object between robots.

## Start / check / stop
```bash
# robot A (when it is not running; do not run this if it is)
docker exec kcare_sim_humble bash -lc 'cd /sim && bash scripts/run_house.sh start'      # status | stop
# robot B
docker exec -e SIM_ROOT=/sim/inst2 -e PORT=8002 -e ROBOT_AGENT_HOST=sim_b kcare_sim_b bash -lc 'cd /sim/inst2 && bash scripts/run_house.sh start'    # status | stop
# check
curl -s localhost:8002/skills | head -c 100
curl -s -X POST localhost:8002/skill/head_state -H 'Content-Type: application/json' -d '{}'
curl -s localhost:8002/runs
curl -s -X POST localhost:8002/skill/mobile_pose -H 'Content-Type: application/json' -d '{}'   # {"pose":[x,y,rz]} in the map
```
Stop both: the two `stop` commands above (the container `kcare_sim_b` can then stay; `docker stop kcare_sim_b` is also fine). Container B is created with
`make run SIM=mujoco ROS_DISTRO=humble KCARE_SIM_CONTAINER=kcare_sim_b ROS_ID=78 PORT=8003` (the old `KCARE_SIM_ROS_DOMAIN=78 make mujoco-container ...` and `kcare_sim/docs/two_robots.md` no longer exist; this is the planned interface of kcare_sim, being implemented in parallel: since kcare_sim ros-run). kcare_sim's own default ports are 8001 for humble and 8002 for jazzy, so the second humble sim uses 8003 (the commands above with `PORT=8002` and the curl checks on :8002 are from the first setup: use 8003 for B now). `restart: unless-stopped` is set on B: it comes back with docker, the house inside does NOT (start it again).

## LLM
Site `sim_house` connection `ollama` (type llm, active): `http://127.0.0.1:11434`, model `qwen3-vl:8b-instruct`, num_ctx 8192 (`OLLAMA_NUM_CTX=8192` set by run_house.sh). Planner options (planner_d1.json) use the model `hl-understand-p3-s700` for understanding. Ollama also on 192.168.0.6:11434 (same four models: `qwen3-vl:30b-a3b-instruct`, `hl-understand-p3-s700`, `qwen3-vl:8b-instruct`, `qwen3-vl:8b`). Checked: `curl localhost:11434/api/tags` answers from inside `kcare_sim_humble` and `kcare_sim_b` (host network). End to end on B: `WS /ws/agent` prompt "go to the sofa" -> plan `move::sofa@living room` in 4 s -> executed, `done success` (26 s). Both robots share ONE Ollama: the model loads into the GPU (about 4.4 GB) on the first call and leaves after the idle time.
Note: the option `goals_only` is not honoured by this robot_agent yet (the prompt was executed, not only understood); `GET /robot/manifest` returns 404 (the robot-side seams of SPEC section 5 are not in this build).

## GPU (RTX 3090, 24.6 GB)
Before: 13.5 GB (visionserve 7.2, speaches 0.3, others). Robot B steady: +5.9 GB (19.4 GB; measured by stopping and starting B). During an LLM call +4.4 GB for Ollama (peak seen 23.8 GB, 0.7 GB free). A third sim does not fit. Do not run two LLM-heavy things while a plan is made.

## The house
ENV place keys (same in both): `sofa@living room`, `side table@living room`, `desk@study room`, `drawer@kitchen` (alias `drawer@living room`), `counter@kitchen`, `shelf@kitchen`, `dining table@kitchen`, `washer@laundry room`, `chest@bedroom`, `stool@bedroom`, `shelf@restroom`, `green cup@kitchen` (stack target), plus `home` (0,0). Korean/Vietnamese aliases exist per key.
Objects (16, start on): apple, banana, orange, mug on `desk@study room`; cracker box on `shelf@kitchen`; mustard bottle, tomato soup can, pitcher, sugar box on `counter@kitchen`; green cup, purple cup (kitchen, stack_data); bleach bottle on `washer@laundry room`; red cup on `chest@bedroom`; tennis ball on `stool@bedroom`; spray bottle, sponge on `shelf@restroom`. (bowl and plate are in the scene script but not in the current layout.)

## Skills tried (robot B, 2026-11-21; "inputs" format `object@place`)
| skill | result |
|---|---|
| move `counter@kitchen` / `desk@study room` / `drawer@kitchen` | OK, 16-30 s (A stayed at 0,0,0 while B moved to -0.8,-2.76) |
| find `orange@desk@study room` | OK, score 0.91, 2.7 s |
| pick `orange@desk@study room` | `isdone: true` (returns the find data; grasp not verified by me) |
| place `desk@study room` | OK after a fix (see below), `place_check: gripper empty after the release`, 26 s |
| open_drawer `drawer@kitchen` | OK, 31 s |
| close_drawer `drawer@kitchen` | FAILED: `MoveT: IK failed: 17 mm from the goal` (12 s) |
| plan run "go to the sofa" (LLM) | OK |
Bug found and fixed (uncommitted): `kcare_sim_app.py` `patch_place_for_stacking` called `orig(node, **kwargs)`; every `place` failed with "wrapper: unexpected positional args". Now `orig(node=node, **kwargs)`. Robot A still runs the old code until its kcare API is restarted, so `place` fails on A.

## Robot A is stuck (not caused by this setup)
A's sim publishes (joint_states 30 Hz) and read-only skills answer (head_state, lift_state, mobile_pose), but every skill that sends a ROS action hangs or times out: `move counter@kitchen` and `move home` (no reply in 200 s / 60 s, pose stayed 0,0,0), `lift` ("timed out waiting for result"), `moveh`, `find` (no reply in 60 s). The same stayed true with robot B stopped, so B is not the cause. The bridge process there (`house_bridge.py`, up 1 d 19 h) uses ~435 % CPU. I may not restart A. To repair it (owner decision): `docker exec kcare_sim_humble bash -lc 'cd /sim && bash scripts/run_house.sh restart-sim'` then `restart-kcare`. Until then only B can do actions; for a demo with two working robots A has to be restarted (or B stopped and a new instance used, GPU permitting).
Also: `/runs` of A lists one old run (2026-11-19); a dashboard from 192.168.0.203 polls A.

## Limits
- Separate worlds (above). A third robot does not fit in the GPU.
- Moves take 15-30 s of wall time (sim real time).
- Not tested: VLA drawer (needs vla-serve and `VLA=1`, off on B), pick success against ground truth.
