"""Orchestrator end to end (FakeSpoke, made-up robots and objects): a robot that still holds something after a failed
goal, a user stop reported as stopped (not failed), a stop while a robot only plans, no duplicate refusal warnings."""

import asyncio
import time

import pytest
from starlette.testclient import TestClient

from robot_fleet.api import create_app
from robot_fleet.config import FleetConfig
from robot_fleet.events import EventHub
from robot_fleet.fakes import FakeSpoke
from robot_fleet.locks import LockTable
from robot_fleet.models import CancelResult, GoalState, Outcome, PlanState
from robot_fleet.orchestrator import Orchestrator
from robot_fleet.registry import Registry
from robot_fleet.scheduler import Scheduler

THREE = [{"type": "on", "object": o, "from": f"s{i}@r", "to": f"t{i}@r"} for i, o in enumerate(("cup", "pen", "key"))]
BAD = Outcome(status="failed", code="slip", msg="dropped")


def make(spokes, **policy):
    cfg = FleetConfig(source="test", robots=[{"id": r, "url": f"http://x/{r}", "real": False} for r in spokes],
                      policy={"understand_with": "a", **policy})
    hub = EventHub()
    return Orchestrator(cfg, Registry(cfg, spokes), Scheduler(cfg), LockTable(), hub), hub


def fakes(ids="ab", goals=THREE, **kw):
    return {r: FakeSpoke(r, understand_goals=goals, **kw) for r in ids}


async def approved(orch):
    pid = await orch.submit("do it")
    await orch.wait(pid, 3, until={PlanState.AWAITING_APPROVAL, PlanState.REFUSED})
    await orch.approve(pid, "op")
    return pid


def said(hub, kind):
    return [e["text"] for e in hub.of("say") if e["kind"] == kind]


async def until(cond, tries=200):
    for _ in range(tries):
        if cond():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition not reached")


# ---------------------------------------------------------------- 1. holding after a failed goal
@pytest.mark.anyio
async def test_next_goal_goes_to_the_other_robot_and_the_voice_says_the_holder_once():
    one = THREE[:2]
    a = FakeSpoke("a", understand_goals=one, outcomes={"g1": BAD}, holds={"g1": "cup"}, latency=0.05)
    b = FakeSpoke("b", understand_goals=one, latency=0.2)         # g1 and g2 start together: a gets g1; g2 -> b
    orch, hub = make({"a": a, "b": b})
    pid = await approved(orch)
    plan = await orch.wait(pid, 5)
    assert plan.nodes["g1"].outcome.holding == "cup" and plan.nodes["g1"].outcome.moved is True
    view = {r["id"]: r for r in orch.robots_view()}
    assert view["a"]["holding"] == "cup" and view["b"]["holding"] is None
    assert said(hub, "robot_holding") == ["Robot a still holds cup after the failure; I will give new work to another robot first."]
    await orch.close()


@pytest.mark.anyio
async def test_the_next_request_goes_to_the_robot_that_holds_nothing_though_the_holder_is_idle():
    # plan 1: g1 fails on a (tie-break: a) and a still holds the cup; plan 2: a fresh goal must go to b, not to the idle holder
    a = FakeSpoke("a", understand_goals=THREE[:1], outcomes={"g1": BAD}, holds={"g1": "cup"})
    b = FakeSpoke("b", understand_goals=THREE[:1])
    orch, hub = make({"a": a, "b": b})
    p1 = await orch.wait(await approved(orch), 5)
    assert p1.nodes["g1"].robot == "a" and p1.nodes["g1"].state == GoalState.FAILED
    p2 = await orch.wait(await approved(orch), 5)
    assert p2.nodes["g1"].robot == "b" and p2.nodes["g1"].state == GoalState.DONE
    assert p2.warnings == []                                        # another robot was free: no warning
    assert orch.robots_view()[0]["holding"] == "cup"                # a still holds it (b's goal does not change that)
    await orch.close()


@pytest.mark.anyio
async def test_a_holding_robot_is_used_when_it_is_the_only_one_with_a_warning_and_clears_on_an_empty_hand():
    a = FakeSpoke("a", understand_goals=THREE[:2], outcomes={"g1": BAD}, holds={"g1": "cup"})
    orch, hub = make({"a": a})
    pid = await approved(orch)
    plan = await orch.wait(pid, 5)
    assert plan.nodes["g2"].robot == "a" and plan.nodes["g2"].state == GoalState.DONE
    assert any("g2: robot a still holds cup" in w for w in plan.warnings)
    assert orch.robots_view()[0]["holding"] is None                 # g2 ended with an empty hand
    assert said(hub, "robot_holding_alone") == ["Robot a still holds cup after the failure."]
    assert not said(hub, "robot_holding")                           # nobody else to give work to
    await orch.close()


@pytest.mark.anyio
async def test_the_holder_line_is_said_once_for_the_same_object():
    a = FakeSpoke("a", understand_goals=THREE[:2], outcomes={"g1": BAD, "g2": BAD}, holds={"g1": "cup", "g2": "cup"})
    orch, hub = make({"a": a})
    await orch.wait(await approved(orch), 5)
    assert len(said(hub, "robot_holding_alone")) == 1
    await orch.close()


