"""The interface between the manager and one robot (the spoke) and the event sink (docs/SPEC.md section 5)."""

from __future__ import annotations

from typing import Any, AsyncIterator, Protocol

from .models import CancelResult, Goal, RobotInfo


class Spoke(Protocol):
    """One robot_agent robot, over HTTP and WebSocket. Implemented by `HttpSpoke` and by `FakeSpoke` (tests)."""

    robot_id: str

    async def manifest(self) -> RobotInfo: ...

    async def understand(self, text: str, lang: str = "en") -> AsyncIterator[dict[str, Any]]:
        """Events of an understand-only run (the last has event 'done'; its goals are in the 'understand' event)."""
        ...

    async def run_goal(self, goal: Goal, ref: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
        """Events of one goal run with client_ref ref = {plan_id, goal_id, attempt, hash}; the last is 'done' or 'refused'."""
        ...

    async def cancel(self) -> CancelResult: ...

    async def status(self) -> dict[str, Any]:
        """Liveness: {'reachable': bool, 'active_run': str | None}. Never raises."""
        ...


class Sink(Protocol):
    """Where the orchestrator publishes events (the WebSocket hub, a test list)."""

    def publish(self, event: dict[str, Any]) -> None: ...
