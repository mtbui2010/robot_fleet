"""FakeSpoke: a scripted robot for tests. Never opens a socket (docs/SPEC.md section 5)."""

from __future__ import annotations

import asyncio
from typing import Any, AsyncIterator, Optional

from .models import CancelResult, Goal, Outcome, RobotInfo


class FakeSpoke:
    def __init__(self, robot_id: str, *, plan_actions=("MoveTo", "Find", "Pick", "Place", "PutIn", "Open", "Close"),
                 places=(), outcomes: Optional[dict[str, Outcome]] = None, latency: float = 0.0,
                 understand_goals: Optional[list[dict]] = None, busy: bool = False, hang: bool = False,
                 real: bool = False):
        self.robot_id = robot_id
        self.plan_actions = list(plan_actions)
        self.places = list(places)
        self.outcomes = dict(outcomes or {})        # by goal_id; a goal without an entry succeeds
        self.latency = latency
        self.understand_goals = list(understand_goals or [])
        self.busy = busy
        self.hang = hang
        self.real = real
        self.reachable = True                        # set False to simulate a lost robot
        self.calls: list[tuple] = []
        self.active: Optional[str] = None            # goal_id being run

    def _check_reachable(self) -> None:
        if not self.reachable:
            raise ConnectionError(f"{self.robot_id}: unreachable")

    async def manifest(self) -> RobotInfo:
        self.calls.append(("manifest",))
        self._check_reachable()
        return RobotInfo(id=self.robot_id, version="fake", plan_actions=self.plan_actions,
                         places=self.places, site="fake", real=self.real)

    async def understand(self, text: str, lang: str = "en") -> AsyncIterator[dict[str, Any]]:
        self.calls.append(("understand", text))
        self._check_reachable()
        if self.latency:
            await asyncio.sleep(self.latency)
        yield {"event": "understand", "goals": list(self.understand_goals)}
        yield {"event": "done", "status": "understood"}

    async def run_goal(self, goal: Goal, ref: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
        gid = ref.get("goal_id", "")
        self.calls.append(("run_goal", gid, ref.get("attempt")))
        if not self.reachable or self.busy:
            yield {"event": "refused", "reason": "busy" if self.reachable else "unreachable"}
            return
        self.active = gid
        try:
            yield {"event": "started", "goal_id": gid}
            if self.latency:
                await asyncio.sleep(self.latency)
            if self.hang:
                await asyncio.Event().wait()         # until cancelled by the caller
            out = self.outcomes.get(gid) or Outcome(status="success")
            done: dict[str, Any] = {"event": "done", "status": out.status}
            if out.code:
                done["code"] = out.code
            if out.msg:
                done["msg"] = out.msg
            yield done
        finally:
            self.active = None

    async def cancel(self) -> CancelResult:
        self.calls.append(("cancel",))
        if not self.reachable:
            return CancelResult(robot=self.robot_id, ok=False, errors={"cancel": "unreachable"},
                                warning="cancel failed: unreachable")
        cancelled = [self.active] if self.active else []
        return CancelResult(robot=self.robot_id, ok=True, cancelled=cancelled)

    async def status(self) -> dict[str, Any]:
        self.calls.append(("status",))
        return {"reachable": self.reachable, "active_run": self.active}
