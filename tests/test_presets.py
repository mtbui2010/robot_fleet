"""Every demos/fleet.*.yaml is a valid config that says what must be running; the two sim presets match kcare_sim's release defaults."""
from pathlib import Path

import pytest

from robot_fleet.config import load

DEMOS = Path(__file__).resolve().parents[1] / "demos"
PRESETS = sorted(DEMOS.glob("fleet.*.yaml"))


def test_presets_exist():
    assert {p.name for p in PRESETS} >= {"fleet.symbolic.yaml", "fleet.sim.yaml", "fleet.sim_two_humble.yaml"}


@pytest.mark.parametrize("path", PRESETS, ids=lambda p: p.name)
def test_preset_loads_and_has_a_needs_line(path):
    cfg = load(path)
    assert cfg.robots
    assert any(line.startswith("# needs:") for line in path.read_text().splitlines()[:6])


@pytest.mark.parametrize("path", PRESETS, ids=lambda p: p.name)
def test_every_robot_of_a_preset_says_how_to_start_it(path):
    assert all(r.start_hint for r in load(path).robots)


def test_sim_is_the_two_ros_releases():
    robots = {r.id: r for r in load(DEMOS / "fleet.sim.yaml").robots}
    assert set(robots) == {"humble", "jazzy"}
    assert robots["humble"].url == "http://127.0.0.1:8001" and robots["jazzy"].url == "http://127.0.0.1:8002"
    assert not robots["humble"].real and not robots["jazzy"].real
    assert "ROS_DISTRO=jazzy" in robots["jazzy"].start_hint


def test_two_humble_keeps_the_old_pair_with_sim_b_on_8003():
    robots = {r.id: r for r in load(DEMOS / "fleet.sim_two_humble.yaml").robots}
    assert set(robots) == {"a", "b"} and robots["b"].url == "http://127.0.0.1:8003"
    assert "KCARE_SIM_CONTAINER=kcare_sim_b" in robots["b"].start_hint and "PORT=8003" in robots["b"].start_hint


def test_places_of_each_preset_name_only_its_robots():
    for path in PRESETS:
        cfg = load(path)
        ids = {r.id for r in cfg.robots}
        for logical, per_robot in cfg.places.items():
            assert set(per_robot) <= ids, (path.name, logical)
