"""assign.choose and the scheduler with measured Facts. Made-up kinds ('paint', 'weld') and robots."""

from robot_fleet.assign import Facts, Rules, choose, finish_at
from robot_fleet.graph import build_plan
from robot_fleet.locks import LockTable
from robot_fleet.models import GoalState as S, PlanState
from robot_fleet.scheduler import Scheduler
from _fleetcfg import G, make_cfg, robots

EF = Rules(earliest_finish=True, wait_margin_s=0.0, max_wait_s=100.0)
OLD = Rules()


def facts(now=100.0, est=None, failing=(), running=None):
    return Facts(now=now, est=est or {}, failing=frozenset(failing), running=running or {})


def cnt(**c):
    return lambda r: c.get(r, 0)


# ---------------------------------------------------------------- pure choose
def test_off_is_the_old_rule_fewest_goals_then_id():
    p = choose("paint", ["a", "b"], [], {}, cnt(a=1), OLD, None, None)
    assert p.robot == "b" and p.choice.mode == "first_idle" and p.choice.why == "first idle"
    assert choose("paint", ["b", "a"], [], {}, cnt(), OLD, None, None).robot == "a"


def test_empty_history_both_policies_agree():
    f = facts()
    for c, busy in ((["a", "b"], []), (["b"], ["a"]), (["a", "b"], ["c"])):
        assert choose("paint", c, busy, {}, cnt(a=1), EF, f, None).robot == choose("paint", c, busy, {}, cnt(a=1), OLD, None, None).robot


def test_holding_is_chosen_last_even_when_faster():
    f = facts(est={("a", "paint"): 5, ("b", "paint"): 50})
    p = choose("paint", ["a", "b"], [], {"a": "cup"}, cnt(), EF, f, None)
    assert p.robot == "b"


def test_earliest_finish_prefers_the_faster_idle_robot():
    f = facts(est={("a", "paint"): 90, ("b", "paint"): 30})
    p = choose("paint", ["a", "b"], [], {}, cnt(), EF, f, None)
    assert p.robot == "b" and p.choice.mode == "earliest_finish" and p.choice.est_s == 30 and p.choice.other_s == 90
    assert p.choice.why == "earliest finish 30 s vs 90 s"


def test_no_estimate_for_a_feasible_robot_uses_first_idle():
    f = facts(est={("b", "paint"): 30})                       # a has none: never guess
    p = choose("paint", ["a", "b"], [], {}, cnt(), EF, f, None)
    assert p.robot == "a" and p.choice.mode == "first_idle"


def test_waits_for_a_busy_faster_robot_then_goes_to_idle_after_max_wait():
    est = {("a", "paint"): 10, ("b", "paint"): 60, ("a", "weld"): 20}
    run = {"a": ("weld", 100.0)}                              # a is busy until 120, then 10 s: finish 130; b idle: 160
    w = choose("paint", ["b"], ["a"], {}, cnt(), EF, facts(100.0, est, running=run), None)
    assert w.robot is None and "waiting for a" in w.choice.why
    late = choose("paint", ["b"], ["a"], {}, cnt(), EF, facts(100.0, est, running=run), waiting_since=0.0)   # waited 100 s = max_wait_s
    assert late.robot == "b" and late.choice.mode == "waited_out"


def test_idle_robot_wins_when_it_finishes_first():
    est = {("a", "paint"): 10, ("b", "paint"): 12, ("a", "weld"): 50}
    p = choose("paint", ["b"], ["a"], {}, cnt(), EF, facts(100.0, est, running={"a": ("weld", 100.0)}), None)
    assert p.robot == "b" and p.choice.est_s == 12 and p.choice.other_s == 60


def test_wait_margin_makes_a_small_gain_not_worth_waiting():
    est = {("a", "paint"): 10, ("b", "paint"): 14, ("a", "weld"): 6}
    run = {"a": ("weld", 100.0)}                              # a finishes at 116, b at 114 -> idle b is already first
    assert choose("paint", ["b"], ["a"], {}, cnt(), EF, facts(100.0, est, running=run), None).robot == "b"
    est[("b", "paint")] = 20                                  # b: 120 vs a: 116: gap 4 s
    assert choose("paint", ["b"], ["a"], {}, cnt(), EF, facts(100.0, est, running=run), None).robot is None
    wide = Rules(True, wait_margin_s=5.0, max_wait_s=100.0)
    p = choose("paint", ["b"], ["a"], {}, cnt(), wide, facts(100.0, est, running=run), None)
    assert p.robot == "b" and p.choice.mode == "within_margin"


