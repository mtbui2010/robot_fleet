"""API happy path with Starlette's TestClient (one portal for the whole `with`, so background tasks live)."""

import time

from starlette.testclient import TestClient

from robot_fleet.api import create_app
from robot_fleet.config import FleetConfig
from robot_fleet.events import EventHub
from robot_fleet.fakes import FakeSpoke
from robot_fleet.locks import LockTable
from robot_fleet.orchestrator import Orchestrator
from robot_fleet.registry import Registry
from robot_fleet.scheduler import Scheduler

GOALS = [{"type": "on", "object": "cup", "from": "x@r", "to": "y@r"}]


def build(hang=False, latency=0.05):
    spokes = {r: FakeSpoke(r, understand_goals=GOALS, hang=hang, latency=latency) for r in ("a", "b")}
    cfg = FleetConfig(source="test", robots=[{"id": r, "url": f"http://x/{r}", "real": False} for r in spokes],
                      policy={"understand_with": "a"})
    hub = EventHub()
    return Orchestrator(cfg, Registry(cfg, spokes), Scheduler(cfg), LockTable(), hub), spokes


def poll(client, pid, states, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        p = client.get(f"/fleet/plans/{pid}").json()
        if p["state"] in states:
            return p
        time.sleep(0.02)
    raise AssertionError(f"plan {pid} stuck in {p['state']}")


def test_happy_path_and_ws_events():
    orch, spokes = build()
    with TestClient(create_app(orch)) as client:
        robots = client.get("/fleet/robots").json()
        assert [r["id"] for r in robots] == ["a", "b"] and robots[0]["state"] == "idle"
        assert client.get("/fleet/plans").json() == []         # reading starts nothing
        with client.websocket_connect("/ws/fleet") as ws:
            assert ws.receive_json()["event"] == "hello"
            r = client.post("/fleet/requests", json={"text": "put the cup away"})
            assert r.status_code == 200
            pid = r.json()["plan_id"]
            plan = poll(client, pid, {"awaiting_approval"})
            assert plan["goals"][0]["goal_id"] == "g1" and plan["goals"][0]["robot"] == "a"
            assert not [c for s in spokes.values() for c in s.calls if c[0] == "run_goal"]
            ok = client.post(f"/fleet/plans/{pid}/approve", json={"operator": "tester"})
            assert ok.status_code == 200
            assert client.post(f"/fleet/plans/{pid}/approve", json={"operator": "tester"}).status_code == 409
            done = poll(client, pid, {"done"})
            assert done["goals"][0]["outcome"]["status"] == "success" and done["approved_by"] == "tester"
            seen = []
            while not any(e.get("event") == "plan_state" and e.get("state") == "done" for e in seen):
                seen.append(ws.receive_json())
            kinds = {e["event"] for e in seen}
            assert {"plan_state", "goal_state", "robot_state"} <= kinds
        assert client.get("/fleet/plans/nope").status_code == 404


def test_stop_and_lock_release_routes():
    orch, spokes = build(hang=True)
    with TestClient(create_app(orch)) as client:
        pid = client.post("/fleet/requests", json={"text": "go"}).json()["plan_id"]
        poll(client, pid, {"awaiting_approval"})
        client.post(f"/fleet/plans/{pid}/approve", json={"operator": "t"})
        poll(client, pid, {"running"})
        end = time.time() + 3
        while not spokes["a"].active and time.time() < end:
            time.sleep(0.02)
        stop = client.post("/fleet/stop").json()
        assert {r["robot"] for r in stop["results"]} == {"a", "b"}
        assert poll(client, pid, {"stopped"})["goals"][0]["state"] == "canceled"
        assert client.post("/fleet/locks/tbl/release").status_code == 404
        assert client.post(f"/fleet/plans/{pid}/answer", json={"text": "yes"}).status_code == 200


def test_refused_plan_and_openapi():
    orch, spokes = build()
    spokes["a"].understand_goals = []
    with TestClient(create_app(orch)) as client:
        pid = client.post("/fleet/requests", json={"text": "?"}).json()["plan_id"]
        p = poll(client, pid, {"refused"})
        assert p["warnings"]
        assert client.post(f"/fleet/plans/{pid}/approve", json={"operator": "t"}).status_code == 409
        paths = client.get("/openapi.json").json()["paths"]
        assert "/fleet/plans/{plan_id}/approve" in paths and "/fleet/stop" in paths
        cors = client.options("/fleet/robots", headers={"Origin": "http://localhost:3000",
                                                        "Access-Control-Request-Method": "GET"})
        assert cors.headers["access-control-allow-origin"] == "http://localhost:3000"
