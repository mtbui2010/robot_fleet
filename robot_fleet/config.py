"""fleet.yaml: declared, labelled data (docs/SPEC.md section 2). No robot or site fact lives in code."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal, Optional

import yaml
from pydantic import BaseModel, ValidationError, field_validator, model_validator

from .atomic import write_text_atomic


class ConfigError(ValueError):
    """A fleet.yaml problem; the message names the field."""


class RobotCfg(BaseModel):
    id: str
    url: str
    real: bool = True            # a robot that does not declare `real` is REAL
    start_hint: Optional[str] = None   # OPTIONAL data: how to start this robot; `preflight` prints it when the robot does not answer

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
    # the fleet speaks for the whole fleet (narrator.py). robot_voice: what of a robot's OWN lines is forwarded (off | failures | all)
    fleet_voice: bool = True
    robot_voice: Literal["off", "failures", "all"] = "off"
    # who gets a READY goal (assign.py). first_idle: the idle robot with the fewest goals (the rule before measured history existed).
    # earliest_finish: the robot with the smallest estimated finish time; the estimate is the median of the robot's own measured
    # durations for that goal kind, and a goal with no estimate for some feasible robot uses first_idle (never a guess)
    assign: Literal["first_idle", "earliest_finish"] = "first_idle"
    est_window: int = 5          # N: the last N measured successful durations of a robot for a goal kind (owner, 2026-11-22)
    # a goal waits for a busy, better robot while the idle one would finish later by MORE than wait_margin_s. 0 = any measured gain
    # (no invented number steers the choice); max_wait_s caps the wait. max_wait_s is ASSUMED (owner, 2026-11-22), not measured
    wait_margin_s: float = 0.0
    max_wait_s: float = 120.0
    # robot health from the history: a robot whose last health_k counted outcomes of a goal kind all failed is chosen last for it
    avoid_failing: bool = False
    health_k: int = 2            # K (owner, 2026-11-22)
    history_path: Optional[str] = None   # a JSON file with the measured outcomes (loaded at start, written on every outcome); None: memory only
    # a question a robot asks WHILE it runs a goal (not while understanding) is relayed to the person and the answer is sent back on the
    # goal's socket (orchestrator.py, spoke.py). Off (the default): such a question is not seen by the manager, as before
    relay_run_questions: bool = False


class FleetConfig(BaseModel):
    source: Optional[str] = None
    assumed: bool = False
    robots: list[RobotCfg] = []      # none yet: robots are added in the dashboard (PUT /fleet/robots/{id})
    places: dict[str, dict[str, str]] = {}
    exclusive: list[str] = []
    # objects that exist once PER ROBOT (each robot works its own copy, e.g. the same pipe type at two separate wall sections): two goals on
    # such an object do not depend on each other and are not tied to one robot. Compared case-insensitively; an entry may use fnmatch
    # wildcards (`*pex*`: a model may name the object 'PEX pipe' or 'pex water line'). [] (the default): every
    # object name is one shared object, as before
    per_robot_objects: list[str] = []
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


def build(raw: dict) -> FleetConfig:
    """Validate a raw mapping into a FleetConfig; the error names the fields (no label check: see `load`)."""
    try:
        return FleetConfig(**raw)
    except ValidationError as e:
        raise ConfigError("; ".join(f"{_loc(x)}: {x['msg']}" for x in e.errors())) from e


def load(path) -> FleetConfig:
    p = Path(path)
    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as e:
        raise ConfigError(f"{p}: cannot read: {e}") from e
    if raw is None:                  # an empty file (or only comments): a fleet with no robots; `assumed` = nothing was declared
        return build({"assumed": True})
    if not isinstance(raw, dict):
        raise ConfigError(f"{p}: the top level must be a mapping")
    if not raw.get("source") and raw.get("assumed") is not True:
        raise ConfigError("source: the file has no `source` label and `assumed` is not true")
    return build(raw)


def save(cfg: FleetConfig, path) -> None:
    """Write the config back atomically (temp file in the same folder, then rename). Keeps `source` / `assumed`.

    Comments of the old file are not kept (yaml dump). Refuses a config without a label: `load` would refuse the file.
    """
    if not cfg.source and not cfg.assumed:
        raise ConfigError("source: the config has no `source` label and `assumed` is not true; not written")
    raw = cfg.model_dump(mode="json")
    labels = {k: raw.pop(k) for k in ("source", "assumed")}
    head = {k: v for k, v in labels.items() if v not in (None, False)}
    text = yaml.safe_dump({**head, **raw}, sort_keys=False, allow_unicode=True)
    write_text_atomic(path, text)
