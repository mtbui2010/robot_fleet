"""Fleet editing, pure part: the config after adding, replacing or removing one robot (docs/SPEC.md section 6).

What: functions (config in, new validated config out); no IO, no clock, no robot or site fact.
Why: the dashboard chooses the robots of a fleet at runtime; every rule stays in FleetConfig's validators
     (unique ids, `approval: auto` refused while a robot is real, `understand_with` must exist).
Off: nothing calls them unless the /fleet/config and /fleet/robots/{id} edit routes are used.
"""

from __future__ import annotations

from typing import Optional

from .config import ConfigError, FleetConfig, build


def with_robot(cfg: FleetConfig, rid: str, url: str, real: bool, places: Optional[dict[str, str]] = None) -> FleetConfig:
    """The config with robot `rid` added or replaced.

    `places` is the robot's own ENV key of each logical place: given, it replaces all this robot's keys (a logical place
    it does not name loses the key; a new logical place is created); None leaves the keys of an existing robot alone.
    """
    if places is not None and any(not lg or not key for lg, key in places.items()):
        raise ConfigError("places: a logical place and its key must not be empty")
    raw = cfg.model_dump()
    robots = [r for r in raw["robots"] if r["id"] != rid]
    at = next((i for i, r in enumerate(raw["robots"]) if r["id"] == rid), len(robots))   # an edit keeps its position
    robots.insert(at, {"id": rid, "url": url, "real": real})
    raw["robots"] = robots
    if places is not None:
        raw["places"] = _set_keys(raw["places"], rid, places)
    return build(raw)


def _set_keys(all_places: dict[str, dict[str, str]], rid: str, keys: dict[str, str]) -> dict[str, dict[str, str]]:
    out = {lg: {r: k for r, k in per.items() if r != rid} for lg, per in all_places.items()}
    for lg, key in keys.items():
        out.setdefault(lg, {})[rid] = key
    return out


def without_robot(cfg: FleetConfig, rid: str) -> tuple[FleetConfig, list[str]]:
    """The config without robot `rid` and the warnings of what changed besides (its keys go; the logical places stay)."""
    raw = cfg.model_dump()
    raw["robots"] = [r for r in raw["robots"] if r["id"] != rid]
    raw["places"] = _set_keys(raw["places"], rid, {})
    warnings: list[str] = []
    if raw["policy"]["understand_with"] == rid:
        raw["policy"]["understand_with"] = "first_idle"
        warnings.append(f"policy.understand_with named {rid}: it is now first_idle")
    return build(raw), warnings


def config_view(cfg: FleetConfig) -> dict:
    """What GET /fleet/config returns (plus `persisted`, added by the caller)."""
    return {"robots": [{"id": r.id, "url": r.url, "real": r.real} for r in cfg.robots],
            "places": {lg: dict(per) for lg, per in cfg.places.items()},
            "exclusive": list(cfg.exclusive), "policy": cfg.policy.model_dump()}


def apply(live: FleetConfig, new: FleetConfig) -> None:
    """Copy `new` into the live config object in place: the scheduler, registry and orchestrator share that object."""
    for name in type(live).model_fields:
        setattr(live, name, getattr(new, name))
