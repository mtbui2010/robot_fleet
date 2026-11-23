"""Goal kinds, needs and footprints read from the robot's manifest (Step S27b); the old closed tables are data now.

Covers: compat/needs_v1.json equals the old tables (copied here as the reference), the new footprint and feasibility rules equal the
old code for every robot that reports no goal kinds (differential test against reference copies), a robot that reports `install` gets
an `install` goal, a kind two robots declare with different footprints is an error and infeasible, equal reports are used fleet-wide.
"""

import itertools
import logging
from fnmatch import fnmatchcase

import pytest

from robot_fleet import kinds
from robot_fleet.graph import Footprint, build_plan, footprint
from robot_fleet.locks import LockTable
from robot_fleet.models import Goal, PlanState, RobotInfo
from robot_fleet.scheduler import Scheduler
from robot_fleet.spoke import HttpSpoke
from _fleetcfg import G, make_cfg

# ---- reference copies of the code before Step S27b (robot_fleet at 0dc947c): never edit these
_NEEDS = {
    "on": [{"Pick", "Place"}],
    "in": [{"Pick", "PutIn"}, {"Pick", "Place"}],
    "open": [{"Open"}],
    "close": [{"Close"}],
    "go": [{"MoveTo"}],
    "say": [{"Say"}],
}
_CONTAINER_KINDS = ("open", "close")


def _per_robot(name, cfg):
    low = name.casefold()
    return any(fnmatchcase(low, str(p).casefold()) for p in getattr(cfg, "per_robot_objects", ()))


def ref_footprint(goal, cfg):
    objects = frozenset([goal.object]) if goal.object and not _per_robot(goal.object, cfg) else frozenset()
    keys = [goal.from_, goal.to]
    if goal.type in _CONTAINER_KINDS:
        keys.append(goal.object)
    places = set()
    for key in keys:
        if not key:
            continue
        for robot in cfg.robots:
            logical = cfg.logical_of(robot.id, key)
            if logical:
                places.add(logical)
    return Footprint(objects=objects, places=frozenset(places))


def ref_feasible(cfg, goal, robots):
    alts = _NEEDS.get(goal.type)
    if alts is None:
        return []
    places = ref_footprint(goal, cfg).places
    out = []
    for rid in sorted(robots):
        have = set(robots[rid].plan_actions)
        if not any(alt <= have for alt in alts):
            continue
        if any(cfg.robot_key(p, rid) is None for p in places):
            continue
        out.append(rid)
    return out


# ---- helpers
ACTIONS = ("MoveTo", "Pick", "Place", "PutIn", "Open", "Close", "Say")
KINDS = ("on", "in", "open", "close", "go", "say", "deliver", "give", "install", "")
GOALS = [(o, f, t) for o in ("", "cup", "drawer@room", "PEX pipe") for f in ("", "table@room", "nook@room") for t in ("", "shelf@hall", "drawer@hall", "nowhere@x")]


def _cfg(per_robot=()):
    cfg = make_cfg()
    if per_robot:
        try:
            cfg.per_robot_objects = list(per_robot)
        except Exception:                                   # a frozen pydantic model: rebuild through the constructor
            from robot_fleet.config import FleetConfig
            cfg = FleetConfig(source="test", robots=[{"id": r, "url": f"http://x/{r}"} for r in ("a", "b")], places=cfg.places,
                              exclusive=list(cfg.exclusive), policy={"on_fail": "continue_independent", "order_words": []},
                              per_robot_objects=list(per_robot))
    return cfg


def _info(rid, actions=ACTIONS, goal_kinds=None):
    return RobotInfo(id=rid, plan_actions=list(actions), real=False, goal_kinds=goal_kinds or {})


def _row(feasible=True, footprint=None, needs=()):
    row = {"feasible": feasible, "needs": list(needs), "slots": {}}
    if footprint is not None:
        row["footprint"] = footprint
    return row


def _goal(kind, obj="", frm="", to="", **extra):
    return Goal.model_validate({"type": kind, "object": obj, "from": frm, "to": to, **extra})


# ---- the data equals the old constants
def test_needs_v1_equals_the_old_needs_table():
    assert kinds.needs_v1() == {k: [frozenset(a) for a in v] for k, v in _NEEDS.items()}
    assert {k: [set(a) for a in v] for k, v in kinds.needs_v1().items()} == _NEEDS