def test_busy_robot_without_estimate_of_its_running_goal_means_first_idle():
    est = {("a", "paint"): 10, ("b", "paint"): 60}            # nothing known about a's running weld
    p = choose("paint", ["b"], ["a"], {}, cnt(), EF, facts(100.0, est, running={"a": ("weld", 100.0)}), None)
    assert p.robot == "b" and p.choice.mode == "first_idle"


def test_overrunning_busy_robot_is_clipped_to_now():
    f = facts(100.0, {("a", "paint"): 10, ("a", "weld"): 5}, running={"a": ("weld", 0.0)})    # should have ended long ago
    assert finish_at("a", "paint", f) == 110.0


def test_failing_robot_is_chosen_last_with_a_note():
    f = facts(failing={("a", "paint")})
    p = choose("paint", ["a", "b"], [], {}, cnt(), OLD, f, None)
    assert p.robot == "b" and p.choice.avoided == ["a"] and "avoided a: failed last 2 paint-goals" in p.choice.why
    only = choose("paint", ["a"], [], {}, cnt(), OLD, f, None)
    assert only.robot == "a" and only.choice.last_resort and not only.choice.avoided


def test_failing_other_kind_does_not_matter():
    assert choose("weld", ["a", "b"], [], {}, cnt(), OLD, facts(failing={("a", "paint")}), None).robot == "a"


def test_holding_ranks_worse_than_failing():
    f = facts(failing={("b", "paint")})
    assert choose("paint", ["a", "b"], [], {"a": "cup"}, cnt(), OLD, f, None).robot == "b"


# ---------------------------------------------------------------- scheduler
def sched(policy=None, goals=None, **kw):
    cfg = make_cfg(exclusive=(), **kw)
    for k, v in (policy or {}).items():
        setattr(cfg.policy, k, v)
    goals = goals or [G("on", "cup", "", "x@r"), G("on", "pen", "", "y@r")]
    plan = build_plan("p", "t", goals, cfg)
    plan.state = PlanState.RUNNING
    return cfg, Scheduler(cfg), plan, LockTable()


def test_scheduler_without_facts_is_unchanged_and_records_first_idle():
    _, sch, plan, locks = sched()
    rel = sch.next_releases(plan, robots("a", "b"), {"a", "b"}, locks)
    assert [(r.goal_id, r.robot, r.why) for r in rel] == [("g1", "a", "first idle"), ("g2", "b", "first idle")]
    assert plan.nodes["g1"].choice.mode == "first_idle" and plan.nodes["g1"].waiting_since is None


def test_scheduler_sends_the_goal_to_the_faster_robot_and_says_why():
    _, sch, plan, locks = sched(goals=[G("on", "cup", "", "x@r")], policy={"assign": "earliest_finish"})
    f = facts(est={("a", "on"): 90, ("b", "on"): 30})
    rel = sch.next_releases(plan, robots("a", "b"), {"a", "b"}, locks, None, f)
    assert [(r.robot, r.why) for r in rel] == [("b", "earliest finish 30 s vs 90 s")]


def test_scheduler_waits_keeps_ready_and_remembers_when():
    _, sch, plan, locks = sched(goals=[G("on", "cup", "", "x@r")], policy={"assign": "earliest_finish"})
    f = facts(100.0, {("a", "on"): 10, ("b", "on"): 90, ("a", "go"): 20}, running={"a": ("go", 100.0)})
    assert sch.next_releases(plan, robots("a", "b"), {"b"}, locks, None, f) == []
    node = plan.nodes["g1"]
    assert node.state == S.READY and node.waiting_since == 100.0 and node.robot is None
    f2 = facts(130.0, f.est, running=f.running)
    assert sch.next_releases(plan, robots("a", "b"), {"b"}, locks, None, f2) == [] and node.waiting_since == 100.0
    f3 = facts(100.0 + 100.0, f.est, running=f.running)       # waited 100 s: the default max_wait_s is 120
    assert sch.next_releases(plan, robots("a", "b"), {"b"}, locks, None, f3) == []
    f4 = facts(100.0 + 121.0, f.est, running=f.running)
    rel = sch.next_releases(plan, robots("a", "b"), {"b"}, locks, None, f4)
    assert [r.robot for r in rel] == [("b")] and node.waiting_since is None and node.choice.mode == "waited_out"


