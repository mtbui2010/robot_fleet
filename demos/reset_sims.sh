#!/usr/bin/env bash
# Reset both simulated houses (the two ROS releases of kcare_sim) to their start state: objects back, robots at home.
# `make run` in kcare_sim restarts the house of a release inside its container; the containers and every other service stay up.
# See sim_setup.md. For the old two-humble demo (fleet.sim_two_humble.yaml) restart its two houses the way sim_setup.md describes.
set -u
# the kcare_sim checkout next to this repository, or KCARE_SIM=<path>
KCARE_SIM=${KCARE_SIM:-$(cd "$(dirname "$0")/../.." && pwd)/kcare_sim}
[ -d "$KCARE_SIM" ] || { echo "kcare_sim checkout not found: $KCARE_SIM (set KCARE_SIM=<path>)"; exit 1; }
for release in humble jazzy; do
  # one restart per release, both at the same time; only the last line of each is shown
  make -C "$KCARE_SIM" --no-print-directory run ROS_DISTRO=$release 2>&1 | tail -1 &
done
wait   # both houses are up again when this returns
echo "restarted: humble http://127.0.0.1:8001, jazzy http://127.0.0.1:8002"
