"""Pure helpers of demos/run_symbolic.py: reducing a robot event for a drawing, naming an object in a world (invented data, no network)."""

import importlib.util
import sys
from pathlib import Path

DEMOS = Path(__file__).resolve().parent.parent / "demos"
sys.path.insert(0, str(DEMOS))
spec = importlib.util.spec_from_file_location("run_symbolic_demo", DEMOS / "run_symbolic.py")
rs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rs)

OBJS = [{"body": "cup_1", "cls": "cup", "color": "red", "at": "p1"}, {"body": "cup_2", "cls": "cup", "color": "blue", "at": "p2"},
        {"body": "big_box_1", "cls": "big_box", "color": "", "at": "p3"}]


def test_find_object_by_class_colour_and_id():
    assert rs.find_object("red cup", OBJS) == ["cup_1"]
    assert rs.find_object("cup", OBJS) == ["cup_1", "cup_2"]          # ambiguous: the caller must not guess
    assert rs.find_object("big box", OBJS) == ["big_box_1"]
    assert rs.find_object("cup_2", OBJS) == ["cup_2"]
    assert rs.find_object("lamp", OBJS) == []


def test_reduce_event_keeps_world_and_drops_the_rest():
    ev = {"event": "step_done", "index": 2, "status": "success", "skill": "pick", "log_image": "AAAA",
          "world": {"arrived": "x", "holding": "cup", "found": None, "opened": [], "on": [], "p": 1}}
    row = rs.reduce_event(ev, "a", 1.23456)
    assert row["t_s"] == 1.235 and row["robot"] == "a" and row["status"] == "success"
    assert set(row["world"]) == {"arrived", "holding", "found", "opened", "on"}
    assert "log_image" not in row
    assert rs.reduce_event({"event": "step_log", "log_image": "AAAA"}, "a", 0) is None
