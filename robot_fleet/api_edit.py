"""Routes that edit the fleet at runtime: GET /fleet/config, PUT and DELETE /fleet/robots/{id} (docs/API.md).

What: add, replace and remove a member robot; write the change back to fleet.yaml when the manager has a path.
Why: the dashboard lets an operator choose the robots of a fleet; a restart must keep the choice.
Off: not calling the routes changes nothing. Event: `robots_changed` {change, id, robots} on every change.
"""

from __future__ import annotations

from typing import Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .api import RobotOut
from .config import ConfigError, PolicyCfg, save
from .fleet_edit import apply, config_view, with_robot, without_robot
from .orchestrator import Orchestrator


class RobotCfgOut(BaseModel):
    id: str
    url: str
    real: bool


class FleetConfigOut(BaseModel):
    robots: list[RobotCfgOut]
    places: dict[str, dict[str, str]]            # logical place -> robot id -> that robot's ENV key
    exclusive: list[str]
    policy: PolicyCfg
    persisted: bool                              # True: edits are written back to the yaml the manager was started with


class RobotPut(BaseModel):
    url: str = Field(pattern=r"^https?://\S+$")
    real: bool                                   # required, no default: a robot whose realness is not stated is refused
    places: Optional[dict[str, str]] = None      # this robot's ENV key per logical place; None keeps an existing robot's keys


class RobotPutOut(RobotOut):
    persisted: bool


class RobotDeleteOut(BaseModel):
    id: str
    persisted: bool
    warnings: list[str] = Field(default_factory=list)


def add_edit_routes(app: FastAPI, orch: Orchestrator, config_path: Optional[str] = None) -> None:
    persisted = config_path is not None

    def commit(new) -> None:
        """Write (if a path is set), then replace the live config. A failed write changes nothing."""
        try:
            if config_path is not None:
                save(new, config_path)
        except (OSError, ConfigError) as e:
            raise HTTPException(500, f"the change was not applied: cannot write {config_path}: {e}")
        apply(orch.cfg, new)

    @app.get("/fleet/config", response_model=FleetConfigOut)
    async def fleet_config() -> dict:
        return {**config_view(orch.cfg), "persisted": persisted}

    @app.put("/fleet/robots/{robot_id}", response_model=RobotPutOut)
    async def put_robot(robot_id: str, body: RobotPut) -> dict:
        old = next((r for r in orch.cfg.robots if r.id == robot_id), None)
        try:
            new = with_robot(orch.cfg, robot_id, body.url, body.real, body.places)
        except ConfigError as e:
            raise HTTPException(422, str(e))
        if old is not None and old.url != body.url and (why := orch.robot_blockers(robot_id)):
            raise HTTPException(409, f"robot {robot_id}: its url cannot change now: " + "; ".join(why))
        commit(new)
        await orch.robots_changed("added" if old is None else "edited", robot_id)
        return {**next(v for v in orch.robots_view() if v["id"] == robot_id), "persisted": persisted}

    @app.delete("/fleet/robots/{robot_id}", response_model=RobotDeleteOut)
    async def delete_robot(robot_id: str) -> dict:
        if not any(r.id == robot_id for r in orch.cfg.robots):
            raise HTTPException(404, f"unknown robot {robot_id}")
        if why := orch.robot_blockers(robot_id):
            raise HTTPException(409, f"robot {robot_id} cannot be removed now: " + "; ".join(why))
        try:
            new, warnings = without_robot(orch.cfg, robot_id)
        except ConfigError as e:
            raise HTTPException(422, str(e))
        commit(new)
        await orch.robots_changed("deleted", robot_id)
        return {"id": robot_id, "persisted": persisted, "warnings": warnings}
