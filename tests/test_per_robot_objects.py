"""per_robot_objects (config.py, graph.py): two goals on an object that exists once per robot are independent and not tied to one robot."""

import pytest

from robot_fleet.config import FleetConfig
from robot_fleet.fakes import FakeSpoke
from robot_fleet.graph import build_plan, footprint
from robot_fleet.locks import LockTable
from robot_fleet.models import GoalState, PlanState
from robot_fleet.orchestrator import Orchestrator
from robot_fleet.events import EventHub
from robot_fleet.registry import Registry
from robot_fleet.scheduler import Scheduler
from _fleetcfg import G

PLACES = {"wall_n": {"a": "wall_north"}, "wall_s": {"b": "wall_south"}}
N, S = G("on", "pex pipe", "", "wall_north"), G("on", "PEX Pipe", "", "wall_south")


def cfg(per=(), **policy):
    return FleetConfig(source="test", robots=[{"id": r, "url": f"http://x/{r}", "real": False} for r in "ab"], places=PLACES,
                       exclusive=["wall_n", "wall_s"], per_robot_objects=list(per), policy={"understand_with": "a", **policy})


def test_default_is_one_shared_object_and_the_goals_are_ordered():
    c = cfg()
    assert footprint(N, c).objects == {"pex pipe"}
    p = build_plan("p", "x", [N, G("on", "pex pipe", "", "wall_south")], c)
    assert p.nodes["g2"].after == ["g1"]                        # the old behaviour, unchanged


def test_listed_object_has_no_shared_footprint_and_goals_are_independent():
    c = cfg(per=["pex pipe"])
    assert footprint(N, c).objects == frozenset() and footprint(S, c).objects == frozenset()      # compared case-insensitively
    assert footprint(N, c).places == {"wall_n"}                 # the places still count
    p = build_plan("p", "x", [N, S], c)
    assert [n.after for n in p.nodes.values()] == [[], []]
    assert all(n.state == GoalState.READY for n in p.nodes.values())


def test_an_entry_may_be_a_wildcard():
    c = cfg(per=["*pex*"])
    assert footprint(G("on", "PEX water line", "", "wall_north"), c).objects == frozenset()
    assert footprint(G("on", "cup", "", "wall_north"), c).objects == {"cup"}


def test_listed_object_on_the_same_wall_still_waits_for_the_wall():
    c = cfg(per=["pex pipe"])
    p = build_plan("p", "x", [N, G("on", "pex pipe", "", "wall_north")], c)
    assert p.nodes["g2"].after == ["g1"]                        # one wall zone, one robot


def test_other_objects_are_not_affected():
    c = cfg(per=["pex pipe"])
    p = build_plan("p", "x", [G("on", "cup", "", "wall_north"), G("on", "cup", "", "wall_south")], c)
    assert p.nodes["g2"].after == ["g1"]


@pytest.mark.anyio
async def test_two_goals_on_a_listed_object_run_in_parallel_on_two_robots():
    c = cfg(per=["pex pipe"])
    sp = {r: FakeSpoke(r, latency=0.15, understand_goals=[N.as_dict(), S.as_dict()]) for r in "ab"}
    sp["a"].places, sp["b"].places = ["wall_north"], ["wall_south"]
    orch = Orchestrator(c, Registry(c, sp), Scheduler(c), LockTable(), EventHub())
    pid = await orch.submit("pipes on both walls")
    await orch.wait(pid, 5, until={PlanState.AWAITING_APPROVAL})
    await orch.approve(pid, "user")
    plan = await orch.wait(pid, 10)
    await orch.close()
    assert plan.state == PlanState.DONE
    assert {plan.nodes[g].robot for g in plan.nodes} == {"a", "b"}
    assert plan.nodes["g1"].robot == "a" and plan.nodes["g2"].robot == "b"      # each wall has one feasible robot
