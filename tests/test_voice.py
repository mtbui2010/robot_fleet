"""voice.py + readback.py: made-up goals, robots and a made-up language pack. Pure: no sockets."""

import pytest

from robot_fleet import voice
from robot_fleet.readback import waves


def goal(gid, type_="on", obj="", frm="", to="", after=()):
    return {"goal_id": gid, "goal": {"type": type_, "object": obj, "from": frm, "to": to}, "after": list(after)}


# ---------------------------------------------------------------- waves
def test_two_independent_goals_run_in_one_wave_on_different_robots():
    gs = [goal("g1", obj="cup"), goal("g2", obj="book")]
    cands = {"g1": ["a", "b"], "g2": ["a", "b"]}
    assert waves(gs, cands) == [[("g1", "a"), ("g2", "b")]]


def test_a_goal_that_comes_after_another_is_a_later_wave():
    gs = [goal("g1", obj="cup"), goal("g2", obj="book", after=["g1"])]
    assert waves(gs, {"g1": ["a", "b"], "g2": ["a", "b"]}) == [[("g1", "a")], [("g2", "b")]]


def test_two_goals_for_one_robot_are_not_called_parallel():
    gs = [goal("g1"), goal("g2")]
    assert waves(gs, {"g1": ["a"], "g2": ["a"]}) == [[("g1", "a")], [("g2", "a")]]


def test_a_chain_on_one_object_stays_on_the_robot_that_started_it():
    gs = [goal("g1", obj="cup"), goal("g2", obj="cup", after=["g1"])]
    assert waves(gs, {"g1": ["a", "b"], "g2": ["a", "b"]}) == [[("g1", "a")], [("g2", "a")]]


def test_waves_empty_and_no_candidates():
    assert waves([], {}) == []
    assert waves([goal("g1")], {}) == [[("g1", None)]]


# ---------------------------------------------------------------- phrases
def test_goal_phrase_uses_the_kind_and_names_places():
    assert voice.goal_phrase({"type": "on", "object": "cup", "to": "table@hall"}) == "put the cup on the table in the hall"
    assert voice.goal_phrase({"type": "on", "object": "cup", "from": "desk@lab", "to": "table@hall"}) == \
        "move the cup from the desk in the lab to the table in the hall"
    assert voice.goal_phrase({"type": "go", "to": "nook@room"}) == "go to the nook in the room"


def test_an_unknown_goal_kind_uses_the_default_template():
    assert voice.goal_phrase({"type": "wave", "object": "hand"}) == "wave hand"


def test_say_fills_a_template_and_is_empty_for_unknown_kind_or_missing_field():
    assert voice.say("question", "en", robot="a", text="Which one?") == "Robot a asks: Which one?"
    assert voice.say("no_such_kind", "en") == ""
    assert voice.say("question", "en", robot="a") == ""          # a field is missing: nothing, not a half sentence


def test_lang_hook_falls_back_to_english_and_a_pack_overrides_only_what_it_has():
    assert voice.say("stop_idle", "xx") == voice.say("stop_idle", "en")
    voice.register_pack("xx", {"say": {"stop_idle": "NOBODY MOVED"}})
    try:
        assert voice.say("stop_idle", "xx-YY") == "NOBODY MOVED"              # 'xx-YY' counts as 'xx'
        assert voice.say("question", "xx", robot="a", text="t") == "Robot a asks: t"   # other keys: English
    finally:
        voice._EXTRA.pop("xx", None)
        voice.load_pack.cache_clear()


# ---------------------------------------------------------------- read-back
def test_readback_parallel_then_sequential_with_robots_and_real_ones():
    gs = [goal("g1", obj="cup", to="table@hall"), goal("g2", obj="book", to="shelf@hall"),
          goal("g3", "go", to="nook@room", after=["g1", "g2"])]
    cands = {g["goal_id"]: ["x", "y"] for g in gs}
    text = voice.readback(gs, cands, {"x": False, "y": True})
    assert text == ("I plan to put the cup on the table in the hall on robot x and put the book on the shelf in the hall "
                    "on robot y in parallel, then go to the nook in the room on robot x. "
                    "Robot y is a real robot and will move for real. Shall I start?")


def test_readback_a_robot_with_no_declared_real_is_real():
    text = voice.readback([goal("g1", "go", to="nook@room")], {"g1": ["x"]}, {})
    assert "Robot x is a real robot" in text


def test_readback_simulated_only_has_no_real_note():
    text = voice.readback([goal("g1", "go", to="nook@room")], {"g1": ["x"]}, {"x": False})
    assert "real" not in text and text.endswith("Shall I start?")


def test_readback_of_no_goals_is_nothing():
    assert voice.readback([], {}, {}) == ""


def test_failure_reason():
    assert voice.failure_reason({"code": "grasp", "msg": "slip"}) == "grasp: slip"
    assert voice.failure_reason({"status": "failed"}) == "failed"
    assert voice.failure_reason(None) == ""
