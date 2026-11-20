"""HttpSpoke against a tiny fake robot app served by uvicorn on a random localhost port."""

import socket
import threading
import time

import pytest
import uvicorn
from fastapi import FastAPI, WebSocket

from robot_fleet.models import Goal
from robot_fleet.spoke import HttpSpoke

STATE = {"script": [], "cancel": {"ok": True, "cancelled": ["r1"], "errors": {}}, "first": None}


def _app():
    app = FastAPI()

    @app.get("/robot/manifest")
    def manifest():
        return {"robot": "kc", "version": "1.2", "plan_actions": ["MoveTo", "Pick"],
                "capabilities": {}, "places": ["table@living room"], "site": "lab"}

    @app.get("/runs")
    def runs():
        return {"active": "r9", "runs": [{"run_id": "r9", "state": "running"}]}

    @app.get("/runs/{run_id}")
    def run(run_id: str):
        return {"run_id": run_id, "state": "done", "outcome": "success"}

    @app.post("/agent/cancel")
    def cancel():
        return STATE["cancel"]

    @app.websocket("/ws/agent")
    async def ws(w: WebSocket):
        await w.accept()
        STATE["first"] = await w.receive_json()
        for ev in STATE["script"]:
            await w.send_json(ev)
        await w.close()

    return app


@pytest.fixture(scope="module")
def robot_url():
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


@pytest.fixture
def dead_url():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return f"http://127.0.0.1:{port}"


G = Goal(type="on", object="cup", to="table")
REF = {"plan_id": "p1", "goal_id": "g1", "attempt": 1, "hash": "h"}


async def _all(agen):
    return [e async for e in agen]


@pytest.mark.anyio
async def test_manifest_and_status(robot_url):
    sp = HttpSpoke("a", robot_url)
    info = await sp.manifest()
    assert info.id == "a" and info.version == "1.2" and info.plan_actions == ["MoveTo", "Pick"]
    assert info.places == ["table@living room"] and info.site == "lab"
    assert await sp.status() == {"reachable": True, "active_run": "r9"}


@pytest.mark.anyio
async def test_run_success(robot_url):
    STATE["script"] = [{"event": "step", "n": 1}, {"event": "done", "status": "success"}]
    evs = await _all(HttpSpoke("a", robot_url).run_goal(G, REF))
    assert [e["event"] for e in evs] == ["step", "done"] and evs[-1]["status"] == "success"
    f = STATE["first"]
    assert f["goals"] == [{"type": "on", "object": "cup", "from": "", "to": "table"}]
    assert f["client_ref"] == REF and f["busy"] == "refuse" and f["options"] == {"accept_goals": "1"}


@pytest.mark.anyio
async def test_run_failed(robot_url):
    STATE["script"] = [{"event": "done", "status": "failed", "code": "grasp", "msg": "slip"}]
    evs = await _all(HttpSpoke("a", robot_url).run_goal(G, REF))
    assert evs[-1]["status"] == "failed" and evs[-1]["code"] == "grasp"


@pytest.mark.anyio
async def test_busy_refusal_ends_stream(robot_url):
    STATE["script"] = [{"event": "refused", "reason": "busy"}, {"event": "step"}]
    evs = await _all(HttpSpoke("a", robot_url).run_goal(G, REF))
    assert evs == [{"event": "refused", "reason": "busy"}]


@pytest.mark.anyio
async def test_understand(robot_url):
    STATE["script"] = [{"event": "understand", "goals": [{"type": "go", "to": "x"}]},
                       {"event": "done", "status": "understood"}]
    evs = await _all(HttpSpoke("a", robot_url).understand("go to x", "en"))
    assert evs[0]["goals"] == [{"type": "go", "to": "x"}] and evs[-1]["status"] == "understood"
    assert STATE["first"]["options"]["goals_only"] == "1" and STATE["first"]["lang"] == "en"


@pytest.mark.anyio
async def test_stream_dropped_midway_is_lost(robot_url):
    STATE["script"] = [{"event": "step"}]       # socket closes without 'done'
    evs = await _all(HttpSpoke("a", robot_url).run_goal(G, REF))
    assert evs[-1]["event"] == "done" and evs[-1]["code"] == "lost"


@pytest.mark.anyio
async def test_cancel_ok_and_warning(robot_url):
    sp = HttpSpoke("a", robot_url)
    STATE["cancel"] = {"ok": True, "cancelled": ["r1"], "errors": {}}
    r = await sp.cancel()
    assert r.ok and r.cancelled == ["r1"] and r.warning == ""
    STATE["cancel"] = {"ok": True, "cancelled": [], "errors": {}}
    assert (await sp.cancel()).warning == ""            # nothing was running: no warning
    sp._running = 1                                     # a goal is running through this spoke
    assert "nothing" in (await sp.cancel()).warning
    STATE["cancel"] = {"ok": False, "cancelled": [], "errors": {"nav": "stuck"}}
    r = await sp.cancel()
    assert not r.ok and r.errors == {"nav": "stuck"} and r.warning


@pytest.mark.anyio
async def test_unreachable(dead_url):
    sp = HttpSpoke("a", dead_url, http_timeout=1, connect_timeout=1)
    with pytest.raises(Exception):
        await sp.manifest()
    st = await sp.status()
    assert st["reachable"] is False and st["active_run"] is None
    r = await sp.cancel()
    assert not r.ok and r.warning
    evs = await _all(sp.run_goal(G, REF))
    assert evs[0]["event"] == "refused" and evs[0]["reason"] == "unreachable"


@pytest.mark.anyio
async def test_both_calls_name_the_planner_that_runs_the_assist_loop(robot_url):
    """Without planner 'sage' the robot takes its open-loop path, ignores goals and goals_only and EXECUTES the prompt."""
    sp = HttpSpoke("a", robot_url)
    STATE["script"] = [{"event": "done", "status": "understood", "goals": []}]
    await _all(sp.understand("put the cup on the table"))
    assert STATE["first"]["planner"] == "sage" and STATE["first"]["options"]["goals_only"] == "1"
    STATE["script"] = [{"event": "done", "status": "success"}]
    await _all(sp.run_goal(G, REF))
    assert STATE["first"]["planner"] == "sage" and STATE["first"]["goals"][0]["type"] == "on"
    assert STATE["first"]["client_ref"] == REF and STATE["first"]["busy"] == "refuse"


@pytest.mark.anyio
async def test_a_duplicate_of_a_finished_run_reads_its_outcome_without_a_second_run(robot_url):
    sp = HttpSpoke("a", robot_url)
    STATE["script"] = [{"event": "duplicate", "run_id": "r7", "state": "done"}]
    evs = await _all(sp.run_goal(G, REF))
    assert [e["event"] for e in evs] == ["attached", "done"] and evs[-1]["status"] == "success" and evs[-1]["run_id"] == "r7"


@pytest.mark.anyio
async def test_a_duplicate_of_a_running_run_keeps_streaming(robot_url):
    sp = HttpSpoke("a", robot_url)
    STATE["script"] = [{"event": "duplicate", "run_id": "r7", "state": "running"}, {"event": "run_attached", "run_id": "r7"},
                       {"event": "done", "status": "success", "run_id": "r7"}]
    evs = await _all(sp.run_goal(G, REF))
    assert [e["event"] for e in evs] == ["duplicate", "run_attached", "done"]