def test_needs_v1_footprints_equal_the_old_container_rule():
    for kind in KINDS:
        spec = kinds.compat_spec(kind)
        container = kind in _CONTAINER_KINDS
        assert spec["objects"] == ["object"]
        assert sorted(spec["places"]) == (["from", "object", "to"] if container else ["from", "to"])


def test_needs_v1_is_labelled():
    assert "robot_agent before the pack schema" in kinds._compat()["source"]


# ---- differential: robots that report no goal kinds behave exactly as before
@pytest.mark.parametrize("per_robot", [(), ("*pex*",)])
def test_footprint_equals_the_old_code(per_robot):
    cfg = _cfg(per_robot)
    for kind, (o, f, t) in itertools.product(KINDS, GOALS):
        g = _goal(kind, o, f, t)
        assert footprint(g, cfg) == ref_footprint(g, cfg), (kind, o, f, t)
        assert footprint(g, cfg, {}) == ref_footprint(g, cfg)


def test_feasible_robots_equal_the_old_code_for_every_action_subset():
    cfg = make_cfg()
    sch = Scheduler(cfg)
    subsets = [set(c) for n in range(len(ACTIONS) + 1) for c in itertools.combinations(ACTIONS, n)]
    for kind in KINDS:
        for o, f, t in (("cup", "table@room", "shelf@hall"), ("drawer@room", "", ""), ("", "", "nook@room"), ("", "", "")):
            g = _goal(kind, o, f, t)
            for have_a, have_b in zip(subsets, reversed(subsets)):
                robots = {"a": _info("a", sorted(have_a)), "b": _info("b", sorted(have_b))}
                assert sch.feasible_robots(g, robots) == ref_feasible(cfg, g, robots), (kind, have_a, have_b)


def test_build_plan_equals_the_old_footprints():
    cfg = make_cfg()
    goals = [G("open", "drawer@room"), G("in", "cup", "", "drawer@hall"), G("on", "cup", "", "shelf@hall"), G("say", "", "", "nook@room")]
    plan = build_plan("p", "t", goals, cfg)
    for node in plan.nodes.values():
        assert node.footprint_places == sorted(ref_footprint(node.goal, cfg).places)


# ---- a robot that reports install gets an install goal
INSTALL = {"install": _row(True, {"objects": ["object"], "places": ["to"]}, needs=[["Pick", "Place"]])}


def test_a_kind_the_manager_never_heard_of_is_assignable_when_a_robot_reports_it():
    cfg = make_cfg()
    sch = Scheduler(cfg)
    g = _goal("install", "pipe", "", "tbl@hall")
    assert sch.feasible_robots(g, {"a": _info("a"), "b": _info("b")}) == []                    # nobody reports it: as before
    robots = {"a": _info("a", goal_kinds=INSTALL), "b": _info("b")}
    assert sch.feasible_robots(g, robots) == ["a"]                                              # b reports none: the table has no install


def test_an_install_goal_is_released_to_the_robot_that_reports_it():
    cfg = make_cfg()
    sch = Scheduler(cfg)
    specs, _ = sch.fleet_kinds({"a": _info("a", goal_kinds=INSTALL)})
    plan = build_plan("p", "t", [_goal("install", "pipe", "", "tbl@hall")], cfg, kinds=specs)
    plan.state = PlanState.RUNNING
    robots = {"a": _info("a", goal_kinds=INSTALL), "b": _info("b")}
    rel = sch.next_releases(plan, robots, {"a", "b"}, LockTable())
    assert [(r.goal_id, r.robot) for r in rel] == [("g1", "a")]


def test_a_robot_that_reports_goal_kinds_answers_for_itself():
    cfg = make_cfg()
    sch = Scheduler(cfg)
    rows = {"on": _row(True), "deliver": _row(True), "open": _row(False)}
    robots = {"a": _info("a", ("Say",), goal_kinds=rows)}                                      # no Pick, no Place: its own word wins
    assert sch.feasible_robots(_goal("on", "cup", "", "tbl@hall"), robots) == ["a"]
    assert sch.feasible_robots(_goal("deliver", "cup", "", "tbl@hall"), robots) == ["a"]       # the old table had no deliver
    assert sch.feasible_robots(_goal("open", "drawer@room"), robots) == []                     # feasible: false
    assert sch.feasible_robots(_goal("go", "", "", "tbl@hall"), robots) == []                  # not in its list


