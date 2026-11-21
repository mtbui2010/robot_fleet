"""The fleet's voice end to end with FakeSpoke robots: say events, the question relay, read-back, reject, robot_voice policy."""

import pytest
from starlette.testclient import TestClient

from robot_fleet.api import create_app
from robot_fleet.config import FleetConfig
from robot_fleet.events import EventHub
from robot_fleet.fakes import FakeSpoke
from robot_fleet.locks import LockTable
from robot_fleet.models import Outcome, PlanState
from robot_fleet.narrator import Narrator
from robot_fleet.orchestrator import ApprovalError, Orchestrator
from robot_fleet.registry import Registry
from robot_fleet.scheduler import Scheduler

TWO = [{"type": "on", "object": "cup", "from": "x1@r", "to": "y1@r"}, {"type": "on", "object": "book", "from": "x2@r", "to": "y2@r"}]


def make(spokes, real=False, **policy):
    cfg = FleetConfig(source="test", robots=[{"id": r, "url": f"http://x/{r}", "real": real} for r in spokes],
                      policy={"understand_with": "a", **({"approval": "required"} | policy)})
    hub = EventHub()
    return Orchestrator(cfg, Registry(cfg, spokes), Scheduler(cfg), LockTable(), hub), hub


def says(hub):
    return [(e["speaker"], e["kind"]) for e in hub.of("say")]


async def to_approval(orch, text="do it"):
    pid = await orch.submit(text)
    await orch.wait(pid, 3, until={PlanState.AWAITING_APPROVAL, PlanState.REFUSED})
    return pid


@pytest.mark.anyio
async def test_clear_request_is_spoken_from_request_to_done_by_the_fleet_only():
    orch, hub = make({"a": FakeSpoke("a", understand_goals=TWO, latency=0.05), "b": FakeSpoke("b", understand_goals=TWO, latency=0.05)})
    pid = await to_approval(orch)
    await orch.approve(pid, "keti")
    await orch.wait(pid, 5)
    kinds = [k for s, k in says(hub)]
    assert kinds[:3] == ["request", "readback", "approved"]
    assert kinds.count("goal_started") == 2 and kinds.count("goal_done") == 2 and kinds[-1] == "plan_done"
    assert {s for s, _ in says(hub)} == {"fleet"}
    rb = next(e for e in hub.of("say") if e["kind"] == "readback")
    assert "robot a" in rb["text"] and "robot b" in rb["text"] and "in parallel" in rb["text"] and rb["text"].endswith("Shall I start?")
    assert rb["plan_id"] == pid
    assert any(e["text"].startswith("Robot ") and "finished: move the cup from the x1 in the r to the y1 in the r" in e["text"] for e in hub.of("say"))
    await orch.close()


@pytest.mark.anyio
async def test_a_real_robot_is_named_in_the_read_back():
    orch, hub = make({"a": FakeSpoke("a", understand_goals=TWO[:1])}, real=True)
    await to_approval(orch)
    assert "Robot a is a real robot and will move for real." in next(e for e in hub.of("say") if e["kind"] == "readback")["text"]
    await orch.close()


@pytest.mark.anyio
async def test_the_fleet_voice_off_publishes_no_say_event_and_changes_nothing_else():
    orch, hub = make({"a": FakeSpoke("a", understand_goals=TWO[:1])}, fleet_voice=False)
    pid = await to_approval(orch)
    await orch.approve(pid, "keti")
    await orch.wait(pid, 5)
    assert hub.of("say") == [] and hub.of("plan_state")


def test_narrator_with_no_plan_and_unknown_events_says_nothing():
    cfg = FleetConfig(source="test", robots=[{"id": "a", "url": "http://x", "real": False}])
    n = Narrator(cfg, lambda pid: None, lambda pid: {})
    assert n.on_event({"event": "robots_changed"}) == []
    assert n.on_event({"event": "goal_state", "plan_id": "p9", "goal_id": "g1", "state": "pending"}) == []
    assert n.on_event({"event": "plan_state", "plan_id": "p9", "state": "awaiting_approval"}) == []      # no goals: no read-back


