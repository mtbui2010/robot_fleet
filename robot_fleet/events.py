"""In-memory event hub (a `ports.Sink`): a list for tests, one asyncio queue per WebSocket subscriber."""

from __future__ import annotations

import asyncio
from typing import Any


class EventHub:
    """Collects every published event; subscribers get a copy on their own queue. Call from the event loop."""

    def __init__(self, maxsize: int = 1000, keep: int = 5000) -> None:
        self.events: list[dict[str, Any]] = []
        self._queues: set[asyncio.Queue] = set()
        self._maxsize = maxsize
        self._keep = keep

    def publish(self, event: dict[str, Any]) -> None:
        self.events.append(event)
        if len(self.events) > self._keep:
            del self.events[: len(self.events) - self._keep]
        for q in list(self._queues):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:   # a slow reader loses events rather than blocking the manager
                pass

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(self._maxsize)
        self._queues.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._queues.discard(q)

    def of(self, kind: str) -> list[dict[str, Any]]:
        """Events of one kind (tests)."""
        return [e for e in self.events if e.get("event") == kind]
