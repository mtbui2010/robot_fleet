#!/usr/bin/env bash
# Reset both simulated houses to their start state (objects back, robots at home) and restart the two kcare APIs on the fleet seam code.
# Only the processes INSIDE the two sim containers are restarted; the containers and every other service stay up. See sim_setup.md.
set -u
CODE=/kcare_mnt/remote_dir/fleet_sim_code
docker exec -e SIM_ROOT=/sim/inst2 -e PORT=8002 -e ROBOT_AGENT_HOST=sim_b kcare_sim_b bash -lc 'cd /sim/inst2 && timeout 170 bash scripts/run_house.sh restart-sim' 2>&1 | tail -1 &
docker exec kcare_sim_humble bash -lc 'cd /sim && timeout 170 bash scripts/run_house.sh restart-sim' 2>&1 | tail -1 &
wait
docker exec -e SIM_ROOT=/sim/inst2 -e PORT=8002 -e ROBOT_AGENT_HOST=sim_b -e KCARE_CODE=$CODE kcare_sim_b bash -lc 'cd /sim/inst2 && timeout 170 bash scripts/run_house.sh restart-kcare' 2>&1 | tail -1 &
docker exec -e KCARE_CODE=$CODE kcare_sim_humble bash -lc 'cd /sim && timeout 170 bash scripts/run_house.sh restart-kcare' 2>&1 | tail -1 &
wait
