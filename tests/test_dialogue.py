"""demos/dialogue.py end to end with FakeSpoke robots and invented scenarios (no robots, no network)."""

import importlib.util
import json
from pathlib import Path

import pytest

from robot_fleet.config import FleetConfig
from robot_fleet.fakes import FakeSpoke
from robot_fleet.locks import LockTable
from robot_fleet.orchestrator import Orchestrator
from robot_fleet.registry import Registry
from robot_fleet.scheduler import Scheduler

DEMOS = Path(__file__).resolve().parent.parent / "demos"
spec = importlib.util.spec_from_file_location("dialogue_demo", DEMOS / "dialogue.py")
dlg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dlg)

TWO = [{"type": "on", "object": "cup", "from": "x1@r", "to": "y1@r"}, {"type": "on", "object": "book", "from": "x2@r", "to": "y2@r"}]
ONE = TWO[:1]


def rig(spokes):
    cfg = FleetConfig(source="test", robots=[{"id": r, "url": f"http://x/{r}", "real": False} for r in spokes],
                      policy={"understand_with": "a"})
    hub = dlg.StampedHub()
    return Orchestrator(cfg, Registry(cfg, spokes), Scheduler(cfg), LockTable(), hub), hub


def who_kind(rec):
    return [(r["who"], r["kind"]) for r in rec["timeline"]]


def scenario(*turns, **kw):
    return {"name": "t", "turns": list(turns), **kw}


REQ = {"do": "request", "say": "move the cup and the book"}
OK = {"wait": "awaiting_approval", "do": "approve", "say": "yes, go ahead"}


@pytest.mark.anyio
async def test_a_clear_request_is_a_timeline_from_request_to_done():
    orch, hub = rig({r: FakeSpoke(r, understand_goals=TWO, latency=0.05) for r in "ab"})
    rec = await dlg.play(orch, hub, scenario(REQ, OK))
    await orch.close()
    wk = who_kind(rec)
    assert wk[:5] == [("user", "request"), ("fleet", "request"), ("fleet", "readback"), ("user", "approve"), ("fleet", "approved")]
    assert wk[-1] == ("fleet", "plan_done") and rec["ended"] == "terminal"
    ts = [r["t_s"] for r in rec["timeline"]]
    assert ts == sorted(ts) and all(set(r) == {"t_s", "who", "text", "plan_id", "kind"} for r in rec["timeline"])
    assert [r["text"] for r in rec["timeline"] if r["who"] == "user"] == ["move the cup and the book", "yes, go ahead"]
    assert [s["state"] for s in rec["states"] if s["event"] == "plan_state"] == ["understanding", "awaiting_approval", "running", "done"]
    assert {s["goal_id"] for s in rec["states"] if s["event"] == "goal_state" and s["state"] == "running"} == {"g1", "g2"}
    json.dumps(rec)                                                   # the recording is plain JSON


@pytest.mark.anyio
async def test_an_ambiguous_request_the_robot_asks_the_person_answers_then_approves():
    fruit = FakeSpoke("a", ask="Which fruit?", goals_for_answer=lambda ans: ONE, readback=True)
    orch, hub = rig({"a": fruit, "b": FakeSpoke("b")})
    rec = await dlg.play(orch, hub, scenario(REQ, {"wait": "question", "do": "answer", "say": "the apple"}, OK))
    await orch.close()
    wk = who_kind(rec)
    assert wk.index(("fleet", "question")) < wk.index(("user", "answer")) < wk.index(("fleet", "answer_relayed")) < wk.index(("fleet", "readback"))
    assert fruit.answers == ["the apple"] and rec["ended"] == "terminal"


@pytest.mark.anyio
async def test_an_optional_answer_is_skipped_when_the_robot_never_asks():
    orch, hub = rig({r: FakeSpoke(r, understand_goals=ONE) for r in "ab"})
    rec = await dlg.play(orch, hub, scenario(REQ, {"wait": "question", "optional": True, "do": "answer", "say": "the apple"}, OK))
    await orch.close()
    assert ("system", "skipped") in who_kind(rec) and ("user", "answer") not in who_kind(rec)
    assert who_kind(rec)[-1] == ("fleet", "plan_done")


@pytest.mark.anyio
async def test_changing_his_mind_at_approval_then_a_stop_mid_run_speaks_the_stop_result():
    sp = {r: FakeSpoke(r, understand_goals=TWO, hang=True) for r in "ab"}
    orch, hub = rig(sp)
    rec = await dlg.play(orch, hub, scenario(
        REQ, {"wait": "awaiting_approval", "do": "reject", "say": "no, only the first one"},
        {"do": "request", "say": "only the cup"}, OK,
        {"wait": "goal_running", "delay_s": 0.05, "do": "stop", "say": "stop everything"}))
    await orch.close()
    wk = who_kind(rec)
    assert wk.index(("user", "reject")) < wk.index(("fleet", "rejected")) < wk.index(("user", "request"), 3)
    assert wk.index(("user", "stop")) < wk.index(("fleet", "stop")) < wk.index(("fleet", "stop_cancelled"))
    assert [p["state"] for p in rec["plans"]] == ["stopped", "stopped"] and rec["ended"] == "terminal"
    assert [r["plan_id"] for r in rec["timeline"] if r["kind"] == "request" and r["who"] == "user"] == ["p1", "p2"]
    assert not [c for s in sp.values() for c in s.calls if c[0] == "run_goal" and c[1] == "g9"]


