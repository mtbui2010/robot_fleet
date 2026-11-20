import pytest

from robot_fleet.config import FleetConfig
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
