"""Test-local FleetConfig builder: the real one if robot_fleet.config exists, else a SimpleNamespace twin."""

from types import SimpleNamespace

from robot_fleet.models import Goal, RobotInfo

PLACES = {
    "tbl": {"a": "table@room", "b": "tbl@hall"},
    "shelf": {"a": "shelf@room", "b": "shelf@hall"},
    "drawer": {"a": "drawer@room", "b": "drawer@hall"},
    "only_a": {"a": "nook@room"},
}


def make_cfg(on_fail="continue_independent", order_words=(), exclusive=("tbl", "shelf"), places=None, robots=("a", "b")):
    places = PLACES if places is None else places
    try:
        from robot_fleet.config import FleetConfig
        return FleetConfig(source="test", robots=[{"id": r, "url": f"http://x/{r}"} for r in robots],
                           places=places, exclusive=list(exclusive),
                           policy={"on_fail": on_fail, "order_words": list(order_words)})
    except ImportError:
        pass

    def robot_key(logical, rid):
        return places.get(logical, {}).get(rid)

    def logical_of(rid, key):
        for lg, m in places.items():
            if m.get(rid) == key:
                return lg
        return None

    return SimpleNamespace(robots=[SimpleNamespace(id=r, url="", real=False) for r in robots], places=places,
                           exclusive=list(exclusive),
                           policy=SimpleNamespace(on_fail=on_fail, order_words=list(order_words)),
                           robot_key=robot_key, logical_of=logical_of)


def G(type_, obj="", frm="", to=""):
    return Goal.model_validate({"type": type_, "object": obj, "from": frm, "to": to})


def info(rid, actions=("MoveTo", "Pick", "Place", "PutIn", "Open", "Close", "Say")):
    return RobotInfo(id=rid, plan_actions=list(actions), real=False)


def robots(*ids):
    return {r: info(r) for r in ids}
