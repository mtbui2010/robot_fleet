"""fleet.yaml: declared, labelled data (docs/SPEC.md section 2). No robot or site fact lives in code."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal, Optional

import yaml
from pydantic import BaseModel, ValidationError, field_validator, model_validator


class ConfigError(ValueError):
    """A fleet.yaml problem; the message names the field."""


class RobotCfg(BaseModel):
    id: str
    url: str
    real: bool = True            # a robot that does not declare `real` is REAL

    @field_validator("id")
    @classmethod
    def _id_ok(cls, v: str) -> str:
        if not re.fullmatch(r"[a-z0-9_]+", v):
            raise ValueError("must match [a-z0-9_]+")
        return v


class PolicyCfg(BaseModel):
    on_fail: Literal["continue_independent", "stop_all"] = "continue_independent"
    approval: Literal["required", "auto"] = "required"
    understand_with: str = "first_idle"
    liveness_s: float = 10.0     # ASSUMED (SPEC section 6)
    order_words: list[str] = []
    # a goal that shares an OBJECT with an earlier goal runs on the robot that ran that goal. Needed when the robots' worlds are separate
    # (two simulated houses: an object moved in one world is not moved in the other); in one shared real space it only saves a handover
    sticky_chains: bool = True


class FleetConfig(BaseModel):
    source: Optional[str] = None
    assumed: bool = False
    robots: list[RobotCfg]
    places: dict[str, dict[str, str]] = {}
    exclusive: list[str] = []
    policy: PolicyCfg = PolicyCfg()

    @model_validator(mode="after")
    def _check(self) -> "FleetConfig":
        ids = [r.id for r in self.robots]
        if len(set(ids)) != len(ids):
            raise ValueError("robots: ids must be unique")
        if self.policy.approval == "auto" and any(r.real for r in self.robots):
            raise ValueError("policy.approval: 'auto' is refused while any robot is real")
        uw = self.policy.understand_with
        if uw != "first_idle" and uw not in ids:
            raise ValueError(f"policy.understand_with: unknown robot '{uw}'")
        for name in self.exclusive:
            if name not in self.places:
                raise ValueError(f"exclusive: '{name}' is not in places")
        return self

    def robot_key(self, logical: str, robot_id: str) -> Optional[str]:
        """The robot's own ENV key of a logical place, or None."""
        return self.places.get(logical, {}).get(robot_id)

    def logical_of(self, robot_id: str, key: str) -> Optional[str]:
        """Reverse lookup: the logical place whose key for this robot is `key`."""
        for logical, per_robot in self.places.items():
            if per_robot.get(robot_id) == key:
                return logical
        return None


def _loc(err: dict) -> str:
    return ".".join(str(p) for p in err.get("loc", ())) or "(file)"


def load(path) -> FleetConfig:
    p = Path(path)
    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as e:
        raise ConfigError(f"{p}: cannot read: {e}") from e
    if not isinstance(raw, dict):
        raise ConfigError(f"{p}: the top level must be a mapping")
    if not raw.get("source") and raw.get("assumed") is not True:
        raise ConfigError("source: the file has no `source` label and `assumed` is not true")
    try:
        return FleetConfig(**raw)
    except ValidationError as e:
        errs = e.errors()
        raise ConfigError("; ".join(f"{_loc(x)}: {x['msg']}" for x in errs)) from e