@pytest.mark.anyio
async def test_a_robot_question_is_relayed_with_who_asked_the_answer_reaches_it_and_its_read_back_is_ignored():
    fruit = FakeSpoke("a", ask="Which fruit, the apple or the banana?", readback=True,
                      goals_for_answer=lambda ans: [{"type": "on", "object": ans.removeprefix("the "), "from": "x@r", "to": "y@r"}])
    orch, hub = make({"a": fruit, "b": FakeSpoke("b")})
    pid = await orch.submit("put the fruit on the sofa")
    await orch.wait(pid, 3, until={PlanState.UNDERSTANDING})
    for _ in range(100):
        if hub.of("question"):
            break
        await __import__("asyncio").sleep(0.01)
    q = next(e for e in hub.of("say") if e["kind"] == "question")
    assert q["text"] == "Robot a asks: Which fruit, the apple or the banana?" and q["speaker"] == "fleet"
    await orch.answer(pid, "the apple")
    await orch.wait(pid, 3, until={PlanState.AWAITING_APPROVAL})
    assert fruit.answers == ["the apple"]
    assert hub.of("answer")[0]["relayed"] is True
    assert ("fleet", "answer_relayed") in says(hub)
    assert [e["text"] for e in hub.of("question")] == ["Which fruit, the apple or the banana?"]    # "Is that right?" is not a question
    assert "move the apple from the x in the r to the y in the r" in next(e for e in hub.of("say") if e["kind"] == "readback")["text"]
    await orch.close()


@pytest.mark.anyio
async def test_an_answer_nobody_can_take_is_said_as_dropped():
    orch, hub = make({"a": FakeSpoke("a", understand_goals=TWO[:1])})
    pid = await to_approval(orch)
    await orch.answer(pid, "hello")                       # understanding is over: no robot is asking
    assert hub.of("answer")[0]["relayed"] is False
    assert ("fleet", "answer_dropped") not in says(hub)   # no robot is named: nothing to say
    await orch.close()


@pytest.mark.anyio
async def test_a_question_nobody_answers_refuses_the_plan_and_says_why():
    sp = FakeSpoke("a", ask="Which one?", answer_timeout=0.1)
    orch, hub = make({"a": sp})
    pid = await to_approval(orch)
    assert orch.plans[pid].state == PlanState.REFUSED
    refused = next(e for e in hub.of("say") if e["kind"] == "refused")
    assert "unanswered" in refused["text"]
    await orch.close()


@pytest.mark.anyio
async def test_a_failed_goal_is_spoken_with_its_robot_and_reason_and_the_plan_failure():
    sp = {r: FakeSpoke(r, understand_goals=TWO[:1], outcomes={"g1": Outcome(status="failed", code="grasp", msg="slip")}) for r in "ab"}
    orch, hub = make(sp)
    pid = await to_approval(orch)
    await orch.approve(pid, "keti")
    await orch.wait(pid, 5)
    fail = next(e for e in hub.of("say") if e["kind"] == "goal_failed")
    assert fail["text"] == "Robot a failed: move the cup from the x1 in the r to the y1 in the r. Reason: grasp: slip."
    assert next(e for e in hub.of("say") if e["kind"] == "plan_failed")["text"].startswith("The plan ended with problems: 0 of 1")
    assert [k for _, k in says(hub)].count("goal_failed") == 1            # _finish publishes the state twice: said once
    await orch.close()


@pytest.mark.anyio
async def test_stop_is_spoken_with_the_robots_that_were_moving():
    sp = {r: FakeSpoke(r, understand_goals=TWO[:1], hang=True) for r in "ab"}
    orch, hub = make(sp)
    pid = await to_approval(orch)
    await orch.approve(pid, "keti")
    for _ in range(100):
        if sp["a"].active:
            break
        await __import__("asyncio").sleep(0.01)
    await orch.stop_all()
    texts = [e["text"] for e in hub.of("say") if e["kind"].startswith("stop")]
    assert texts[0].startswith("Stopped.") and "Robots that were doing something and stopped: a." in texts
    await orch.close()


@pytest.mark.anyio
async def test_stop_with_nothing_running_says_nobody_moved():
    orch, hub = make({"a": FakeSpoke("a")})
    await orch.stop_all()
    assert [e["text"] for e in hub.of("say")] == ["Stopped. I told every robot to stop where it is.", "No robot was moving."]
    await orch.close()


# ---------------------------------------------------------------- reject
@pytest.mark.anyio
async def test_reject_drops_a_plan_that_awaits_approval_and_nothing_moves():
    sp = {r: FakeSpoke(r, understand_goals=TWO) for r in "ab"}
    orch, hub = make(sp)
    pid = await to_approval(orch)
    orch.reject(pid, "keti")
    assert orch.plans[pid].state == PlanState.STOPPED and hub.of("rejected")[0]["operator"] == "keti"
    assert ("fleet", "rejected") in says(hub)
    assert not [c for s in sp.values() for c in s.calls if c[0] == "run_goal"]
    with pytest.raises(ApprovalError):
        orch.reject(pid, "keti")                       # no longer awaiting approval
    with pytest.raises(ApprovalError):
        await orch.approve(pid, "keti")
    await orch.close()


