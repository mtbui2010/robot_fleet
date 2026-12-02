"""Runtime fleet editing through the API: add, edit, delete, refusals, write-back, events, scheduler pick-up."""

import time

from starlette.testclient import TestClient

from robot_fleet.api import create_app
from robot_fleet.config import FleetConfig, load
from robot_fleet.events import EventHub
from robot_fleet.fakes import FakeSpoke
from robot_fleet.locks import LockTable
from robot_fleet.models import Goal, GoalNode, GoalState, Plan
from robot_fleet.orchestrator import Orchestrator
from robot_fleet.registry import Registry
from robot_fleet.scheduler import Scheduler

TWO_GOALS = [{"type": "on", "object": "cup", "from": "x@r", "to": "y@r"},
             {"type": "on", "object": "plate", "from": "z@r", "to": "w@r"}]


def build(robots=("a",), real=False, policy=None, goals=TWO_GOALS, hang=("a",), places=None, exclusive=()):
    spokes = {r: FakeSpoke(r, understand_goals=goals, hang=r in hang, latency=0.02) for r in robots}
    cfg = FleetConfig(source="test", robots=[{"id": r, "url": f"http://x/{r}", "real": real} for r in robots],
                      places=places or {}, exclusive=list(exclusive), policy={"understand_with": "a", **(policy or {})})
    reg = Registry(cfg, spokes, make_spoke=lambda rid, url: FakeSpoke(rid))
    return Orchestrator(cfg, reg, Scheduler(cfg), LockTable(), EventHub()), spokes


