from robot_fleet.graph import build_plan
from robot_fleet.locks import LockTable
from robot_fleet.models import GoalState as S, Outcome, PlanState
from robot_fleet.scheduler import Scheduler
from _fleetcfg import G, info, make_cfg, robots

OK = Outcome(status="success")
BAD = Outcome(status="failed", code="x")
REFUSED = Outcome(started=False, status="failed", code="refused")


def two(on_fail="continue_independent", goals=None, **kw):
    cfg = make_cfg(on_fail=on_fail, **kw)
    goals = goals or [G("on", "cup", "", "table@room"), G("on", "book", "", "shelf@room")]
    plan = build_plan("p", "t", goals, cfg)
    plan.state = PlanState.RUNNING
    return cfg, Scheduler(cfg), plan, LockTable()


def test_independent_go_to_two_robots_tiebreak():
    cfg, sch, plan, locks = two()
    rel = sch.next_releases(plan, robots("a", "b"), {"a", "b"}, locks)
    assert [(r.goal_id, r.robot, r.attempt) for r in rel] == [("g1", "a", 1), ("g2", "b", 1)]
    assert all(plan.nodes[g].state == S.RELEASED for g in ("g1", "g2"))
    assert locks.holder("tbl") == "g1" and locks.holder("shelf") == "g2"


def test_one_idle_robot_releases_one():
    cfg, sch, plan, locks = two()
    rel = sch.next_releases(plan, robots("a", "b"), {"b"}, locks)
    assert [(r.goal_id, r.robot) for r in rel] == [("g1", "b")]


def test_fewest_assigned_then_id():
    cfg, sch, plan, locks = two(goals=[G("go", "", "", "table@room"), G("go", "", "", "shelf@room")], exclusive=())
    rob = robots("a", "b")
    r1 = sch.next_releases(plan, rob, {"b"}, locks)       # b takes g1 (only idle)
    assert r1[0].robot == "b"
    r2 = sch.next_releases(plan, rob, {"a", "b"}, locks)  # a has fewer goals
    assert r2[0].robot == "a"


def test_chain_waits_for_done():
    goals = [G("open", "drawer@room"), G("in", "cup", "", "drawer@room"), G("close", "drawer@room")]
    cfg, sch, plan, locks = two(goals=goals)
    rob = robots("a", "b")
    assert [r.goal_id for r in sch.next_releases(plan, rob, {"a", "b"}, locks)] == ["g1"]
    sch.mark_started(plan, "g1")
    assert sch.next_releases(plan, rob, {"b"}, locks) == []
    sch.on_outcome(plan, "g1", OK, locks)
    assert plan.nodes["g2"].state == S.READY
    assert [r.goal_id for r in sch.next_releases(plan, rob, {"a", "b"}, locks)] == ["g2"]


def test_lock_contention_other_goal_waits_and_no_deadlock():
    # g1 and g2 are independent by footprint (different objects) but both need exclusive tbl+shelf, in opposite order
    goals = [G("on", "cup", "table@room", "shelf@room"), G("on", "book", "shelf@room", "table@room")]
    cfg, sch, plan, locks = two(goals=goals)
    # make them independent: drop the shared-place edge to exercise the lock table
    plan.nodes["g2"].after = []
    plan.nodes["g2"].state = S.READY
    rob = robots("a", "b")
    rel = sch.next_releases(plan, rob, {"a", "b"}, locks)
    assert [r.goal_id for r in rel] == ["g1"]               # g2 blocked by locks though b is idle
    assert plan.nodes["g2"].state == S.READY and locks.held_by("g2") == frozenset()
    sch.mark_started(plan, "g1")
    sch.on_outcome(plan, "g1", OK, locks)
    assert [r.goal_id for r in sch.next_releases(plan, rob, {"a", "b"}, locks)] == ["g2"]


def test_failure_continue_independent():
    goals = [G("on", "cup", "", "table@room"), G("on", "cup", "", "shelf@room"), G("on", "book", "", "drawer@room")]
    cfg, sch, plan, locks = two(goals=goals)
    sch.next_releases(plan, robots("a", "b"), {"a", "b"}, locks)
    for g in ("g1", "g3"):
        sch.mark_started(plan, g)
    assert sch.on_outcome(plan, "g1", BAD, locks) == ["g2"]      # dependent canceled
    assert plan.nodes["g2"].state == S.CANCELED and plan.nodes["g3"].state == S.RUNNING
    assert plan.state == PlanState.RUNNING
    sch.on_outcome(plan, "g3", OK, locks)
    assert plan.state == PlanState.FAILED and sch.plan_state(plan) == PlanState.FAILED


def test_failure_stop_all_policy():
    goals = [G("on", "cup", "", "table@room"), G("on", "book", "", "shelf@room"), G("on", "pen", "", "drawer@room")]
    cfg, sch, plan, locks = two(on_fail="stop_all", goals=goals)
    sch.next_releases(plan, robots("a", "b"), {"a", "b"}, locks)    # g1, g2 released; g3 READY
    sch.mark_started(plan, "g1"); sch.mark_started(plan, "g2")
    assert sch.on_outcome(plan, "g1", BAD, locks) == ["g3"]
    assert plan.nodes["g2"].state == S.RUNNING                       # running ones are left to the caller's cancel


def test_started_goal_not_reassigned_after_failure():
    cfg, sch, plan, locks = two()
    sch.next_releases(plan, robots("a", "b"), {"a", "b"}, locks)
    sch.mark_started(plan, "g1")
    assert sch.next_releases(plan, robots("a", "b"), {"a", "b"}, locks) == []   # RUNNING/RELEASED never again
    sch.on_outcome(plan, "g1", BAD, locks)
    assert plan.nodes["g1"].state == S.FAILED
    assert sch.next_releases(plan, robots("a", "b"), {"a", "b"}, locks) == []
    assert locks.holder("tbl") is None


