"""Pure part of the fleet editor and the yaml write-back (made-up robots and places)."""

import os

import pytest

from robot_fleet.config import ConfigError, FleetConfig, load, save
from robot_fleet.fleet_edit import apply, config_view, with_robot, without_robot


def cfg(**kw):
    base = dict(source="test", robots=[{"id": "a", "url": "http://x/a", "real": False},
                                       {"id": "b", "url": "http://x/b", "real": False}],
                places={"tbl": {"a": "table@room", "b": "tbl@hall"}, "only_a": {"a": "nook@room"}},
                exclusive=["tbl"], policy={"understand_with": "b"})
    base.update(kw)
    return FleetConfig(**base)


def test_add_new_robot_with_places():
    new = with_robot(cfg(), "c", "http://x/c", False, {"tbl": "t@c", "fresh": "f@c"})
    assert [r.id for r in new.robots] == ["a", "b", "c"] and new.robots[2].real is False
    assert new.places["tbl"]["c"] == "t@c" and new.places["fresh"] == {"c": "f@c"}


def test_add_without_places_touches_no_place():
    c = cfg()
    assert with_robot(c, "c", "http://x/c", False).places == c.places


def test_edit_keeps_position_and_replaces_keys_only_when_given():
    c = cfg()
    kept = with_robot(c, "a", "http://x/a2", True)
    assert [r.id for r in kept.robots] == ["a", "b"] and kept.robots[0].url == "http://x/a2" and kept.robots[0].real
    assert kept.places == c.places                                   # places omitted: keys unchanged
    repl = with_robot(c, "a", "http://x/a", False, {"tbl": "other@room"})
    assert repl.places["tbl"] == {"a": "other@room", "b": "tbl@hall"}
    assert repl.places["only_a"] == {}                               # a key not named any more is dropped


def test_input_config_is_not_modified():
    c = cfg()
    with_robot(c, "c", "http://x/c", False, {"tbl": "t@c"})
    without_robot(c, "a")
    assert [r.id for r in c.robots] == ["a", "b"] and "c" not in c.places["tbl"] and "a" in c.places["tbl"]


def test_refusals():
    with pytest.raises(ConfigError, match="id"):
        with_robot(cfg(), "Bad Id", "http://x", False)
    with pytest.raises(ConfigError, match="empty"):
        with_robot(cfg(), "c", "http://x/c", False, {"tbl": ""})
    auto = cfg(policy={"approval": "auto"})
    with pytest.raises(ConfigError, match="auto"):
        with_robot(auto, "c", "http://x/c", True)                    # real robot + auto approval
    with pytest.raises(ConfigError, match="auto"):
        with_robot(auto, "a", "http://x/a", True)                    # the same by editing a robot to real


def test_delete_drops_keys_and_resets_understand_with():
    new, warns = without_robot(cfg(), "b")
    assert [r.id for r in new.robots] == ["a"] and new.places["tbl"] == {"a": "table@room"}
    assert new.policy.understand_with == "first_idle" and "understand_with" in warns[0]
    _, none = without_robot(cfg(policy={"understand_with": "a"}), "b")
    assert none == []


def test_delete_last_robot_is_empty_not_an_error():
    new, _ = without_robot(cfg(robots=[{"id": "a", "url": "http://x/a", "real": False}], places={}, exclusive=[],
                                 policy={}), "a")
    assert new.robots == [] and config_view(new)["robots"] == []


def test_config_view_shape():
    v = config_view(cfg())
    assert set(v) == {"robots", "places", "exclusive", "policy"}
    assert v["robots"][0] == {"id": "a", "url": "http://x/a", "real": False}
    assert v["places"]["only_a"] == {"a": "nook@room"} and v["exclusive"] == ["tbl"]
    assert v["policy"]["approval"] == "required" and v["policy"]["understand_with"] == "b"


def test_apply_updates_the_shared_object_in_place():
    live = cfg()
    same = live
    apply(live, with_robot(live, "c", "http://x/c", False))
    assert same is live and [r.id for r in live.robots] == ["a", "b", "c"]


# ------------------------------------------------------------------ write-back
def test_save_round_trip_keeps_labels(tmp_path):
    p = tmp_path / "fleet.yaml"
    p.write_text('source: "owner, 2026"\nrobots:\n  - {id: a, url: "http://x/a", real: false}\n'
                 'places:\n  tbl: {a: "table@living room"}\n')
    c = load(p)
    save(with_robot(c, "b", "http://x/b", False, {"tbl": "tbl@hall"}), p)
    back = load(p)
    assert back.source == "owner, 2026" and [r.id for r in back.robots] == ["a", "b"]
    assert back.places["tbl"] == {"a": "table@living room", "b": "tbl@hall"}
    assert sorted(os.listdir(tmp_path)) == ["fleet.yaml"]            # the temp file is gone


def test_save_keeps_assumed_label(tmp_path):
    p = tmp_path / "f.yaml"
    p.write_text("assumed: true\nrobots:\n  - {id: a, url: 'http://x/a', real: false}\n")
    save(load(p), p)
    assert load(p).assumed is True and load(p).source is None


def test_save_refuses_unlabelled_config_and_keeps_the_file(tmp_path):
    p = tmp_path / "f.yaml"
    p.write_text("source: s\nrobots: []\n")
    with pytest.raises(ConfigError, match="source"):
        save(FleetConfig(robots=[]), p)
    assert p.read_text() == "source: s\nrobots: []\n"


def test_save_failure_leaves_nothing_behind(tmp_path):
    with pytest.raises(OSError):
        save(cfg(), tmp_path / "missing_dir" / "f.yaml")
    assert os.listdir(tmp_path) == []
