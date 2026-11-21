"""worldnote.py (pure) and the scheduler's preference for a robot that holds nothing. Made-up robots and objects."""

from robot_fleet.graph import build_plan
from robot_fleet.locks import LockTable
from robot_fleet.models import CancelResult, Outcome
from robot_fleet.scheduler import Scheduler
from robot_fleet.worldnote import (WorldNote, ended_by_stop, planning_robots, remember_holding, still_planning,
                                   stopped_outcome)
from _fleetcfg import G, make_cfg, robots


def fed(*events):
    n = WorldNote()
    for e in events:
        n.feed(e)
    return n


# ---------------------------------------------------------------- WorldNote
def test_empty_note_knows_nothing_and_stamps_nothing():
    n = WorldNote()
    out = n.stamp(Outcome())
    assert out.holding is None and out.moved is False and n.seen_world is False


def test_note_reads_the_last_world_holding_and_the_first_step_start():
    n = fed({"event": "task_start", "world": {"holding": None}}, {"event": "step_start"},
            {"event": "step_done", "world": {"holding": "cup"}})
    out = n.stamp(Outcome())
    assert out.holding == "cup" and out.moved is True
    n.feed({"event": "done", "world": {"holding": None}})          # the last world wins
    assert n.stamp(Outcome()).holding is None


def test_events_without_a_world_leave_holding_unknown():
    n = fed({"event": "step_start"}, {"event": "done"})
    assert n.seen_world is False and n.stamp(Outcome()).holding is None and n.moved


def test_a_world_without_a_holding_key_is_not_a_reading():
    assert fed({"event": "plan", "world": {"arrived": "x@y"}}).seen_world is False


# ---------------------------------------------------------------- remember_holding
def test_remember_holding_sets_clears_and_leaves_unknown_alone():
    held: dict = {}
    remember_holding(held, "a", fed({"event": "done", "world": {"holding": "cup"}}))
    assert held == {"a": "cup"}
    remember_holding(held, "a", fed({"event": "done"}))                       # no world: unchanged
    assert held == {"a": "cup"}
    remember_holding(held, "a", fed({"event": "done", "world": {"holding": None}}))
    assert held == {}


def test_remember_holding_with_an_empty_note_does_nothing():
    held = {"b": "pen"}
    remember_holding(held, "a", WorldNote())
    assert held == {"b": "pen"}


# ---------------------------------------------------------------- stop helpers
def test_stopped_outcome_carries_moved_and_holding():
    out = stopped_outcome(fed({"event": "step_start"}, {"event": "x", "world": {"holding": "cup"}}))
    assert (out.status, out.code, out.moved, out.holding) == ("aborted", "stopped", True, "cup")


def test_ended_by_stop_excludes_success_lost_and_refused():
    assert ended_by_stop(Outcome(status="aborted", code="aborted"))
    assert not ended_by_stop(Outcome(status="success"))
    assert not ended_by_stop(Outcome(status="failed", code="lost"))
    assert not ended_by_stop(Outcome(started=False, code="busy"))


def test_planning_robots_needs_a_running_goal_and_no_step():
    notes = {("p1", "g1"): WorldNote(), ("p1", "g2"): fed({"event": "step_start"})}
    active = {"a": ("p1", "g1"), "b": ("p1", "g2"), "c": ("p1", "g3")}
    assert planning_robots(active, notes, {("p1", "g1"), ("p1", "g2"), ("p1", "g3")}) == {"a"}
    assert planning_robots(active, notes, set()) == set()                     # nothing RUNNING (released only)
    assert planning_robots({}, {}, set()) == set()


def test_still_planning_only_for_an_ok_empty_cancel_of_a_planning_robot():
    ok = CancelResult(robot="a", ok=True)
    assert still_planning(ok, {"a"})
    assert not still_planning(ok, {"b"})
    assert not still_planning(CancelResult(robot="a", ok=False), {"a"})
    assert not still_planning(CancelResult(robot="a", ok=True, cancelled=["g1"]), {"a"})


# ---------------------------------------------------------------- scheduler preference
def plan_of(*objs):
    cfg = make_cfg(exclusive=())
    goals = [G("on", o, f"x{i}@r", f"y{i}@r") for i, o in enumerate(objs)]
    return cfg, build_plan("p1", "t", goals, cfg)


def release(cfg, plan, idle, holding):
    return Scheduler(cfg).next_releases(plan, robots("a", "b"), set(idle), LockTable(), holding)


def test_a_robot_that_holds_nothing_is_preferred_over_one_that_holds():
    cfg, plan = plan_of("cup")
    rels = release(cfg, plan, "ab", {"a": "mug"})
    assert [(r.robot, r.warning) for r in rels] == [("b", "")]


def test_a_holding_robot_is_chosen_only_when_it_is_the_only_free_one_and_the_release_warns():
    cfg, plan = plan_of("cup")
    rels = release(cfg, plan, "a", {"a": "mug"})
    assert rels[0].robot == "a" and "still holds mug" in rels[0].warning and "g1" in rels[0].warning


def test_two_goals_one_free_clean_robot_second_goal_goes_to_the_holder_with_a_warning():
    cfg, plan = plan_of("cup", "pen")
    rels = release(cfg, plan, "ab", {"a": "mug"})
    assert [(r.goal_id, r.robot) for r in rels] == [("g1", "b"), ("g2", "a")]
    assert rels[0].warning == "" and rels[1].warning


def test_holding_off_or_empty_leaves_the_choice_unchanged():
    cfg, plan = plan_of("cup")
    for holding in (None, {}):
        _, p = plan_of("cup")
        rels = release(cfg, p, "ab", holding)
        assert [(r.robot, r.warning) for r in rels] == [("a", "")]            # tie-break: fewest goals, then id