@pytest.mark.anyio
async def test_events_without_a_world_never_mark_a_robot_as_holding_off_path():
    orch, hub = make(fakes("a", THREE[:1], outcomes={"g1": BAD}))
    plan = await orch.wait(await approved(orch), 5)
    assert plan.nodes["g1"].outcome.holding is None
    assert orch.robots_view()[0]["holding"] is None and not said(hub, "robot_holding_alone")
    await orch.close()


def test_the_robot_list_has_a_holding_field_over_http():
    a = FakeSpoke("a", understand_goals=THREE[:1], outcomes={"g1": BAD}, holds={"g1": "cup"})
    orch, _ = make({"a": a})

    def state(client, pid):
        return client.get(f"/fleet/plans/{pid}").json()["state"]

    def wait(client, pid, want):
        end = time.time() + 5
        while state(client, pid) != want and time.time() < end:
            time.sleep(0.02)
        assert state(client, pid) == want

    with TestClient(create_app(orch)) as client:
        assert client.get("/fleet/robots").json()[0]["holding"] is None
        pid = client.post("/fleet/requests", json={"text": "x"}).json()["plan_id"]
        wait(client, pid, "awaiting_approval")
        client.post(f"/fleet/plans/{pid}/approve", json={"operator": "t"})
        wait(client, pid, "failed")
        assert client.get("/fleet/robots").json()[0]["holding"] == "cup"


# ---------------------------------------------------------------- 2. a user stop is a stop, not a failure
class Abortable(FakeSpoke):
    """A robot that answers `done aborted` by itself while its cancel call is still being answered (the race seen live)."""

    async def run_goal(self, goal, ref):
        self.calls.append(("run_goal", ref.get("goal_id"), ref.get("attempt")))
        self.active = ref.get("goal_id")
        self._stop = asyncio.Event()
        yield {"event": "step_start"}
        await self._stop.wait()
        yield {"event": "done", "status": "aborted", "code": "aborted", "msg": "Cancelled by user", "world": {"holding": "cup"}}

    async def cancel(self):
        self.calls.append(("cancel",))
        self._stop.set()
        await asyncio.sleep(0.05)                    # the goal's done arrives inside the manager's cancel wait
        return CancelResult(robot=self.robot_id, ok=True, cancelled=[self.active or "g"])


async def stop_run(spokes, goals=THREE, ready=None):
    orch, hub = make(spokes)
    pid = await approved(orch)
    await until(ready or (lambda: all(s.active for s in spokes.values())))
    await until(lambda: sum(n.state == GoalState.RUNNING for n in orch.plans[pid].nodes.values()) == len(spokes))
    await orch.stop_all()
    return orch, hub, pid


@pytest.mark.anyio
async def test_stop_reports_running_goals_as_stopped_and_the_plan_with_counts():
    spokes = fakes(hang=True)                          # 3 goals, 2 robots: two RUNNING, one never started
    orch, hub, pid = await stop_run(spokes)
    plan = orch.plans[pid]
    assert plan.state == PlanState.STOPPED
    assert not said(hub, "goal_failed") and not said(hub, "plan_failed")
    assert sorted(t[:47] for t in said(hub, "goal_stopped")) == ["Stopped by the operator: robot a was working on", "Stopped by the operator: robot b was working on"]
    assert said(hub, "plan_stopped") == ["The plan was stopped: 0 of 3 goals finished, 0 failed, 2 stopped, 1 not started."]
    assert [g for g, n in plan.nodes.items() if n.outcome is None] == ["g3"]
    assert all(n.state == GoalState.CANCELED for n in plan.nodes.values())
    await orch.close()


@pytest.mark.anyio
async def test_a_done_aborted_that_races_the_cancel_is_still_stopped_not_failed():
    spokes = {r: Abortable(r, understand_goals=THREE) for r in "ab"}
    orch, hub, pid = await stop_run(spokes)
    plan = orch.plans[pid]
    assert [plan.nodes[g].state for g in ("g1", "g2", "g3")] == [GoalState.CANCELED] * 3
    assert plan.nodes["g1"].outcome.msg == "Cancelled by user" and plan.nodes["g1"].outcome.holding == "cup"
    assert not said(hub, "goal_failed") and len(said(hub, "goal_stopped")) == 2
    assert said(hub, "plan_stopped")[0].endswith("0 of 3 goals finished, 0 failed, 2 stopped, 1 not started.")
    await orch.close()


@pytest.mark.anyio
async def test_stop_says_first_then_the_goals_then_the_plan_summary():
    orch, hub, _ = await stop_run(fakes(hang=True))
    kinds = [e["kind"] for e in hub.of("say") if e["kind"] in ("stop", "goal_stopped", "plan_stopped")]
    assert kinds[0] == "stop" and kinds[-1] == "plan_stopped"
    await orch.close()