def test_refused_busy_is_reassigned():
    cfg, sch, plan, locks = two(goals=[G("on", "cup", "", "table@room")])
    rob = robots("a", "b")
    r = sch.next_releases(plan, rob, {"a", "b"}, locks)
    assert r[0].robot == "a"
    assert sch.on_outcome(plan, "g1", REFUSED, locks) == []
    assert plan.nodes["g1"].state == S.READY and locks.holder("tbl") is None
    r = sch.next_releases(plan, rob, {"b"}, locks)
    assert (r[0].robot, r[0].attempt) == ("b", 2)
    assert plan.state == PlanState.RUNNING


def test_stop_all():
    cfg, sch, plan, locks = two()
    sch.next_releases(plan, robots("a", "b"), {"a"}, locks)
    sch.mark_started(plan, "g1")
    assert sch.stop_all(plan, locks) == ["g1", "g2"]
    assert plan.state == PlanState.STOPPED and sch.plan_state(plan) == PlanState.STOPPED
    assert all(n.state == S.CANCELED for n in plan.nodes.values()) and locks.holder("tbl") is None
    assert sch.next_releases(plan, robots("a", "b"), {"a", "b"}, locks) == []


def test_plan_state_transitions():
    cfg = make_cfg()
    plan = build_plan("p", "t", [G("on", "cup", "", "table@room")], cfg)
    sch, locks = Scheduler(cfg), LockTable()
    assert plan.state == PlanState.AWAITING_APPROVAL and sch.plan_state(plan) == PlanState.AWAITING_APPROVAL
    sch.next_releases(plan, robots("a"), {"a"}, locks)
    assert sch.plan_state(plan) == PlanState.RUNNING
    sch.mark_started(plan, "g1")
    sch.on_outcome(plan, "g1", OK, locks)
    assert plan.state == PlanState.DONE


def test_feasibility_kinds_and_places():
    cfg = make_cfg()
    sch = Scheduler(cfg)
    rob = {"a": info("a"), "b": info("b", ("MoveTo", "Pick", "Place")), "c": info("c", ("Say",))}
    assert sch.feasible_robots(G("on", "cup", "", "table@room"), {k: rob[k] for k in "ab"}) == ["a", "b"]
    assert sch.feasible_robots(G("in", "cup", "", "drawer@room"), {k: rob[k] for k in "ab"}) == ["a", "b"]   # Place stands in for PutIn
    assert sch.feasible_robots(G("open", "drawer@room"), {k: rob[k] for k in "ab"}) == ["a"]
    assert sch.feasible_robots(G("say", "hi"), rob) == ["a", "c"]
    assert sch.feasible_robots(G("dance"), rob) == []
    assert sch.feasible_robots(G("go", "", "", "z"), {"b": rob["b"]}) == ["b"]
    # place that only robot a has
    cfg2 = make_cfg(robots=("a", "b"))
    assert Scheduler(cfg2).feasible_robots(G("go", "", "", "nook@room"), {k: rob[k] for k in "ab"}) == ["a"]


def test_no_feasible_robot_means_no_release():
    cfg, sch, plan, locks = two(goals=[G("open", "drawer@room")])
    assert sch.next_releases(plan, {"a": info("a", ("MoveTo",))}, {"a"}, locks) == []


def test_determinism():
    def run():
        cfg, sch, plan, locks = two(goals=[G("on", "cup", "", "table@room"), G("on", "book", "", "shelf@room"),
                                            G("go", "", "", "drawer@room")])
        out = sch.next_releases(plan, robots("b", "a"), {"b", "a"}, locks)
        return [r.model_dump() for r in out]
    assert run() == run()


def test_a_goal_sharing_an_object_runs_on_the_robot_of_its_predecessor_and_waits_for_it():
    """Separate worlds (two simulated houses): the object's state lives in one robot's world, so the chain stays on that robot."""
    cfg = make_cfg()
    plan = build_plan("p", "t", [G("on", "cup", "desk", "sofa"), G("on", "cup", "sofa", "shelf")], cfg)
    sch, locks, rob = Scheduler(cfg), LockTable(), robots("a", "b")
    first = sch.next_releases(plan, rob, {"a", "b"}, locks)
    assert [r.goal_id for r in first] == ["g1"]
    robot_of_first = first[0].robot
    sch.mark_started(plan, "g1")
    sch.on_outcome(plan, "g1", Outcome(status="success"), locks)
    other = ({"a", "b"} - {robot_of_first})
    assert sch.next_releases(plan, rob, other, locks) == []                       # the other robot is idle: the chain still waits for its own robot
    nxt = sch.next_releases(plan, rob, {robot_of_first}, locks)
    assert [r.goal_id for r in nxt] == ["g2"] and nxt[0].robot == robot_of_first


def test_sticky_chains_off_lets_any_idle_robot_take_the_next_goal():
    cfg = make_cfg()
    cfg.policy.sticky_chains = False
    plan = build_plan("p", "t", [G("on", "cup", "desk", "sofa"), G("on", "cup", "sofa", "shelf")], cfg)
    sch, locks, rob = Scheduler(cfg), LockTable(), robots("a", "b")
    first = sch.next_releases(plan, rob, {"a", "b"}, locks)
    sch.mark_started(plan, "g1")
    sch.on_outcome(plan, "g1", Outcome(status="success"), locks)
    other = {"a", "b"} - {first[0].robot}
    assert [r.goal_id for r in sch.next_releases(plan, rob, other, locks)] == ["g2"]