def poll(client, pid, ok, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        p = client.get(f"/fleet/plans/{pid}").json()
        if ok(p):
            return p
        time.sleep(0.02)
    raise AssertionError(f"plan {pid} never reached the wanted state: {p}")


def run_plan(client):
    pid = client.post("/fleet/requests", json={"text": "two things"}).json()["plan_id"]
    poll(client, pid, lambda p: p["state"] == "awaiting_approval")
    client.post(f"/fleet/plans/{pid}/approve", json={"operator": "t"})
    return pid


def put(client, rid, **body):
    return client.put(f"/fleet/robots/{rid}", json=body)


def test_get_config_shape_and_memory_only_flag():
    orch, _ = build(("a", "b"), places={"tbl": {"a": "t@a", "b": "t@b"}}, exclusive=["tbl"], hang=())
    with TestClient(create_app(orch)) as client:
        c = client.get("/fleet/config").json()
        assert set(c) == {"robots", "places", "exclusive", "policy", "persisted"}
        assert c["robots"] == [{"id": "a", "url": "http://x/a", "real": False}, {"id": "b", "url": "http://x/b", "real": False}]
        assert c["places"] == {"tbl": {"a": "t@a", "b": "t@b"}} and c["exclusive"] == ["tbl"]
        assert c["policy"]["approval"] == "required" and c["persisted"] is False


def test_edit_routes_off_nothing_changes_without_calls():
    orch, _ = build(("a", "b"), hang=())
    with TestClient(create_app(orch)) as client:
        assert [r["id"] for r in client.get("/fleet/robots").json()] == ["a", "b"]
        assert client.get("/fleet/config").status_code == 200
    assert orch.sink.of("robots_changed") == []


def test_add_robot_view_places_and_event():
    orch, _ = build(("a",), places={"tbl": {"a": "t@a"}}, hang=())
    with TestClient(create_app(orch)) as client:
        r = put(client, "n1", url="http://x/n1", real=False, places={"tbl": "t@n1"})
        assert r.status_code == 200
        v = r.json()
        assert v["id"] == "n1" and v["url"] == "http://x/n1" and v["real"] is False and v["persisted"] is False
        assert v["state"] in ("idle", "lost") and "manifest" in v and "active_goal" in v
        assert client.get("/fleet/config").json()["places"]["tbl"] == {"a": "t@a", "n1": "t@n1"}
        assert [x["id"] for x in client.get("/fleet/robots").json()] == ["a", "n1"]
        ev = orch.sink.of("robots_changed")
        assert len(ev) == 1 and ev[0]["change"] == "added" and ev[0]["id"] == "n1"
        assert [x["id"] for x in ev[0]["robots"]] == ["a", "n1"]


def test_edit_robot_changes_url_and_real_and_event():
    orch, spokes = build(("a", "b"), hang=())
    old = orch.registry.spokes["b"]
    with TestClient(create_app(orch)) as client:
        r = put(client, "b", url="http://x/b2", real=True)
        assert r.status_code == 200 and r.json()["url"] == "http://x/b2" and r.json()["real"] is True
        cfg = client.get("/fleet/config").json()
        assert [x["id"] for x in cfg["robots"]] == ["a", "b"] and cfg["robots"][1]["real"] is True
        assert orch.registry.spokes["b"] is not old                      # a new url builds a new spoke
        assert orch.sink.of("robots_changed")[0]["change"] == "edited"
        same = orch.registry.spokes["b"]
        put(client, "b", url="http://x/b2", real=False)
        assert orch.registry.spokes["b"] is same                         # the same url keeps the spoke


def test_put_without_real_or_with_bad_body_is_422():
    orch, _ = build(("a",), hang=())
    with TestClient(create_app(orch)) as client:
        assert put(client, "n", url="http://x/n").status_code == 422              # real is not stated
        assert put(client, "n", url="http://x/n", real=None).status_code == 422
        assert put(client, "n", url="not a url", real=False).status_code == 422
        assert put(client, "Bad Id", url="http://x/n", real=False).status_code == 422
        assert put(client, "n", url="http://x/n", real=False, places={"tbl": ""}).status_code == 422
        assert [r["id"] for r in client.get("/fleet/config").json()["robots"]] == ["a"]
    assert orch.sink.of("robots_changed") == []


def test_real_robot_with_auto_approval_is_refused_and_nothing_changes():
    orch, _ = build(("a",), policy={"approval": "auto"}, hang=())
    with TestClient(create_app(orch)) as client:
        r = put(client, "n", url="http://x/n", real=True)
        assert r.status_code == 422 and "auto" in r.json()["detail"]
        assert put(client, "a", url="http://x/a", real=True).status_code == 422
        assert client.get("/fleet/config").json()["robots"] == [{"id": "a", "url": "http://x/a", "real": False}]
        assert put(client, "n", url="http://x/n", real=False).status_code == 200


def test_delete_robot_and_unknown_is_404():
    orch, _ = build(("a", "b"), places={"tbl": {"a": "t@a", "b": "t@b"}}, hang=())
    with TestClient(create_app(orch)) as client:
        assert client.delete("/fleet/robots/zz").status_code == 404
        r = client.delete("/fleet/robots/b")
        assert r.status_code == 200 and r.json() == {"id": "b", "persisted": False, "warnings": []}
        assert [x["id"] for x in client.get("/fleet/robots").json()] == ["a"]
        assert client.get("/fleet/config").json()["places"]["tbl"] == {"a": "t@a"}
        assert "b" not in orch.registry.spokes and "b" not in orch._rstate
        ev = orch.sink.of("robots_changed")
        assert ev[-1]["change"] == "deleted" and ev[-1]["id"] == "b" and [x["id"] for x in ev[-1]["robots"]] == ["a"]


def test_delete_refused_while_a_goal_runs_and_allowed_after_stop():
    orch, spokes = build(("a", "b"), places={"tbl": {"a": "t@a", "b": "t@b"}}, exclusive=["tbl"], hang=("a", "b"),
                         goals=[{"type": "on", "object": "cup", "from": "x@r", "to": "t@a"}])
    with TestClient(create_app(orch)) as client:
        pid = run_plan(client)
        poll(client, pid, lambda p: p["goals"][0]["state"] == "running")
        busy = p = client.get(f"/fleet/plans/{pid}").json()["goals"][0]["robot"]
        r = client.delete(f"/fleet/robots/{busy}")
        assert r.status_code == 409 and f"{pid}:g1" in r.json()["detail"] and "running" in r.json()["detail"]
        assert "holds the locks" in r.json()["detail"]
        assert put(client, busy, url="http://x/elsewhere", real=False).status_code == 409   # its url cannot move now
        assert [x["id"] for x in client.get("/fleet/config").json()["robots"]] == ["a", "b"]
        other = "b" if busy == "a" else "a"
        assert client.delete(f"/fleet/robots/{other}").status_code == 200       # an idle one may go
        client.post("/fleet/stop")
        poll(client, pid, lambda p: p["state"] == "stopped")
        assert client.delete(f"/fleet/robots/{busy}").status_code == 200
        assert client.get(f"/fleet/plans/{pid}").json()["goals"][0]["robot"] == busy     # the history stays


def test_robot_blockers_names_locks_held_by_a_lost_robots_goal():
    orch, _ = build(("a",), hang=())
    node = GoalNode(goal_id="g1", goal=Goal(type="go"), robot="a", state=GoalState.FAILED)
    orch.plans["p1"] = Plan(plan_id="p1", text="", nodes={"g1": node})
    assert orch.robot_blockers("a") == []
    orch.locks.try_acquire("p1:g1", ["tbl"])
    assert orch.robot_blockers("a") == ["goal p1:g1 holds the locks ['tbl']"]
    assert orch.robot_blockers("zz") == []


def test_delete_the_understanding_robot_resets_the_policy_and_says_so():
    orch, _ = build(("a", "b"), hang=())
    with TestClient(create_app(orch)) as client:
        r = client.delete("/fleet/robots/a")                              # understand_with is "a"
        assert r.status_code == 200 and "understand_with" in r.json()["warnings"][0]
        assert client.get("/fleet/config").json()["policy"]["understand_with"] == "first_idle"


def test_empty_fleet_does_nothing_and_refuses_requests():
    orch, _ = build(("a",), hang=())
    with TestClient(create_app(orch)) as client:
        assert client.delete("/fleet/robots/a").status_code == 200
        assert client.get("/fleet/robots").json() == []
        assert client.get("/fleet/config").json()["robots"] == []
        pid = client.post("/fleet/requests", json={"text": "x"}).json()["plan_id"]
        assert poll(client, pid, lambda p: p["state"] == "refused")["warnings"]


def test_persisted_yaml_round_trip(tmp_path):
    p = tmp_path / "fleet.yaml"
    p.write_text('source: "owner, 2026"\nrobots:\n  - {id: a, url: "http://x/a", real: false}\n'
                 'places:\n  tbl: {a: "table@living room"}\nexclusive: [tbl]\npolicy: {understand_with: a}\n')
    cfg = load(p)
    spokes = {"a": FakeSpoke("a")}
    reg = Registry(cfg, spokes, make_spoke=lambda rid, url: FakeSpoke(rid))
    orch = Orchestrator(cfg, reg, Scheduler(cfg), LockTable(), EventHub())
    with TestClient(create_app(orch, str(p))) as client:
        assert client.get("/fleet/config").json()["persisted"] is True
        r = put(client, "b", url="http://x/b", real=False, places={"tbl": "desk@living room"})
        assert r.status_code == 200 and r.json()["persisted"] is True
        back = load(p)
        assert back.source == "owner, 2026" and [x.id for x in back.robots] == ["a", "b"]
        assert back.places["tbl"] == {"a": "table@living room", "b": "desk@living room"} and back.exclusive == ["tbl"]
        d = client.delete("/fleet/robots/a")
        assert d.json()["persisted"] is True and d.json()["warnings"]
        back = load(p)
        assert [x.id for x in back.robots] == ["b"] and back.policy.understand_with == "first_idle"
        assert sorted(x.name for x in tmp_path.iterdir()) == ["fleet.yaml"]       # no temp file left


def test_failed_write_changes_nothing(tmp_path):
    orch, _ = build(("a",), hang=())
    with TestClient(create_app(orch, str(tmp_path / "no_such_dir" / "fleet.yaml"))) as client:
        r = put(client, "n", url="http://x/n", real=False)
        assert r.status_code == 500 and "not applied" in r.json()["detail"]
        assert [x["id"] for x in client.get("/fleet/config").json()["robots"]] == ["a"]
        assert client.delete("/fleet/robots/a").status_code == 500
        assert len(client.get("/fleet/config").json()["robots"]) == 1
    assert orch.sink.of("robots_changed") == []


def test_ws_clients_get_robots_changed():
    orch, _ = build(("a",), hang=())
    with TestClient(create_app(orch)) as client:
        with client.websocket_connect("/ws/fleet") as ws:
            assert ws.receive_json()["event"] == "hello"
            put(client, "n1", url="http://x/n1", real=False)
            ev = ws.receive_json()
            while ev["event"] != "robots_changed":
                ev = ws.receive_json()
            assert ev["change"] == "added" and ev["id"] == "n1" and [r["id"] for r in ev["robots"]] == ["a", "n1"]


def test_scheduler_gives_a_ready_goal_to_a_newly_added_robot():
    """Regression shape: a goal waits READY because the only robot is busy; a robot added later takes it."""
    orch, spokes = build(("a",), hang=("a",))
    with TestClient(create_app(orch)) as client:
        pid = run_plan(client)
        p = poll(client, pid, lambda p: [g["state"] for g in p["goals"]].count("running") == 1)
        waiting = [g for g in p["goals"] if g["state"] == "ready"]
        assert len(waiting) == 1
        assert put(client, "n1", url="http://x/n1", real=False).status_code == 200
        done = poll(client, pid, lambda p: any(g["state"] == "done" for g in p["goals"]))
        assert [g["robot"] for g in done["goals"] if g["state"] == "done"] == ["n1"]
        assert ("run_goal", waiting[0]["goal_id"], 1) in spokes["n1"].calls
        client.post("/fleet/stop")


def test_an_empty_fleet_file_gets_its_robots_from_the_api(tmp_path):
    p = tmp_path / "fleet.yaml"
    p.write_text("")                                                   # make run creates this when there is no fleet.yaml
    cfg = load(p)
    reg = Registry(cfg, {}, make_spoke=lambda rid, url: FakeSpoke(rid))
    orch = Orchestrator(cfg, reg, Scheduler(cfg), LockTable(), EventHub())
    with TestClient(create_app(orch, str(p))) as client:
        assert client.get("/fleet/robots").json() == []                # no robot yet: not an error
        assert client.get("/fleet/config").json()["robots"] == []
        r = put(client, "a", url="http://x/a", real=False)
        assert r.status_code == 200 and r.json()["persisted"] is True
        back = load(p)                                                  # the file now holds the robot and keeps a label
        assert [x.id for x in back.robots] == ["a"] and back.assumed
        assert [v["id"] for v in client.get("/fleet/robots").json()] == ["a"]