@pytest.mark.anyio
async def test_a_wait_that_never_comes_true_aborts_and_stops_every_robot():
    sp = {r: FakeSpoke(r, understand_goals=ONE) for r in "ab"}
    orch, hub = rig(sp)
    rec = await dlg.play(orch, hub, scenario(REQ, {"wait": "goal_running", "timeout_s": 0.2, "do": "stop", "say": "x"}))
    await orch.close()
    assert rec["ended"].startswith("aborted") and all(("cancel",) in s.calls for s in sp.values())


@pytest.mark.anyio
async def test_a_plan_the_fleet_refuses_ends_the_waits_at_once_not_by_timeout():
    orch, hub = rig({"a": FakeSpoke("a", understand_goals=[])})
    rec = await dlg.play(orch, hub, scenario(REQ, {"wait": "awaiting_approval", "timeout_s": 30, "do": "approve", "say": "go"}))
    await orch.close()
    assert "hopeless" in rec["ended"] and ("fleet", "refused") in who_kind(rec)


@pytest.mark.anyio
async def test_no_turns_records_nothing_and_does_nothing():
    orch, hub = rig({"a": FakeSpoke("a")})
    rec = await dlg.play(orch, hub, {"name": "empty", "turns": []})
    await orch.close()
    assert rec["timeline"] == [] and rec["states"] == [] and rec["plans"] == [] and rec["ended"] == "terminal"


def test_the_stamped_hub_stamps_each_event_and_off_the_hub_is_a_normal_one():
    t = iter([10.0, 10.5, 12.25])
    hub = dlg.StampedHub(clock=lambda: next(t))
    hub.publish({"event": "x"})
    hub.publish({"event": "y"})
    assert hub.stamps == [0.5, 2.25] and [e["event"] for e in hub.events] == ["x", "y"] and hub.of("y")


def test_the_shipped_scenarios_are_well_formed():
    data = json.loads((DEMOS / "dialogues.json").read_text(encoding="utf-8"))
    assert [s["name"] for s in data] == ["clear_two_goals", "ambiguous_fruit", "change_mind_and_stop"]
    waits = {"question", "awaiting_approval", "running", "goal_running", "done"}
    for s in data:
        assert s["turns"][0]["do"] == "request"
        for t in s["turns"]:
            assert t["do"] in {"request", "answer", "approve", "reject", "stop"} and t.get("say")
            assert t.get("wait", "done") in waits


@pytest.mark.anyio
async def test_a_question_of_the_robots_own_understanding_check_reaches_the_person_and_the_run_waits_for_it():
    # the robot has the goals and then asks "You mentioned the cup..." (round 1, no kind): that is a question, not the read-back; before
    # 2026-11-23 the manager took it for the read-back and closed the socket, so the person never saw it and the next question never came
    fruit = FakeSpoke("a", understand_goals=ONE, check_ask="You mentioned the cup. What should I do there?", readback=True)
    orch, hub = rig({"a": fruit, "b": FakeSpoke("b")})
    rec = await dlg.play(orch, hub, scenario(REQ, {"wait": "question", "do": "answer", "say": "bring it to me"}, OK))
    await orch.close()
    wk = who_kind(rec)
    assert wk.index(("fleet", "question")) < wk.index(("user", "answer")) < wk.index(("fleet", "answer_relayed")) < wk.index(("fleet", "readback"))
    assert fruit.answers == ["bring it to me"] and rec["ended"] == "terminal"


@pytest.mark.anyio
async def test_the_robots_read_back_as_robot_agent_sends_it_is_not_a_question():
    # robot_agent sends the read-back as clarify kind "confirm" with a round of 1 or more (phases/agree.py); FakeSpoke(readback=True) now sends that shape
    orch, hub = rig({r: FakeSpoke(r, understand_goals=ONE, readback=True) for r in "ab"})
    rec = await dlg.play(orch, hub, scenario(REQ, {"wait": "question", "optional": True, "do": "answer", "say": "x"}, OK))
    await orch.close()
    assert ("fleet", "question") not in who_kind(rec) and rec["ended"] == "terminal"


def test_which_clarify_is_a_read_back():
    from robot_fleet.orchestrator import _is_readback
    assert _is_readback({"kind": "confirm", "round": 1}) and _is_readback({"kind": "confirm", "round": 3})
    assert _is_readback({"question": "Is that right?"}) and _is_readback({"kind": "", "round": 0})            # an older or fake robot
    assert not _is_readback({"round": 1}) and not _is_readback({"kind": None, "round": 2})                    # the understanding check
    assert not _is_readback({"kind": "where_source", "round": 1}) and not _is_readback({"kind": "which_one", "round": 0})


@pytest.mark.anyio
async def test_the_read_back_without_a_round_is_still_not_a_question():
    orch, hub = rig({r: FakeSpoke(r, understand_goals=ONE, readback=True) for r in "ab"})
    rec = await dlg.play(orch, hub, scenario(REQ, {"wait": "question", "optional": True, "do": "answer", "say": "x"}, OK))
    await orch.close()
    assert ("fleet", "question") not in who_kind(rec) and rec["ended"] == "terminal"
