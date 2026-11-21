"""REST + WebSocket API of the fleet manager (docs/SPEC.md section 6). The OpenAPI is the contract for the dashboard.

Reading never starts a plan: only POST /fleet/requests does.
"""

from __future__ import annotations

import asyncio
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from starlette.websockets import WebSocketDisconnect

from .models import CancelResult, Choice, Outcome
from .orchestrator import ApprovalError, Orchestrator


class ManifestSummary(BaseModel):
    version: str = ""
    plan_actions: list[str] = Field(default_factory=list)
    places: list[str] = Field(default_factory=list)
    site: str = ""


class RobotOut(BaseModel):
    id: str
    url: str
    real: bool
    state: str                                   # idle | busy | lost
    active_goal: Optional[str] = None            # "plan_id:goal_id"
    holding: Optional[str] = None                # what the robot's last goal left in its hand (None: nothing known)
    manifest: Optional[ManifestSummary] = None
    est_s: dict[str, float] = Field(default_factory=dict)         # goal kind -> median measured seconds (history; successes only)
    health: dict[str, dict[str, Any]] = Field(default_factory=dict)   # goal kind -> {state: neutral|ok|failing, failed_in_row, counted}


class RequestIn(BaseModel):
    text: str
    lang: str = "en"


class RequestOut(BaseModel):
    plan_id: str
    state: str


class GoalOut(BaseModel):
    goal_id: str
    goal: dict[str, Any]
    after: list[str]
    robot: Optional[str] = None                  # the robot that has it, or the understanding-time preview
    state: str
    outcome: Optional[Outcome] = None
    choice: Optional[Choice] = None              # why this robot: first idle / earliest finish / avoided a failing robot


class PlanOut(BaseModel):
    plan_id: str
    text: str
    state: str
    goals: list[GoalOut]
    questions: list[str]
    warnings: list[str]
    approved_by: Optional[str] = None


class ApproveIn(BaseModel):
    operator: str


class AnswerIn(BaseModel):
    text: str


class StopOut(BaseModel):
    results: list[CancelResult]
    warnings: list[str]


class ReleaseOut(BaseModel):
    resource: str
    goal_id: str


class Ok(BaseModel):
    ok: bool = True


def create_app(orch: Orchestrator, config_path: Optional[str] = None) -> FastAPI:
    """config_path: the yaml the manager was started with; fleet edits are written back to it (None: memory only)."""
    app = FastAPI(title="robot_fleet", version="0.1.0")
    app.add_middleware(CORSMiddleware, allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
                       allow_methods=["*"], allow_headers=["*"])
    app.state.orchestrator = orch
    from .api_edit import add_edit_routes        # here: api_edit imports RobotOut from this module
    add_edit_routes(app, orch, config_path)

    def plan_or_404(plan_id: str):
        plan = orch.plans.get(plan_id)
        if plan is None:
            raise HTTPException(404, f"unknown plan {plan_id}")
        return plan

    @app.get("/fleet/robots", response_model=list[RobotOut])
    async def robots() -> list[dict]:
        await orch.refresh_robots()
        return orch.robots_view()

    @app.get("/fleet/history")
    async def history() -> dict:
        """The measured outcomes behind estimates and robot health (read only)."""
        return orch.assign.view()

    @app.post("/fleet/requests", response_model=RequestOut)
    async def submit(body: RequestIn) -> dict:
        pid = await orch.submit(body.text, body.lang)
        return {"plan_id": pid, "state": orch.plans[pid].state.value}

    @app.get("/fleet/plans", response_model=list[PlanOut])
    async def plans() -> list[dict]:
        return [orch.plan_view(p) for p in orch.plans.values()]

    @app.get("/fleet/plans/{plan_id}", response_model=PlanOut)
    async def plan(plan_id: str) -> dict:
        return orch.plan_view(plan_or_404(plan_id))

    @app.post("/fleet/plans/{plan_id}/approve", response_model=PlanOut)
    async def approve(plan_id: str, body: ApproveIn) -> dict:
        p = plan_or_404(plan_id)
        try:
            await orch.approve(plan_id, body.operator)
        except ApprovalError as e:
            raise HTTPException(409, str(e))
        return orch.plan_view(p)

    @app.post("/fleet/plans/{plan_id}/reject", response_model=PlanOut)
    async def reject(plan_id: str, body: ApproveIn) -> dict:
        p = plan_or_404(plan_id)
        try:
            orch.reject(plan_id, body.operator)
        except ApprovalError as e:
            raise HTTPException(409, str(e))
        return orch.plan_view(p)

    @app.post("/fleet/plans/{plan_id}/answer", response_model=Ok)
    async def answer(plan_id: str, body: AnswerIn) -> Ok:
        plan_or_404(plan_id)
        await orch.answer(plan_id, body.text)
        return Ok()

    @app.post("/fleet/stop", response_model=StopOut)
    async def stop() -> dict:
        results = await orch.stop_all()
        return {"results": results, "warnings": [r.warning for r in results if r.warning]}

    @app.post("/fleet/locks/{resource}/release", response_model=ReleaseOut)
    async def release(resource: str) -> dict:
        gid = orch.release_lock(resource)
        if gid is None:
            raise HTTPException(404, f"no lock held on {resource}")
        return {"resource": resource, "goal_id": gid}

    @app.websocket("/ws/fleet")
    async def ws_fleet(ws: WebSocket) -> None:
        """Read-only stream of plan/goal/robot/stop events. Anything the client sends is ignored."""
        await ws.accept()
        hub = orch.sink
        q = hub.subscribe()
        recv = asyncio.ensure_future(ws.receive())
        try:
            await ws.send_json({"event": "hello", "robots": orch.robots_view()})
            while True:
                get = asyncio.ensure_future(q.get())
                done, _ = await asyncio.wait({get, recv}, return_when=asyncio.FIRST_COMPLETED)
                if get in done:
                    await ws.send_json(get.result())
                else:
                    get.cancel()
                if recv in done:
                    msg = recv.result()
                    if msg.get("type") == "websocket.disconnect":
                        break
                    recv = asyncio.ensure_future(ws.receive())
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            recv.cancel()
            hub.unsubscribe(q)

    return app
