import pytest

from robot_fleet.config import FleetConfig, RobotCfg
from robot_fleet.fakes import FakeSpoke
from robot_fleet.registry import Registry
from robot_fleet.spoke import HttpSpoke

CFG = FleetConfig(source="t", robots=[{"id": "a", "url": "http://x:1", "real": False},
                                      {"id": "b", "url": "http://x:2", "real": False}])


@pytest.mark.anyio
async def test_refresh_and_lost():
    a, b = FakeSpoke("a", places=["p"]), FakeSpoke("b")
    b.reachable = False
    reg = Registry(CFG, {"a": a, "b": b})
    infos = await reg.refresh()
    assert set(infos) == {"a"} and reg.lost == {"b"}
    assert infos["a"].places == ["p"] and infos["a"].real is False
    b.reachable = True
    infos = await reg.refresh()
    assert set(infos) == {"a", "b"} and reg.lost == set()


def test_default_builds_http_spokes():
    reg = Registry(CFG)
    assert set(reg.spokes) == {"a", "b"} and isinstance(reg.spokes["a"], HttpSpoke)
    assert reg.spokes["b"].url == "http://x:2"


@pytest.mark.anyio
async def test_declared_real_wins():
    cfg = FleetConfig(source="t", robots=[{"id": "a", "url": "u"}])
    infos = await Registry(cfg, {"a": FakeSpoke("a", real=False)}).refresh()
    assert infos["a"].real is True


def test_sync_adds_replaces_and_drops_spokes():
    cfg = FleetConfig(source="t", robots=[{"id": "a", "url": "http://x:1", "real": False}])
    made = []
    reg = Registry(cfg, make_spoke=lambda rid, url: made.append((rid, url)) or FakeSpoke(rid))
    first = reg.spokes["a"]
    reg.sync()
    assert reg.spokes["a"] is first and len(made) == 1                      # nothing changed: nothing rebuilt
    cfg.robots[0] = RobotCfg(id="a", url="http://x:9", real=False)
    cfg.robots.append(RobotCfg(id="b", url="http://x:2", real=False))
    reg.sync()
    assert made[1:] == [("a", "http://x:9"), ("b", "http://x:2")] and reg.spokes["a"] is not first
    reg.lost.add("b")
    cfg.robots.pop()
    reg.sync()
    assert set(reg.spokes) == {"a"} and reg.lost == set()


def test_sync_with_no_robots_does_nothing():
    reg = Registry(FleetConfig(source="t", robots=[]))
    reg.sync()
    assert reg.spokes == {}
