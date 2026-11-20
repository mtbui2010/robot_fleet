"""Lock table for exclusive logical places (docs/SPEC.md section 4). Pure: no clock, nothing is released by time."""

from __future__ import annotations

from typing import Iterable, Optional


class LockTable:
    def __init__(self) -> None:
        self._holder: dict[str, str] = {}

    def try_acquire(self, goal_id: str, resources: Iterable[str]) -> bool:
        """All-or-nothing, in sorted order; a goal may re-acquire what it already holds."""
        wanted = sorted(set(resources))
        for r in wanted:
            h = self._holder.get(r)
            if h is not None and h != goal_id:
                return False
        for r in wanted:
            self._holder[r] = goal_id
        return True

    def release(self, goal_id: str) -> list[str]:
        freed = sorted(r for r, h in self._holder.items() if h == goal_id)
        for r in freed:
            del self._holder[r]
        return freed

    def holder(self, resource: str) -> Optional[str]:
        return self._holder.get(resource)

    def operator_release(self, resource: str) -> Optional[str]:
        return self._holder.pop(resource, None)

    def held_by(self, goal_id: str) -> frozenset[str]:
        return frozenset(r for r, h in self._holder.items() if h == goal_id)
