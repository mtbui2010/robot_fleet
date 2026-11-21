"""Orchestrator with FakeSpoke robots (no sockets). Async tests use @pytest.mark.anyio (asyncio backend)."""

import asyncio
import time

import pytest

from robot_fleet.config import FleetConfig
from robot_fleet.events import EventHub
from robot_fleet.fakes import FakeSpoke
from robot_fleet.locks import LockTable
from robot_fleet.models import CancelResult, GoalState, Outcome, PlanState
from robot_fleet.orchestrator import ApprovalError, Orchestrator
from robot_fleet.registry import Registry
from robot_fleet.scheduler import Scheduler

PLACES = {"tbl": {"a": "table@room", "b": "tbl@hall"}}


def goal(obj, frm="", to=""):
    return {"type": "on", "object": obj, "from": frm, "to": to}


def make(spokes, understand_with="a", liveness_s=10.0, on_fail="continue_independent"):
    cfg = FleetConfig(source="test", robots=[{"id": r, "url": f"http://x/{r}", "real": False} for r in spokes],
                      places=PLACES, exclusive=["tbl"],
                      policy={"understand_with": understand_with, "liveness_s": liveness_s, "on_fail": on_fail})
    hub = EventHub()
    orch = Orchestrator(cfg, Registry(cfg, spokes), Scheduler(cfg), LockTable(), hub)
    return orch, hub


def two(goals, **kw):
    sp_kw = {k: kw.pop(k) for k in ("latency", "outcomes", "hang", "busy_a") if k in kw}
    a = FakeSpoke("a", understand_goals=goals, latency=sp_kw.get("latency", 0.0), outcomes=sp_kw.get("outcomes"),
                  hang=sp_kw.get("hang", False), busy=sp_kw.get("busy_a", False))
    b = FakeSpoke("b", understand_goals=goals, latency=sp_kw.get("latency", 0.0), outcomes=sp_kw.get("outcomes"),
                  hang=sp_kw.get("hang", False))
    return a, b, *make({"a": a, "b": b}, **kw)


async def run(orch, text="do it", timeout=5):
    pid = await orch.submit(text)
    await orch.wait(pid, 2, until={PlanState.AWAITING_APPROVAL, PlanState.REFUSED})
    await orch.approve(pid, "op")
    return await orch.wait(pid, timeout)


def seq(hub, plan_id, goal_id, state):
    for i, e in enumerate(hub.events):
        if e["event"] == "goal_state" and e["plan_id"] == plan_id and e["goal_id"] == goal_id and e["state"] == state:
            return i
    raise AssertionError(f"no {state} event for {goal_id}")


def calls(spoke, kind="run_goal"):
    return [c for c in spoke.calls if c[0] == kind]


@pytest.mark.anyio
async def test_three_independent_goals_run_in_parallel():
    a, b, orch, hub = two([goal("cup", "x1@r", "y1@r"), goal("pen", "x2@r", "y2@r"), goal("box", "x3@r", "y3@r")],
                          latency=0.3)
    pid = await orch.submit("go")
    await orch.wait(pid, 2, until={PlanState.AWAITING_APPROVAL})
    t0 = time.monotonic()                           # after understanding (it has the same latency)
    await orch.approve(pid, "op")
    plan = await orch.wait(pid, 5)
    wall = time.monotonic() - t0
    assert plan.state == PlanState.DONE
    assert calls(a) and calls(b)                    # both robots worked
    assert wall < 0.8                               # sum of latencies is 0.9 (3 x 0.3); two robots need ~0.6
    await orch.close()


@pytest.mark.anyio
async def test_chain_runs_in_order():
    a, b, orch, hub = two([goal("cup", "x@r", "y@r"), goal("cup", "y@r", "z@r")], latency=0.05)
    plan = await run(orch)
    assert plan.state == PlanState.DONE
    assert plan.nodes["g2"].after == ["g1"]
    assert seq(hub, plan.plan_id, "g1", "done") < seq(hub, plan.plan_id, "g2", "released")
    await orch.close()


@pytest.mark.anyio
async def test_exclusive_place_serialises_two_goals():
    a, b, orch, hub = two([goal("cup", "x@r", "table@room")], latency=0.3)
    p1 = await orch.submit("one")
    p2 = await orch.submit("two")
    for p in (p1, p2):
        await orch.wait(p, 2, until={PlanState.AWAITING_APPROVAL})
    t0 = time.monotonic()
    await orch.approve(p1, "op")
    await orch.approve(p2, "op")
    await orch.wait(p1, 5)
    await orch.wait(p2, 5)
    assert time.monotonic() - t0 >= 0.55            # two robots were free, the lock still made it serial
    assert seq(hub, p1, "g1", "done") < seq(hub, p2, "g1", "released")
    assert orch.locks.holder("tbl") is None
    await orch.close()


