import pytest

from robot_fleet.graph import GraphError, build_graph, build_plan, footprint
from robot_fleet.models import GoalState
from _fleetcfg import G, make_cfg

CUP_TBL = G("on", "cup", "", "table@room")
BOOK_SHELF = G("on", "book", "", "shelf@room")


def test_footprint_logical_and_private():
    cfg = make_cfg()
    fp = footprint(G("on", "cup", "nowhere@x", "tbl@hall"), cfg)
    assert fp.objects == {"cup"} and fp.places == {"tbl"}    # reverse lookup over every robot; private place ignored


def test_footprint_container_kinds():
    cfg = make_cfg()
    assert footprint(G("open", "drawer@room"), cfg).places == {"drawer"}
    assert footprint(G("in", "cup", "", "drawer@hall"), cfg).places == {"drawer"}


def test_independent():
    p = build_plan("p", "x", [CUP_TBL, BOOK_SHELF], make_cfg())
    assert [n.after for n in p.nodes.values()] == [[], []]
    assert all(n.state == GoalState.READY for n in p.nodes.values())
    assert p.order == ["g1", "g2"]


def test_shared_object():
    p = build_plan("p", "x", [G("on", "cup", "", "table@room"), G("on", "cup", "", "shelf@room")], make_cfg())
    assert p.nodes["g2"].after == ["g1"] and p.nodes["g2"].state == GoalState.PENDING


def test_shared_place():
    p = build_plan("p", "x", [CUP_TBL, G("on", "book", "", "tbl@hall")], make_cfg())   # same logical place, other key
    assert p.nodes["g2"].after == ["g1"]


def test_private_place_conflicts_with_nothing():
    p = build_plan("p", "x", [G("on", "cup", "", "z@q"), G("on", "book", "", "z@q")], make_cfg())
    assert p.nodes["g2"].after == []


def test_container_chain():
    goals = [G("open", "drawer@room"), G("in", "cup", "", "drawer@room"), G("close", "drawer@room")]
    p = build_plan("p", "open the drawer, put the cup in, close", goals, make_cfg())
    assert p.nodes["g1"].after == []
    assert p.nodes["g2"].after == ["g1"]
    assert p.nodes["g3"].after == ["g1", "g2"]
    assert p.nodes["g1"].state == GoalState.READY and p.nodes["g3"].state == GoalState.PENDING


def test_order_hint():
    p = build_plan("p", "x", [CUP_TBL, BOOK_SHELF], make_cfg(), order_hints=[(0, 1)])
    assert p.nodes["g2"].after == ["g1"]


def test_order_words_from_text_only_when_declared():
    goals = [CUP_TBL, BOOK_SHELF]
    assert build_plan("p", "do a then b", goals, make_cfg()).nodes["g2"].after == []
    cfg = make_cfg(order_words=["then"])
    assert build_plan("p", "do a then b", goals, cfg).nodes["g2"].after == ["g1"]
    assert build_plan("p", "authentication", goals, cfg).nodes["g2"].after == []


def test_cycle():
    with pytest.raises(GraphError):
        build_plan("p", "x", [CUP_TBL, BOOK_SHELF], make_cfg(), order_hints=[(0, 1), (1, 0)])
    with pytest.raises(GraphError):   # shared object edge g1->g2 plus a backwards hint
        build_graph([G("on", "cup", "", "table@room"), G("on", "cup", "", "shelf@room")], make_cfg(), [(1, 0)])


def test_three_goal_mixed():
    goals = [G("open", "drawer@room"), G("in", "cup", "", "drawer@room"), BOOK_SHELF]
    g = build_graph(goals, make_cfg())
    assert g == {"g1": set(), "g2": {"g1"}, "g3": set()}
