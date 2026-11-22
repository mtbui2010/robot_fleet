"""policy.relay_run_questions: a question a robot asks WHILE it runs a goal reaches the person and the answer goes back (FakeSpoke),
and over a real socket (HttpSpoke against a small websocket app)."""

import asyncio
import socket
import threading
import time

import pytest
import uvicorn
from fastapi import FastAPI, WebSocket

from robot_fleet.config import FleetConfig
from robot_fleet.events import EventHub
from robot_fleet.fakes import FakeSpoke
from robot_fleet.locks import LockTable
from robot_fleet.models import Goal, PlanState
from robot_fleet.orchestrator import Orchestrator
from robot_fleet.registry import Registry
from robot_fleet.scheduler import Scheduler
from robot_fleet.spoke import HttpSpoke

GOAL = {"type": "on", "object": "pex pipe", "from": "", "to": "wall_north"}
Q = "Is the measured clip position right? Use it?"


def rig(relay, **kw):
    cfg = FleetConfig(source="test", robots=[{"id": "a", "url": "http://x/a", "real": False}],
                      policy={"understand_with": "a", "relay_run_questions": relay})
    sp = FakeSpoke("a", understand_goals=[GOAL], run_ask=Q, answer_timeout=3.0, **kw)
    hub = EventHub()
    return Orchestrator(cfg, Registry(cfg, {"a": sp}), Scheduler(cfg), LockTable(), hub), sp, hub


async def started(orch, hub):
    pid = await orch.submit("pipe on the north wall")
    await orch.wait(pid, 5, until={PlanState.AWAITING_APPROVAL})
    await orch.approve(pid, "user")
    return pid


async def until(cond, secs=3.0):
    end = time.monotonic() + secs
    while time.monotonic() < end and not cond():
        await asyncio.sleep(0.02)
    assert cond()


@pytest.mark.anyio
async def test_a_question_during_a_goal_is_relayed_and_the_answer_goes_back():
    orch, sp, hub = rig(True)
    pid = await started(orch, hub)
    await until(lambda: hub.of("question"))
    q = hub.of("question")[0]
    assert q["robot"] == "a" and q["text"] == Q and q["goal_id"] == "g1" and q["plan_id"] == pid
    assert [e["text"] for e in hub.of("say") if e["kind"] == "question"] == [f"Robot a asks: {Q}"]      # the fleet's voice
    await orch.answer(pid, "Yes. Use the measured clip positions.")
    assert sp.run_answers == ["Yes. Use the measured clip positions."]
    assert hub.of("answer")[0]["relayed"] is True and hub.of("answer")[0]["robot"] == "a"
    assert any(e["kind"] == "answer_relayed" for e in hub.of("say"))
    assert (await orch.wait(pid, 5)).state == PlanState.DONE
    await orch.close()


@pytest.mark.anyio
async def test_the_listen_event_after_the_clarify_is_not_a_second_question():
    orch, sp, hub = rig(True, run_ask_listen=True)
    pid = await started(orch, hub)
    await until(lambda: hub.of("question"))
    await asyncio.sleep(0.2)
    assert len(hub.of("question")) == 1
    await orch.answer(pid, "yes")
    assert (await orch.wait(pid, 5)).state == PlanState.DONE
    await orch.close()


@pytest.mark.anyio
async def test_default_off_the_manager_does_not_see_run_questions():
    orch, sp, hub = rig(False)
    pid = await started(orch, hub)
    await asyncio.sleep(0.3)
    assert hub.of("question") == []                                  # as before: nothing is relayed
    await orch.answer(pid, "yes")
    assert hub.of("answer")[0]["relayed"] is False and sp.run_answers == []
    await orch.stop_all()
    await orch.close()


@pytest.mark.anyio
async def test_an_answer_with_no_question_waiting_is_not_relayed_and_a_finished_goal_forgets_its_question():
    orch, sp, hub = rig(True)
    pid = await started(orch, hub)
    await until(lambda: hub.of("question"))
    await orch.answer(pid, "yes")
    await orch.wait(pid, 5)
    await orch.answer(pid, "again")                                  # nothing waits any more
    assert hub.of("answer")[-1]["relayed"] is False
    await orch.close()


@pytest.mark.anyio
async def test_two_robots_ask_the_oldest_question_gets_the_first_answer():
    cfg = FleetConfig(source="test", robots=[{"id": r, "url": f"http://x/{r}", "real": False} for r in "ab"],
                      places={"wn": {"a": "wall_north"}, "ws": {"b": "wall_south"}}, per_robot_objects=["pex pipe"],
                      policy={"understand_with": "a", "relay_run_questions": True})
    goals = [GOAL, {**GOAL, "to": "wall_south"}]
    sa = FakeSpoke("a", understand_goals=goals, run_ask="question A", latency=0.0, answer_timeout=3.0)
    sb = FakeSpoke("b", understand_goals=goals, run_ask="question B", latency=0.3, answer_timeout=3.0)
    hub = EventHub()
    orch = Orchestrator(cfg, Registry(cfg, {"a": sa, "b": sb}), Scheduler(cfg), LockTable(), hub)
    pid = await orch.submit("both walls")
    await orch.wait(pid, 5, until={PlanState.AWAITING_APPROVAL})
    await orch.approve(pid, "user")
    await until(lambda: len(hub.of("question")) == 2)
    assert [e["robot"] for e in hub.of("question")] == ["a", "b"]
    await orch.answer(pid, "first")
    await orch.answer(pid, "second")
    assert sa.run_answers == ["first"] and sb.run_answers == ["second"]
    assert (await orch.wait(pid, 5)).state == PlanState.DONE
    await orch.close()


# ---- the spoke over a real socket
SEEN: dict = {"got": [], "first": None}


def _app():
    app = FastAPI()

    @app.websocket("/ws/agent")
    async def ws(w: WebSocket):
        await w.accept()
        SEEN["first"] = await w.receive_json()
        await w.send_json({"event": "step_start", "index": 0})
        await w.send_json({"event": "clarify", "question": Q, "round": 0, "kind": "bt_goal"})
        SEEN["got"].append(await w.receive_json())
        await w.send_json({"event": "done", "status": "success"})
        await w.close()

    return app


@pytest.fixture(scope="module")
def url():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    server = uvicorn.Server(uvicorn.Config(_app(), host="127.0.0.1", port=port, log_level="error"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    t.join(5)


@pytest.mark.anyio
async def test_httpspoke_answer_run_goes_back_on_the_goal_socket(url):
    sp = HttpSpoke("a", url, relay_run_questions=True)
    assert await sp.answer_run("early") is False                     # nothing open yet
    evs = []
    async for ev in sp.run_goal(Goal.model_validate(GOAL), {"plan_id": "t-p1", "goal_id": "g1", "attempt": 1, "hash": "h"}):
        evs.append(ev["event"])
        if ev["event"] == "clarify":
            assert await sp.answer_run("Yes. Use the measured clip positions.") is True
    assert SEEN["got"] == [{"text": "Yes. Use the measured clip positions."}]
    assert evs == ["step_start", "clarify", "done"]
    assert await sp.answer_run("late") is False                      # closed again


@pytest.mark.anyio
async def test_httpspoke_default_keeps_a_goal_socket_read_only(url):
    sp = HttpSpoke("a", url)                                         # relay_run_questions False
    async for ev in sp.run_goal(Goal.model_validate(GOAL), {"plan_id": "t-p2", "goal_id": "g1", "attempt": 1, "hash": "h"}):
        if ev["event"] == "clarify":
            assert await sp.answer_run("x") is False
            break