def test_scheduler_health_last_resort_warning_and_avoid():
    _, sch, plan, locks = sched(goals=[G("on", "cup", "", "x@r")], policy={"avoid_failing": True})
    f = facts(failing={("a", "on")})
    rel = sch.next_releases(plan, robots("a", "b"), {"a", "b"}, locks, None, f)
    assert rel[0].robot == "b" and rel[0].warning == "" and rel[0].choice.avoided == ["a"]
    _, sch, plan, locks = sched(goals=[G("on", "cup", "", "x@r")], policy={"avoid_failing": True})
    rel = sch.next_releases(plan, robots("a", "b"), {"a"}, locks, None, f)
    assert rel[0].robot == "a" and "failed its last 2 on goals and no other feasible robot was free" in rel[0].warning


def test_scheduler_two_goals_one_call_the_second_sees_the_first_robot_busy():
    _, sch, plan, locks = sched(policy={"assign": "earliest_finish"})
    f = facts(100.0, {("a", "on"): 10, ("b", "on"): 90})
    rel = sch.next_releases(plan, robots("a", "b"), {"a", "b"}, locks, None, f)
    assert [(r.goal_id, r.robot) for r in rel] == [("g1", "a")]      # g2 waits: a is free again at 110, b would end at 190
    assert plan.nodes["g2"].state == S.READY and plan.nodes["g2"].waiting_since == 100.0


def test_sticky_chain_still_decides_first():
    goals = [G("on", "cup", "", "x@r"), G("on", "cup", "x@r", "y@r")]
    _, sch, plan, locks = sched(goals=goals, policy={"assign": "earliest_finish"})
    f = facts(100.0, {("a", "on"): 90, ("b", "on"): 10})
    sch.next_releases(plan, robots("a", "b"), {"a", "b"}, locks, None, f)
    assert plan.nodes["g1"].robot == "b"
    sch.mark_started(plan, "g1")
    sch.on_outcome(plan, "g1", __import__("robot_fleet.models", fromlist=["Outcome"]).Outcome(status="success"), locks)
    rel = sch.next_releases(plan, robots("a", "b"), {"a"}, locks, None, f)
    assert rel == []                                          # b holds the object's state: the goal waits for b, never goes to a


def test_goals_waiting_for_one_robot_queue_behind_each_other_so_the_idle_robot_gets_one():
    goals = [G("on", f"o{i}", f"s{i}@x", f"t{i}@x") for i in range(3)]
    _, sch, plan, locks = sched(goals=goals, policy={"assign": "earliest_finish"})
    f = facts(100.0, {("a", "on"): 10, ("b", "on"): 25}, running={"a": ("on", 100.0)})   # a busy until 110
    rel = sch.next_releases(plan, robots("a", "b"), {"b"}, locks, None, f)
    # g1 waits for a (120 vs 125); g2 would finish on a at 130, on b at 125: b takes it; g3 has no free robot left
    assert [(r.goal_id, r.robot) for r in rel] == [("g2", "b")]
    assert plan.nodes["g1"].state == S.READY and plan.nodes["g3"].state == S.READY


def test_choice_voice_lines_off_empty_and_a_made_up_language():
    from robot_fleet import choice_voice, voice
    assert choice_voice.lines(None, "a", "paint", 2) == [] and choice_voice.lines({"mode": "first_idle"}, "a", "paint", 2) == []
    voice.register_pack("xx", {"say": {"goal_chosen": "{robot}! {secs}", "robot_unreliable": "{robot} {k} {type}"}})
    ln = choice_voice.lines({"mode": "earliest_finish", "est_s": 61.2, "avoided": ["b"], "last_resort": False}, "a", "paint", 2)
    assert [voice.say(k, "xx", **f) for k, f in ln] == ["a! 61", "b 2 paint"]
    assert voice.say("goal_chosen", "xx-YY", robot="a", secs="1") == "a! 1"            # the lang hook: first two letters
