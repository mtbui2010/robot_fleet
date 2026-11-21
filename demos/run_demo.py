"""Run the demo tasks through the fleet manager (in process) against the robots of a fleet yaml; write results JSON.
usage: python demos/run_demo.py --config demos/fleet.sim.yaml --out demos/results/two.json [--tasks t01,t02] [--stop-test]
A goal counts as done when the robot says so (its own claim), not checked against the simulator."""
import argparse, asyncio, json, time
from robot_fleet.config import load
from robot_fleet.events import EventHub
from robot_fleet.locks import LockTable
from robot_fleet.models import PlanState
from robot_fleet.orchestrator import Orchestrator
from robot_fleet.registry import Registry
from robot_fleet.scheduler import Scheduler

TERMINAL = {PlanState.DONE, PlanState.FAILED, PlanState.STOPPED, PlanState.REFUSED}


def snap(plan, t0, seen):
    now = time.monotonic() - t0
    for gid, n in plan.nodes.items():
        s = seen.setdefault(gid, {})
        st = n.state.value
        if st == "running" and "start" not in s:
            s["start"] = round(now, 1)
        if st in ("done", "failed", "canceled") and "end" not in s:
            s["end"] = round(now, 1)


async def one(cfg_path, text, timeout, stop_after=None):
    cfg = load(cfg_path)
    orch = Orchestrator(cfg, Registry(cfg), Scheduler(cfg), LockTable(), EventHub())
    t0 = time.monotonic()
    seen, stop_info, plan_done = {}, None, None
    pid = await orch.submit(text)
    stopped = False
    while True:
        plan = orch.plans[pid]
        snap(plan, t0, seen)
        if plan.state in TERMINAL:
            break
        el = time.monotonic() - t0
        if stop_after and not stopped and any(n.state.value == "running" for n in plan.nodes.values()) \
                and el > stop_after:
            stopped = True
            res = await orch.stop_all()
            stop_info = [r.model_dump() for r in res]
        if el > timeout:
            res = await orch.stop_all()
            stop_info = {"timeout": True, "cancel": [r.model_dump() for r in res]}
            break
        await asyncio.sleep(1.0)
    await asyncio.sleep(0.5)
    plan = orch.plans[pid]
    snap(plan, t0, seen)
    out = {"plan_state": plan.state.value, "wall_s": round(time.monotonic() - t0, 1), "warnings": plan.warnings,
           "questions": plan.questions, "stop": stop_info,
           "goals": [{"id": g, "goal": n.goal.model_dump(by_alias=True), "after": n.after, "robot": n.robot,
                      "state": n.state.value, "attempt": n.attempt, **seen.get(g, {}),
                      "outcome": n.outcome.model_dump() if n.outcome else None} for g, n in plan.nodes.items()]}
    await orch.close()
    return out


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--tasks", default=""); ap.add_argument("--timeout", type=float, default=900)
    ap.add_argument("--stop-test", action="store_true")
    a = ap.parse_args()
    tasks = json.load(open("demos/tasks.json"))
    if a.tasks:
        tasks = [t for t in tasks if t["id"] in a.tasks.split(",")]
    res = []
    for t in tasks:
        print("RUN", t["id"], flush=True)
        r = await one(a.config, t["text"], a.timeout)
        r.update(id=t["id"], kind=t["kind"], text=t["text"])
        res.append(r)
        print(t["id"], r["plan_state"], r["wall_s"], [(g["robot"], g["state"]) for g in r["goals"]], flush=True)
        json.dump(res, open(a.out, "w"), indent=1)
    if a.stop_test:
        txt = "Go to the sofa in the living room, go to the desk in the study room, and go to the chest in the bedroom."
        r = await one(a.config, txt, a.timeout, stop_after=8)
        r.update(id="stop", kind="stop test", text=txt)
        res.append(r)
        print("stop", r["plan_state"], r["stop"], flush=True)
        json.dump(res, open(a.out, "w"), indent=1)

asyncio.run(main())