@pytest.mark.anyio
async def test_failed_goal_cancels_dependents_independent_continues():
    outs = {"g1": Outcome(status="failed", code="grasp_failed", msg="slipped")}
    a, b, orch, hub = two([goal("cup", "x@r", "y@r"), goal("cup", "y@r", "z@r"), goal("pen", "p@r", "q@r")],
                          latency=0.05, outcomes=outs)
    plan = await run(orch)
    n = plan.nodes
    assert n["g1"].state == GoalState.FAILED and n["g1"].outcome.code == "grasp_failed"
    assert n["g2"].state == GoalState.CANCELED
    assert n["g3"].state == GoalState.DONE
    assert plan.state == PlanState.FAILED
    await orch.close()


@pytest.mark.anyio
async def test_started_goal_is_never_reassigned():
    outs = {"g1": Outcome(status="failed", code="x")}
    a, b, orch, hub = two([goal("cup", "x@r", "y@r")], outcomes=outs)
    plan = await run(orch)
    assert plan.nodes["g1"].state == GoalState.FAILED
    assert len(calls(a)) + len(calls(b)) == 1       # tried once, on one robot
    await orch.close()


@pytest.mark.anyio
async def test_busy_refusal_is_reassigned():
    a, b, orch, hub = two([goal("cup", "x@r", "y@r")], busy_a=True)
    plan = await run(orch)
    assert plan.state == PlanState.DONE
    assert calls(a) == [("run_goal", "g1", 1)]      # a refused (busy) before starting
    assert calls(b) == [("run_goal", "g1", 2)]      # then the goal went to b
    assert plan.nodes["g1"].robot == "b"
    await orch.close()


@pytest.mark.anyio
async def test_lost_robot_fails_goal_and_holds_lock_until_operator_release():
    goals = [goal("cup", "x@r", "table@room")]
    a = FakeSpoke("a", understand_goals=goals, hang=True)
    b = FakeSpoke("b", understand_goals=goals, latency=0.05)
    orch, hub = make({"a": a, "b": b}, understand_with="b", liveness_s=0.3)
    p1 = await orch.submit("one")
    await orch.wait(p1, 2, until={PlanState.AWAITING_APPROVAL})
    await orch.approve(p1, "op")
    for _ in range(100):
        if a.active:
            break
        await asyncio.sleep(0.02)
    assert a.active == "g1"                          # a started it
    a.reachable = False                              # then dies
    plan1 = await orch.wait(p1, 3)
    assert plan1.nodes["g1"].state == GoalState.FAILED and plan1.nodes["g1"].outcome.code == "lost"
    assert orch.locks.holder("tbl") == "p1:g1"       # the lock outlives the goal
    assert [r["state"] for r in orch.robots_view() if r["id"] == "a"] == ["lost"]
    # a second request for the same place waits for the operator
    p2 = await orch.submit("two")
    await orch.wait(p2, 2, until={PlanState.AWAITING_APPROVAL})
    await orch.approve(p2, "op")
    await asyncio.sleep(0.6)
    assert orch.plans[p2].state == PlanState.RUNNING and not calls(b)
    assert orch.release_lock("tbl") == "p1:g1"
    plan2 = await orch.wait(p2, 3)
    assert plan2.state == PlanState.DONE and plan2.nodes["g1"].robot == "b"
    await orch.close()


class EmptyCancel(FakeSpoke):
    async def cancel(self):
        self.calls.append(("cancel",))
        return CancelResult(robot=self.robot_id, ok=True, cancelled=[])


@pytest.mark.anyio
async def test_stop_all_cancels_both_and_warns_on_empty_cancel():
    goals = [goal("cup", "x1@r", "y1@r"), goal("pen", "x2@r", "y2@r")]
    a = FakeSpoke("a", understand_goals=goals, hang=True)
    b = EmptyCancel("b", understand_goals=goals, hang=True)
    orch, hub = make({"a": a, "b": b})
    pid = await orch.submit("go")
    await orch.wait(pid, 2, until={PlanState.AWAITING_APPROVAL})
    await orch.approve(pid, "op")
    for _ in range(100):
        if a.active and b.active:
            break
        await asyncio.sleep(0.02)
    assert a.active and b.active
    results = await orch.stop_all()
    assert calls(a, "cancel") and calls(b, "cancel")
    by = {r.robot: r for r in results}
    assert by["a"].cancelled == ["g1"] or by["a"].cancelled == ["g2"]
    assert by["a"].warning == ""
    assert "nothing was cancelled" in by["b"].warning
    plan = orch.plans[pid]
    assert plan.state == PlanState.STOPPED
    assert all(n.state == GoalState.CANCELED for n in plan.nodes.values())
    assert hub.of("stop")[0]["warnings"]
    with pytest.raises(ApprovalError):               # a stopped plan cannot be approved again
        await orch.approve(pid, "op")
    await orch.close()


@pytest.mark.anyio
async def test_approval_required_before_anything_runs():
    a, b, orch, hub = two([goal("cup", "x@r", "y@r")])
    pid = await orch.submit("go")
    plan = await orch.wait(pid, 2, until={PlanState.AWAITING_APPROVAL})
    await asyncio.sleep(0.3)
    assert plan.state == PlanState.AWAITING_APPROVAL
    assert not calls(a) and not calls(b)
    assert plan.nodes["g1"].state == GoalState.READY
    assert orch.plan_view(plan)["goals"][0]["robot"] == "a"     # the preview
    await orch.approve(pid, "op")
    with pytest.raises(ApprovalError):
        await orch.approve(pid, "op")
    assert (await orch.wait(pid, 3)).state == PlanState.DONE
    await orch.close()