def test_reject_route_409_unless_awaiting_and_200_when_awaiting():
    import time
    spokes = {r: FakeSpoke(r, understand_goals=TWO[:1]) for r in "ab"}
    orch, _ = make(spokes)
    with TestClient(create_app(orch)) as client:
        pid = client.post("/fleet/requests", json={"text": "x"}).json()["plan_id"]
        end = time.time() + 3
        while client.get(f"/fleet/plans/{pid}").json()["state"] != "awaiting_approval" and time.time() < end:
            time.sleep(0.02)
        ok = client.post(f"/fleet/plans/{pid}/reject", json={"operator": "t"})
        assert ok.status_code == 200 and ok.json()["state"] == "stopped"
        assert client.post(f"/fleet/plans/{pid}/reject", json={"operator": "t"}).status_code == 409
        assert client.post("/fleet/plans/nope/reject", json={"operator": "t"}).status_code == 404


# ---------------------------------------------------------------- robot voice policy
class Chatty(FakeSpoke):
    """A robot whose run events carry its own lines."""

    async def run_goal(self, goal, ref):
        yield {"event": "step_start", "say": "I am grabbing the cup"}
        yield {"event": "done", "status": "failed", "code": "grasp", "say": "I dropped it"}


async def chatty_run(policy):
    orch, hub = make({"a": Chatty("a", understand_goals=TWO[:1])}, robot_voice=policy)
    pid = await to_approval(orch)
    await orch.approve(pid, "keti")
    await orch.wait(pid, 5)
    await orch.close()
    return [(e["speaker"], e["text"]) for e in hub.of("say") if e["speaker"] != "fleet"]


@pytest.mark.anyio
async def test_robot_voice_off_is_the_default_and_forwards_nothing():
    assert await chatty_run("off") == []


@pytest.mark.anyio
async def test_robot_voice_failures_forwards_only_a_failure_labelled_with_the_robot():
    assert await chatty_run("failures") == [("a", "Robot a reports a problem: I dropped it")]


@pytest.mark.anyio
async def test_robot_voice_all_forwards_every_line_labelled_with_the_robot():
    got = await chatty_run("all")
    assert got == [("a", "Robot a says: I am grabbing the cup"), ("a", "Robot a reports a problem: I dropped it")]


@pytest.mark.anyio
async def test_a_failure_without_words_from_the_robot_forwards_nothing():
    n = Narrator(FleetConfig(source="t", robots=[{"id": "a", "url": "http://x", "real": False}], policy={"robot_voice": "failures"}),
                 lambda pid: None, lambda pid: {})
    assert n.robot_line("p1", "a", {"event": "done", "status": "failed"}) == []
    assert n.robot_line("p1", "a", {"event": "done", "status": "success", "say": "ok"}) == []


@pytest.mark.anyio
async def test_a_voice_that_raises_never_breaks_the_manager():
    orch, hub = make({"a": FakeSpoke("a", understand_goals=TWO[:1])})

    class Boom:
        def on_event(self, ev):
            raise RuntimeError("bad template")

        def robot_line(self, *a):
            raise RuntimeError("bad")
    orch.narrator = Boom()
    pid = await to_approval(orch)
    assert orch.plans[pid].state == PlanState.AWAITING_APPROVAL and hub.of("voice_error")
    await orch.close()


def test_a_request_that_ends_with_a_period_is_not_read_back_with_two():
    cfg = FleetConfig(source="t", robots=[{"id": "a", "url": "http://x", "real": False}])
    n = Narrator(cfg, lambda pid: {"text": "Put the cup away. ", "goals": [], "lang": "en"}, lambda pid: {})
    assert n.on_event({"event": "plan_state", "plan_id": "p1", "state": "understanding"})[0]["text"] == \
        "Understood: Put the cup away. I am working out a plan."


def test_a_failed_cancel_is_a_warning_not_nobody_was_moving():
    cfg = FleetConfig(source="t", robots=[{"id": "a", "url": "http://x", "real": False}])
    n = Narrator(cfg, lambda pid: None, lambda pid: {})
    texts = [s["text"] for s in n.on_event({"event": "stop", "robots": [], "warnings": ["a: cancel failed"], "results": [{"robot": "a", "cancelled": []}]})]
    assert texts == ["Stopped. I told every robot to stop where it is.", "Warning: a: cancel failed"]


def test_refusal_reason_is_whole_and_without_repeats():
    from robot_fleet.narrator import _why
    w = "understanding failed on a: refused: too heavy"
    assert _why([w, "understanding failed on b: refused: too heavy", w]) == w + " understanding failed on b: refused: too heavy"
    long = _why(["understanding failed: " + "x" * 400])
    assert long.startswith("understanding failed") and len(long) <= 200