@pytest.mark.anyio
async def test_a_genuine_failure_before_the_stop_stays_failed():
    a = FakeSpoke("a", understand_goals=THREE[:2], outcomes={"g1": BAD})
    b = FakeSpoke("b", understand_goals=THREE[:2], hang=True)
    orch, hub = make({"a": a, "b": b})
    pid = await approved(orch)
    await until(lambda: orch.plans[pid].nodes["g1"].state == GoalState.FAILED and b.active)
    await orch.stop_all()
    assert said(hub, "goal_failed") and said(hub, "goal_stopped")
    assert "1 failed" in said(hub, "plan_stopped")[0] and "1 stopped" in said(hub, "plan_stopped")[0]
    await orch.close()


@pytest.mark.anyio
async def test_stop_of_a_plan_that_never_started_has_no_plan_stopped_line_empty():
    orch, hub = make(fakes())
    pid = await orch.submit("x")
    await orch.wait(pid, 3, until={PlanState.AWAITING_APPROVAL})
    await orch.stop_all()
    assert orch.plans[pid].state == PlanState.STOPPED and not said(hub, "plan_stopped")
    await orch.close()


@pytest.mark.anyio
async def test_reject_says_rejected_and_not_a_stopped_summary():
    orch, hub = make(fakes())
    pid = await orch.submit("x")
    await orch.wait(pid, 3, until={PlanState.AWAITING_APPROVAL})
    orch.reject(pid, "op")
    assert said(hub, "rejected") and not said(hub, "plan_stopped")
    await orch.close()


# ---------------------------------------------------------------- 2b. a stop while the robot only plans
@pytest.mark.anyio
async def test_stop_while_a_robot_only_plans_says_so_and_does_not_warn():
    spokes = {"a": FakeSpoke("a", understand_goals=THREE[:1], hang=True, plan_time=30.0)}
    orch, hub, pid = await stop_run(spokes)
    stop = hub.of("stop")[0]
    assert stop["planning"] == ["a"] and stop["warnings"] == []
    assert said(hub, "stop_planning") == ["Robot a was still planning and had not moved."]
    assert not said(hub, "stop_warning") and not said(hub, "stop_idle")
    assert orch.plans[pid].nodes["g1"].outcome.moved is False
    assert orch.plans[pid].warnings == []
    await orch.close()


@pytest.mark.anyio
async def test_stop_after_the_robot_moved_and_cancelled_nothing_still_warns():
    class Silent(FakeSpoke):
        async def cancel(self):
            self.calls.append(("cancel",))
            return CancelResult(robot=self.robot_id, ok=True, cancelled=[])

    orch, hub, _ = await stop_run({"a": Silent("a", understand_goals=THREE[:1], hang=True)})
    assert hub.of("stop")[0]["planning"] == [] and hub.of("stop")[0]["warnings"]
    assert said(hub, "stop_warning") and not said(hub, "stop_planning")
    await orch.close()


# ---------------------------------------------------------------- 3. a refusal lists each robot once
class Refuses(FakeSpoke):
    def __init__(self, rid, msg="too heavy"):
        super().__init__(rid)
        self.msg = msg

    async def understand(self, text, lang="en"):
        yield {"event": "done", "status": "failed", "code": "refused", "msg": self.msg}


@pytest.mark.anyio
async def test_a_refused_plan_lists_each_robots_failure_and_the_refusal_once():
    orch, hub = make({"a": Refuses("a"), "b": Refuses("b")}, understand_with="first_idle")
    pid = await orch.submit("lift the sofa")
    plan = await orch.wait(pid, 3)
    assert plan.state == PlanState.REFUSED
    assert plan.warnings == ["understanding failed on a: refused: too heavy", "understanding failed on b: refused: too heavy"]
    assert said(hub, "refused")[0].count("understanding failed on b") == 1
    await orch.close()


@pytest.mark.anyio
async def test_a_single_robot_refusal_is_one_warning():
    orch, _ = make({"a": Refuses("a")})
    plan = await orch.wait(await orch.submit("x"), 3)
    assert plan.warnings == ["understanding failed on a: refused: too heavy"]
    await orch.close()


@pytest.mark.anyio
async def test_no_goals_on_every_robot_is_listed_once_per_robot():
    orch, _ = make({r: FakeSpoke(r, understand_goals=[]) for r in "ab"}, understand_with="first_idle")
    plan = await orch.wait(await orch.submit("x"), 3)
    assert plan.warnings == ["understanding failed on a: no goals", "b understood no goals in the request"]
    await orch.close()


@pytest.mark.anyio
async def test_understood_on_the_second_robot_keeps_only_the_note():
    orch, _ = make({"a": Refuses("a"), "b": FakeSpoke("b", understand_goals=THREE[:1])}, understand_with="first_idle")
    pid = await orch.submit("x")
    plan = await orch.wait(pid, 3, until={PlanState.AWAITING_APPROVAL, PlanState.REFUSED})
    assert plan.state == PlanState.AWAITING_APPROVAL
    assert plan.warnings == ["understood on b after 1 failed attempt(s)"]
    await orch.close()