@pytest.mark.anyio
async def test_refused_when_understanding_returns_no_goals():
    a, b, orch, hub = two([])
    pid = await orch.submit("blah")
    plan = await orch.wait(pid, 2)
    assert plan.state == PlanState.REFUSED and plan.warnings
    with pytest.raises(ApprovalError):
        await orch.approve(pid, "op")
    await orch.close()


@pytest.mark.anyio
async def test_a_readback_after_the_goals_is_not_a_question_and_does_not_block():
    """The real robot sends `understand` with goals, then a clarify that reads the goals back and waits for yes; the manager must not wait."""
    a = FakeSpoke("a", places=["table@room"])

    async def understand(text, lang="en"):
        yield {"event": "understand", "goals": [goal("cup", "x@r", "y@r")]}
        yield {"event": "clarify", "question": "I will put the cup on y. Is that right?"}
        await asyncio.sleep(30)                      # the robot waits for an answer that never comes
        yield {"event": "done", "status": "failed"}
    a.understand = understand
    orch, hub = make({"a": a})
    pid = await orch.submit("go")
    plan = await orch.wait(pid, 3, until={PlanState.AWAITING_APPROVAL})
    assert plan.state == PlanState.AWAITING_APPROVAL and plan.questions == [] and list(plan.nodes) == ["g1"]
    await orch.close()


@pytest.mark.anyio
async def test_understanding_that_fails_on_one_robot_is_tried_on_the_next():
    a, b = FakeSpoke("a", places=["table@room"]), FakeSpoke("b", places=["tbl@hall"], understand_goals=[goal("cup", "x@r", "y@r")])

    async def broken(text, lang="en"):
        yield {"event": "error", "msg": "Unknown LLM backend"}
        yield {"event": "done", "status": "failed", "code": "unknown"}
    a.understand = broken
    orch, hub = make({"a": a, "b": b}, understand_with="first_idle")
    pid = await orch.submit("go")
    plan = await orch.wait(pid, 3, until={PlanState.AWAITING_APPROVAL})
    assert plan.state == PlanState.AWAITING_APPROVAL and list(plan.nodes) == ["g1"]
    assert any("understood on b after 1 failed" in w for w in plan.warnings)
    await orch.close()


@pytest.mark.anyio
async def test_understanding_failing_everywhere_is_refused_with_the_reason():
    a = FakeSpoke("a", places=["table@room"])

    async def broken(text, lang="en"):
        yield {"event": "error", "msg": "model down"}
        yield {"event": "done", "status": "failed"}
    a.understand = broken
    orch, hub = make({"a": a})
    pid = await orch.submit("go")
    plan = await orch.wait(pid, 3, until={PlanState.REFUSED})
    assert plan.state == PlanState.REFUSED and any("model down" in w for w in plan.warnings)
    await orch.close()


@pytest.mark.anyio
async def test_the_key_sent_to_a_robot_is_unique_per_manager_process():
    """Two manager processes both name their first plan p1; the robot's key ledger must not see the same plan_id twice."""
    seen = []
    for _ in range(2):
        a = FakeSpoke("a", places=["table@room"], understand_goals=[goal("cup", "x@r", "y@r")])
        orch, hub = make({"a": a})
        pid = await orch.submit("go")
        await orch.wait(pid, 3, until={PlanState.AWAITING_APPROVAL})
        await orch.approve(pid, "op")
        await orch.wait(pid, 5)
        seen.append([r["plan_id"] for r in a.refs])
        await orch.close()
    assert len(seen[0]) == 1 and len(seen[1]) == 1 and seen[0] != seen[1] and seen[0][0].endswith("-p1")


@pytest.mark.anyio
async def test_a_question_after_the_goals_is_relayed_when_the_robot_marks_it_as_a_question():
    """The real robot sends `understand` with goals and THEN asks `where_source` ("Where is it?"): not the read-back (kind confirm), a question."""
    a = FakeSpoke("a", places=["table@room"])
    seen = []

    async def understand(text, lang="en"):
        yield {"event": "understand", "goals": [goal("cup", "", "y@r")]}
        yield {"event": "clarify", "question": "I don't see the cup here. Where is it?", "kind": "where_source"}
        await asyncio.sleep(0.2)
        yield {"event": "understand", "goals": [goal("cup", "x@r", "y@r")]}
        yield {"event": "clarify", "question": "I will put the cup on y. Is that right?", "kind": "confirm"}
        await asyncio.sleep(30)
    a.understand = understand
    orch, hub = make({"a": a})
    pid = await orch.submit("go")
    plan = await orch.wait(pid, 3, until={PlanState.AWAITING_APPROVAL})
    assert plan.questions == ["I don't see the cup here. Where is it?"]
    assert plan.state == PlanState.AWAITING_APPROVAL and plan.nodes["g1"].goal.from_ == "x@r"
    await orch.close()
