import pytest

from robot_fleet.config import ConfigError, FleetConfig, load

GOOD = """
source: "owner, 2026-11-21"
robots:
  - {id: a, url: "http://127.0.0.1:8001", real: false}
  - {id: b, url: "http://127.0.0.1:8002", real: false}
places:
  living_table: {a: "table@living room", b: "desk@living room"}
exclusive: [living_table]
policy: {approval: auto}
"""


def _w(tmp_path, text):
    p = tmp_path / "fleet.yaml"
    p.write_text(text)
    return p


def test_valid_and_lookups(tmp_path):
    cfg = load(_w(tmp_path, GOOD))
    assert cfg.policy.approval == "auto" and cfg.policy.liveness_s == 10.0
    assert cfg.robot_key("living_table", "b") == "desk@living room"
    assert cfg.robot_key("living_table", "zz") is None and cfg.robot_key("nope", "a") is None
    assert cfg.logical_of("b", "desk@living room") == "living_table"
    assert cfg.logical_of("a", "desk@living room") is None


def test_real_default_true(tmp_path):
    cfg = load(_w(tmp_path, 'source: x\nrobots: [{id: a, url: "http://h"}]\n'))
    assert cfg.robots[0].real is True


def test_no_label_refused(tmp_path):
    with pytest.raises(ConfigError, match="source"):
        load(_w(tmp_path, 'robots: [{id: a, url: "http://h"}]\n'))


def test_assumed_is_a_label(tmp_path):
    assert load(_w(tmp_path, 'assumed: true\nrobots: [{id: a, url: "http://h"}]\n')).assumed


def test_bad_types_name_field(tmp_path):
    with pytest.raises(ConfigError, match=r"robots\.0\.real"):
        load(_w(tmp_path, 'source: x\nrobots: [{id: a, url: "http://h", real: maybe}]\n'))
    with pytest.raises(ConfigError, match=r"robots\.0\.id"):
        load(_w(tmp_path, 'source: x\nrobots: [{id: "A B", url: "http://h"}]\n'))
    with pytest.raises(ConfigError, match=r"policy\.on_fail"):
        load(_w(tmp_path, 'source: x\nrobots: [{id: a, url: "http://h"}]\npolicy: {on_fail: nope}\n'))
    with pytest.raises(ConfigError):
        load(_w(tmp_path, "- just a list\n"))
    with pytest.raises(ConfigError):
        load(tmp_path / "missing.yaml")


def test_approval_auto_with_real_refused(tmp_path):
    with pytest.raises(ConfigError, match="approval"):
        load(_w(tmp_path, 'source: x\nrobots: [{id: a, url: "http://h"}]\npolicy: {approval: auto}\n'))
    with pytest.raises(ValueError):
        FleetConfig(robots=[{"id": "a", "url": "u"}], policy={"approval": "auto"})


def test_duplicate_ids_and_unknowns(tmp_path):
    with pytest.raises(ConfigError, match="unique"):
        load(_w(tmp_path, 'source: x\nrobots: [{id: a, url: u}, {id: a, url: v}]\n'))
    with pytest.raises(ConfigError, match="understand_with"):
        load(_w(tmp_path, 'source: x\nrobots: [{id: a, url: u}]\npolicy: {understand_with: q}\n'))
    with pytest.raises(ConfigError, match="exclusive"):
        load(_w(tmp_path, 'source: x\nrobots: [{id: a, url: u}]\nexclusive: [t]\n'))


def test_voice_policy_defaults_to_the_fleet_speaking_and_robots_silent_and_refuses_other_values():
    from pydantic import ValidationError
    from robot_fleet.config import PolicyCfg
    assert PolicyCfg().fleet_voice is True and PolicyCfg().robot_voice == "off"
    assert PolicyCfg(robot_voice="failures").robot_voice == "failures"
    with pytest.raises(ValidationError):
        PolicyCfg(robot_voice="loud")


# ── an empty file is a fleet with no robots (they are added in the dashboard) ──
@pytest.mark.parametrize("text", ["", "\n\n", "# robots are added in the dashboard\n"])
def test_empty_file_is_a_fleet_without_robots(tmp_path, text):
    cfg = load(_w(tmp_path, text))
    assert cfg.robots == [] and cfg.assumed and cfg.places == {}        # the label says: nothing was declared, nothing is claimed


def test_a_file_with_content_still_needs_a_label_and_a_mapping(tmp_path):
    with pytest.raises(ConfigError, match="source"):
        load(_w(tmp_path, "places: {}\n"))
    with pytest.raises(ConfigError, match="mapping"):
        load(_w(tmp_path, "- just a list\n"))


def test_robots_may_be_left_out_of_a_labelled_file(tmp_path):
    assert load(_w(tmp_path, "source: x\n")).robots == []
