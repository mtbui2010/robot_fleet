"""Offline evidence for assign: earliest_finish vs first_idle on robots of UNEQUAL, fixed speeds (made-up robots, made-up goal kind).

NOT real robots: part 1 is a discrete-event run of the real Scheduler + History with fixed durations (exact numbers);
part 2 runs the real Orchestrator with FakeSpoke robots of unequal latency (real asyncio time, small tolerance).
Run `python tests/test_assign_sim.py` to print the numbers that docs/SPEC.md quotes.
"""

import asyncio
import time
from collections import defaultdict

import pytest

from robot_fleet.assign import Facts
from robot_fleet.config import FleetConfig
from robot_fleet.events import EventHub
from robot_fleet.fakes import FakeSpoke
from robot_fleet.graph import build_plan
from robot_fleet.history import History, Record
from robot_fleet.locks import LockTable
from robot_fleet.models import Outcome, PlanState
from robot_fleet.orchestrator import Orchestrator
from robot_fleet.registry import Registry
from robot_fleet.scheduler import Scheduler
from _fleetcfg import G, make_cfg, robots

KIND = "on"


def goals(n):
    """n independent goals (private places: nothing orders them, nothing is locked)."""
    return [G(KIND, f"o{i}", f"s{i}@x", f"t{i}@x") for i in range(n)]


def play(mode, speed, n, hist, learn=True):
    """Makespan of n independent goals on robots with fixed `speed` (robot -> seconds per goal); `hist` is read, and fed when `learn`."""
    cfg = make_cfg(exclusive=(), robots=tuple(speed))
    cfg.policy.assign = mode
    plan = build_plan("p", "t", goals(n), cfg)
    plan.state = PlanState.RUNNING
    sch, locks, rob = Scheduler(cfg), LockTable(), robots(*speed)
    now, running = 0.0, {}                                   # robot -> (end, goal id, start)
    while True:
        facts = Facts(now, hist.estimates(5), frozenset(), {r: (KIND, s) for r, (_, _, s) in running.items()})
        for rel in sch.next_releases(plan, rob, set(speed) - set(running), locks, None, facts):
            running[rel.robot] = (now + speed[rel.robot], rel.goal_id, now)
        if not running:
            return now
        r = min(running, key=lambda x: (running[x][0], x))
        end, gid, start = running.pop(r)
        now = end
        sch.mark_started(plan, gid)
        sch.on_outcome(plan, gid, Outcome(status="success", duration_s=end - start), locks)
        if learn:
            hist.add(Record(r, KIND, "success", end - start, True, None, end))


def warmed(speed):
    h = History()
    play("first_idle", speed, len(speed), h)                 # one goal per robot fills the history
    return h


def compare(speed, n=6):
    return play("first_idle", speed, n, warmed(speed)), play("earliest_finish", speed, n, warmed(speed))


def test_des_one_robot_three_times_slower_makespan_drops():
    fi, ef = compare({"a": 10.0, "b": 30.0})
    assert (fi, ef) == (60.0, 50.0)


@pytest.mark.parametrize("speed", [{"a": 10.0, "b": 10.0}, {"a": 10.0, "b": 20.0}, {"a": 10.0, "b": 50.0},
                                   {"a": 10.0, "b": 20.0, "c": 40.0}])
def test_des_earliest_finish_is_never_worse(speed):
    fi, ef = compare(speed)
    assert ef <= fi


def test_des_equal_robots_both_policies_are_identical():
    assert compare({"a": 10.0, "b": 10.0}) == (30.0, 30.0)


def test_des_empty_history_both_policies_behave_identically():
    speed = {"a": 10.0, "b": 30.0}
    assert play("first_idle", speed, 6, History(), learn=False) == play("earliest_finish", speed, 6, History(), learn=False) == 60.0


# ---------------------------------------------------------------- orchestrator + FakeSpoke
def build(mode, lat):
    spokes = {r: FakeSpoke(r, understand_goals=[g.as_dict() for g in goals(2)], latency=lat[r]) for r in lat}
    cfg = FleetConfig(source="test", robots=[{"id": r, "url": f"http://x/{r}", "real": False} for r in spokes],
                      policy={"understand_with": "a", "assign": mode})
    return Orchestrator(cfg, Registry(cfg, spokes), Scheduler(cfg), LockTable(), EventHub()), spokes


async def makespan(mode, lat, n=6):
    orch, spokes = build(mode, lat)
    try:
        async def one(count):
            spokes["a"].understand_goals = [g.as_dict() for g in goals(count)]
            pid = await orch.submit("go")
            await orch.wait(pid, 5, until={PlanState.AWAITING_APPROVAL})
            t0 = time.monotonic()
            await orch.approve(pid, "op")
            plan = await orch.wait(pid, 10)
            return plan, time.monotonic() - t0
        await one(len(lat))                                  # warm-up: one goal per robot
        plan, wall = await one(n)
        by = defaultdict(int)
        for node in plan.nodes.values():
            by[node.robot] += 1
        assert plan.state == PlanState.DONE
        return wall, dict(by)
    finally:
        await orch.close()


@pytest.mark.anyio
async def test_fake_spokes_unequal_latency_earliest_finish_is_not_worse():
    lat = {"a": 0.1, "b": 0.3}
    fi, by_fi = await makespan("first_idle", lat)
    ef, by_ef = await makespan("earliest_finish", lat)
    assert ef <= fi + 0.03, (fi, ef)                         # expected about 0.5 s vs 0.6 s; the tolerance is timer noise
    assert by_ef["a"] > by_fi["a"]                           # the fast robot did more of the goals


@pytest.mark.anyio
async def test_fake_spokes_empty_history_same_assignment_for_both_policies():
    async def first_plan(mode):
        orch, _ = build(mode, {"a": 0.02, "b": 0.06})
        try:
            pid = await orch.submit("go")
            await orch.wait(pid, 5, until={PlanState.AWAITING_APPROVAL})
            await orch.approve(pid, "op")
            plan = await orch.wait(pid, 5)
            return [plan.nodes[g].robot for g in plan.order]
        finally:
            await orch.close()
    assert await first_plan("first_idle") == await first_plan("earliest_finish")


if __name__ == "__main__":
    print("FAKE latencies, not real robots. Discrete-event (seconds per goal -> makespan of 6 goals):")
    for sp in ({"a": 10.0, "b": 10.0}, {"a": 10.0, "b": 20.0}, {"a": 10.0, "b": 30.0}, {"a": 10.0, "b": 20.0, "c": 40.0}):
        fi, ef = compare(sp)
        print(f"  {sp}: first_idle {fi:.0f} s, earliest_finish {ef:.0f} s")
    for lat in ({"a": 0.1, "b": 0.2}, {"a": 0.1, "b": 0.3}):
        fi, nfi = asyncio.run(makespan("first_idle", lat))
        ef, nef = asyncio.run(makespan("earliest_finish", lat))
        print(f"  FakeSpoke latency {lat}: first_idle {fi:.2f} s {nfi}, earliest_finish {ef:.2f} s {nef}")
