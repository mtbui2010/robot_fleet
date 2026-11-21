"""Measured assignment through the orchestrator (FakeSpoke, made-up robots and goal kinds): history fed from outcomes, choice and
reason on the plan, robot health accrued from real failures, voice lines, the API views, persistence. Default policy: unchanged."""

import json

import pytest
from starlette.testclient import TestClient

from robot_fleet.api import create_app
from robot_fleet.config import FleetConfig
from robot_fleet.events import EventHub
from robot_fleet.fakes import FakeSpoke
from robot_fleet.history import Record
from robot_fleet.locks import LockTable
from robot_fleet.models import Outcome, PlanState
from robot_fleet.orchestrator import Orchestrator
from robot_fleet.registry import Registry
from robot_fleet.scheduler import Scheduler

ONE = [{"type": "on", "object": "cup", "from": "s@r", "to": "t@r"}]
TWO = [{"type": "on", "object": "cup", "from": "s1@r", "to": "t1@r"}, {"type": "on", "object": "pen", "from": "s2@r", "to": "t2@r"}]
BAD = Outcome(status="failed", code="slip", msg="dropped")


def make(spokes, **policy):
    cfg = FleetConfig(source="test", robots=[{"id": r, "url": f"http://x/{r}", "real": False} for r in spokes],
                      policy={"understand_with": "a", **policy})
    hub = EventHub()
    return Orchestrator(cfg, Registry(cfg, spokes), Scheduler(cfg), LockTable(), hub), hub


def fakes(ids="ab", goals=ONE, **per):
    return {r: FakeSpoke(r, understand_goals=goals, **per.get(r, {})) for r in ids}


async def run(orch, text="do it", timeout=5):
    pid = await orch.submit(text)
    await orch.wait(pid, 3, until={PlanState.AWAITING_APPROVAL, PlanState.REFUSED})
    await orch.approve(pid, "op")
    return await orch.wait(pid, timeout)


def rec(robot, status="success", dur=10.0, code=None, kind="on"):
    return Record(robot=robot, kind=kind, status=status, duration_s=dur, started=True, code=code, epoch=1.0)


def said(hub, kind):
    return [e["text"] for e in hub.of("say") if e["kind"] == kind]


@pytest.mark.anyio
async def test_default_policy_first_idle_and_no_extra_voice():
    orch, hub = make(fakes(goals=TWO))
    plan = await run(orch)
    assert plan.state == PlanState.DONE and [plan.nodes[g].robot for g in ("g1", "g2")] == ["a", "b"]
    assert {plan.nodes[g].choice.why for g in plan.nodes} == {"first idle"}
    assert said(hub, "goal_chosen") == [] and said(hub, "robot_unreliable") == []
    assert orch.assign.facts(0.0, {}) is None                  # the scheduler gets nothing measured by default


@pytest.mark.anyio
async def test_history_is_fed_from_every_outcome_and_shown_per_robot():
    orch, _ = make(fakes(goals=TWO, a={"latency": 0.02}))
    await run(orch)
    recs = orch.assign.history.records()
    assert {(r.robot, r.kind, r.status, r.started) for r in recs} == {("a", "on", "success", True), ("b", "on", "success", True)}
    assert all(r.epoch > 1e9 for r in recs)                    # wall-clock epoch, not the monotonic clock
    view = {r["id"]: r for r in orch.robots_view()}
    assert view["a"]["est_s"]["on"] >= 0.02 and view["a"]["health"]["on"]["state"] == "neutral"


@pytest.mark.anyio
async def test_empty_history_earliest_finish_behaves_like_first_idle():
    orch, _ = make(fakes(goals=TWO), assign="earliest_finish")
    plan = await run(orch)
    assert [plan.nodes[g].robot for g in ("g1", "g2")] == ["a", "b"] and plan.nodes["g1"].choice.mode == "first_idle"


@pytest.mark.anyio
async def test_earliest_finish_picks_the_robot_with_the_smaller_measured_time_and_says_so():
    orch, hub = make(fakes(), assign="earliest_finish")
    for r in (rec("a", dur=90.0), rec("b", dur=60.0)):
        orch.assign.history.add(r)
    plan = await run(orch)
    assert plan.nodes["g1"].robot == "b" and plan.nodes["g1"].choice.why == "earliest finish 60 s vs 90 s"
    assert said(hub, "goal_chosen") == ["Robot b takes it: it should finish first (about 60 s)."] and hub.of("voice_error") == []
    assert orch.plan_view(plan)["goals"][0]["choice"]["est_s"] == 60.0
    assert any(e["event"] == "goal_state" and e["choice"] and e["choice"]["mode"] == "earliest_finish" for e in hub.of("goal_state"))