def test_places_still_have_to_map_to_the_robots_own_key():
    cfg = make_cfg()
    sch = Scheduler(cfg)
    robots = {"a": _info("a", goal_kinds={"on": _row(True)}), "b": _info("b", goal_kinds={"on": _row(True)})}
    g = _goal("on", "cup", "", "nook@room")                                                    # only robot a knows the nook
    assert sch.feasible_robots(g, robots) == ["a"]


# ---- the footprint of a kind is fleet-wide
def test_equal_reports_are_used_for_every_goal_of_the_kind():
    spec_a = {"objects": ["object"], "places": ["to", "from"]}
    spec_b = {"places": ["from", "to"], "objects": ["object"]}                                 # the same, written in another order
    robots = {"a": _info("a", goal_kinds={"install": _row(True, spec_a)}), "b": _info("b", goal_kinds={"install": _row(True, spec_b)})}
    specs, clash = kinds.fleet_kinds(robots)
    assert clash == {} and specs == {"install": {"objects": ["object"], "places": ["from", "to"]}}


def test_the_declared_footprint_replaces_the_rule_in_the_graph():
    cfg = make_cfg()
    g = _goal("install", "pipe", "table@room", "shelf@hall")
    assert footprint(g, cfg).places == {"tbl", "shelf"}                                        # nobody reports: from and to
    only_to = {"install": {"objects": [], "places": ["to"]}}
    assert footprint(g, cfg, only_to) == Footprint(objects=frozenset(), places=frozenset({"shelf"}))
    extra = _goal("install", "pipe", "", "", wall="drawer@room")                               # a slot the household goals do not have
    assert footprint(extra, cfg, {"install": {"objects": ["object"], "places": ["wall"]}}).places == {"drawer"}


def test_a_container_kind_a_robot_reports_without_footprint_keeps_the_old_rule():
    cfg = make_cfg()
    specs, _ = kinds.fleet_kinds({"a": _info("a", goal_kinds={"open": _row(True)})})
    g = _goal("open", "drawer@room")
    assert footprint(g, cfg, specs) == ref_footprint(g, cfg)


def test_two_robots_that_declare_one_kind_differently_are_an_error(caplog):
    cfg = make_cfg()
    sch = Scheduler(cfg)
    robots = {"a": _info("a", goal_kinds={"install": _row(True, {"objects": ["object"], "places": ["to"]})}),
              "b": _info("b", goal_kinds={"install": _row(True, {"objects": ["object"], "places": ["from", "to"]})})}
    specs, clash = kinds.fleet_kinds(robots)
    assert "install" not in specs and set(clash) == {"install"} and set(clash["install"]) == {"a", "b"}
    line = kinds.conflict_lines(clash)[0]
    assert "install" in line and "a objects=" in line and "b objects=" in line
    with caplog.at_level(logging.ERROR, logger="robot_fleet.scheduler"):
        assert sch.feasible_robots(_goal("install", "pipe", "", "tbl@hall"), robots) == []
        assert sch.feasible_robots(_goal("install", "pipe", "", "tbl@hall"), robots) == []
    assert [r.getMessage() for r in caplog.records] == [line]                                  # named in the log, once
    assert sch.feasible_robots(_goal("on", "cup"), {**robots, "c": _info("c")}) == ["c"]   # other kinds are not touched


# ---- what the spoke reads
@pytest.mark.anyio
async def test_the_spoke_reads_goal_kinds_and_question_kinds(monkeypatch):
    answer = {"version": "1", "plan_actions": ["Pick"], "places": [], "site": "s", "goal_kinds": INSTALL,
              "question_kinds": ["confirm", "pex.clip_decision", 7]}

    async def fake_get(self, path):
        return answer

    monkeypatch.setattr(HttpSpoke, "_get", fake_get)
    info = await HttpSpoke("a", "http://x").manifest()
    assert info.goal_kinds == INSTALL and info.question_kinds == ["confirm", "pex.clip_decision"]
    answer.update(goal_kinds=["nonsense"], question_kinds="nonsense")
    info = await HttpSpoke("a", "http://x").manifest()
    assert info.goal_kinds == {} and info.question_kinds == []
    del answer["goal_kinds"], answer["question_kinds"]                                          # a robot from before the pack schema
    info = await HttpSpoke("a", "http://x").manifest()
    assert info.goal_kinds == {} and info.question_kinds == []


def test_robot_info_defaults_report_nothing():
    info = RobotInfo(id="a")
    assert info.goal_kinds == {} and info.question_kinds == []
