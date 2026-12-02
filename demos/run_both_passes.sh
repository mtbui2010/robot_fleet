#!/usr/bin/env bash
cd /media/keti/workdir/remote_dir/robot_fleet
export PYTHONPATH=/media/keti/workdir/remote_dir/robot_fleet:/home/keti/trung_workdir/ra_merge
PY=/media/keti/workdir/data/homeloop_lora/venv-bench/bin/python
F='asyncgen\|aclose\|Task was\|^task:\|closing of async'
./demos/reset_sims.sh > demos/results/reset1.log 2>&1
$PY demos/run_demo.py --warmup --config demos/fleet.sim_two_humble.yaml --out demos/results/two_robots.json --timeout 600 --stop-test 2>&1 | grep -v "$F" > demos/results/two_robots.log
./demos/reset_sims.sh > demos/results/reset2.log 2>&1
$PY demos/run_demo.py --warmup --config demos/fleet.sim_one.yaml --out demos/results/one_robot.json --timeout 600 2>&1 | grep -v "$F" > demos/results/one_robot.log
echo ALLDONE > demos/results/finished.flag
