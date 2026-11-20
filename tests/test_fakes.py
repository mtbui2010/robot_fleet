import asyncio

import pytest

from robot_fleet.fakes import FakeSpoke
from robot_fleet.models import Goal, Outcome

G = Goal(type="on", object="cup", to="table")


async def _all(agen):
    return [e async for e in agen]


@pytest.mark.anyio
async def test_default_success_and_calls():
    s = FakeSpoke("a", places=["table@x"])
    evs = await _all(s.run_goal(G, {"goal_id": "g1", "attempt": 1}))
    assert evs[-1] == {"event": "done", "status": "success"}
    assert s.calls == [("run_goal", "g1", 1)]
    info = await s.manifest()
    assert info.id == "a" and info.places == ["table@x"] and "Pick" in info.plan_actions


@pytest.mark.anyio
async def test_scripted_failure():
    s = FakeSpoke("a", outcomes={"g2": Outcome(status="failed", code="grasp", msg="slip")})
    evs = await _all(s.run_goal(G, {"goal_id": "g2", "attempt": 1}))
    assert evs[-1]["status"] == "failed" and evs[-1]["code"] == "grasp" and evs[-1]["msg"] == "slip"


@pytest.mark.anyio
async def test_busy_refuses():
    s = FakeSpoke("a", busy=True)
    evs = await _all(s.run_goal(G, {"goal_id": "g1", "attempt": 1}))
    assert evs == [{"event": "refused", "reason": "busy"}]


@pytest.mark.anyio
async def test_hang_and_cancel_reports_active():
    s = FakeSpoke("a", hang=True)

    async def run():
        return await _all(s.run_goal(G, {"goal_id": "g1", "attempt": 1}))

    t = asyncio.create_task(run())
    await asyncio.sleep(0.05)
    assert (await s.status())["active_run"] == "g1"
    res = await s.cancel()
    assert res.ok and res.cancelled == ["g1"]
    t.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t
    assert s.active is None
    assert (await s.cancel()).cancelled == []


@pytest.mark.anyio
async def test_latency_and_understand():
    s = FakeSpoke("a", latency=0.05, understand_goals=[{"type": "go", "to": "x"}])
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    evs = await _all(s.understand("hello"))
    assert loop.time() - t0 >= 0.04
    assert evs[0]["goals"] == [{"type": "go", "to": "x"}] and evs[-1]["status"] == "understood"
    assert s.calls == [("understand", "hello")]


@pytest.mark.anyio
async def test_unreachable():
    s = FakeSpoke("a")
    s.reachable = False
    with pytest.raises(ConnectionError):
        await s.manifest()
    assert (await s.status())["reachable"] is False
    assert not (await s.cancel()).ok