@pytest.mark.anyio
async def test_failures_accrue_from_real_outcomes_then_the_robot_is_avoided():
    orch, hub = make(fakes(a={"outcomes": {"g1": BAD}}), avoid_failing=True)
    for _ in range(2):
        assert (await run(orch)).nodes["g1"].robot == "a"        # neutral below K = 2
    assert orch.assign.history.recent_failures("a", "on", 2)
    third = await run(orch)
    assert third.nodes["g1"].robot == "b" and third.nodes["g1"].choice.avoided == ["a"]
    assert said(hub, "robot_unreliable") == ["Robot a failed its last 2 on goals, so I give it such goals last."]
    assert hub.of("voice_error") == [] and said(hub, "goal_started")
    assert {r["id"]: r["health"]["on"]["state"] for r in orch.robots_view()}["a"] == "failing"


@pytest.mark.anyio
async def test_failing_robot_alone_gets_the_goal_with_a_warning_and_one_voice_line():
    orch, hub = make(fakes("a"), avoid_failing=True)
    for _ in range(2):
        orch.assign.history.add(rec("a", "failed", code="slip"))
    plan = await run(orch)
    assert plan.nodes["g1"].robot == "a" and any("failed its last 2 on goals and no other feasible robot" in w for w in plan.warnings)
    assert len(said(hub, "robot_unreliable")) == 1 and hub.of("voice_error") == []


@pytest.mark.anyio
async def test_a_later_success_clears_the_avoidance():
    orch, _ = make(fakes(), avoid_failing=True)
    for r in (rec("a", "failed", code="x"), rec("a", "failed", code="x"), rec("a")):
        orch.assign.history.add(r)
    assert (await run(orch)).nodes["g1"].robot == "a"


@pytest.mark.anyio
async def test_avoid_failing_off_ignores_failures():
    orch, _ = make(fakes())
    for _ in range(3):
        orch.assign.history.add(rec("a", "failed", code="x"))
    assert (await run(orch)).nodes["g1"].robot == "a"


@pytest.mark.anyio
async def test_user_stop_and_refusal_are_recorded_but_do_not_count():
    orch, _ = make(fakes("a"), avoid_failing=True)
    orch.assign.history.add(Record("a", "on", "failed", 0.0, False, "busy", 1.0))
    orch.assign.history.add(Record("a", "on", "aborted", 3.0, True, "stopped", 1.0))
    assert not orch.assign.history.recent_failures("a", "on", 1) and len(orch.assign.history.records()) == 2


@pytest.mark.anyio
async def test_history_persists_across_managers(tmp_path):
    f = tmp_path / "hist.json"
    orch, _ = make(fakes(a={"latency": 0.02}), history_path=str(f))
    await run(orch)
    assert json.loads(f.read_text())["source"] == "measured by robot_fleet"
    again, _ = make(fakes(), history_path=str(f))
    assert again.assign.history.median_duration("a", "on", 5) >= 0.02


@pytest.mark.anyio
async def test_corrupt_history_file_is_ignored_and_the_manager_runs(tmp_path):
    f = tmp_path / "hist.json"
    f.write_text("###")
    orch, _ = make(fakes(), history_path=str(f))
    assert orch.assign.view()["warnings"] and (await run(orch)).state == PlanState.DONE


def test_api_history_and_robot_views():
    orch, _ = make(fakes(goals=TWO))
    orch.assign.history.add(rec("a", dur=12.0))
    with TestClient(create_app(orch)) as client:
        h = client.get("/fleet/history").json()
        assert h["source"] == "measured by robot_fleet" and h["records"][0]["robot"] == "a" and h["warnings"] == []
        a = next(r for r in client.get("/fleet/robots").json() if r["id"] == "a")
        assert a["est_s"] == {"on": 12.0} and a["health"]["on"]["state"] == "neutral"
        b = next(r for r in client.get("/fleet/robots").json() if r["id"] == "b")
        assert b["est_s"] == {} and b["health"] == {}


def test_api_empty_history():
    orch, _ = make(fakes())
    with TestClient(create_app(orch)) as client:
        assert client.get("/fleet/history").json()["records"] == []
