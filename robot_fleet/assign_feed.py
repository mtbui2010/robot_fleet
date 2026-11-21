"""The orchestrator's side of measured assignment: feeds the history, builds the scheduler's `Facts`, shows estimates.

What: `AssignFeed` records every finished goal (robot, kind, status, duration, started, code, wall epoch) in a `History`,
      remembers when each robot's goal started, and builds `assign.Facts` for the pure scheduler.
Why: the scheduler has no clock and no IO; this is the one place that reads the clock and the history file.
How to switch off: policy.assign=first_idle and policy.avoid_failing=false (the defaults) make `facts()` return None, so the
     scheduler uses the old rule; leave policy.history_path unset to keep the history in memory only.
"""

from __future__ import annotations

import time
from typing import Callable, Optional

from .assign import Facts
from .history import History, Record


class AssignFeed:
    def __init__(self, cfg, wall: Callable[[], float] = time.time) -> None:
        self.cfg = cfg
        self.wall = wall
        pol = cfg.policy
        self.history = History(getattr(pol, "history_path", None), max(20, pol.est_window, pol.health_k))
        self._since: dict[str, float] = {}               # robot -> clock when its running goal started

    def started(self, robot: str, now: float) -> None:
        self._since[robot] = now

    def forget(self, robot: str) -> None:
        self._since.pop(robot, None)

    def finished(self, robot: str, kind: str, outcome) -> None:
        """Record a finished goal (not one that a user stop ended: the caller does not report those)."""
        self._since.pop(robot, None)
        self.history.add(Record(robot=robot, kind=kind, status=outcome.status, duration_s=float(outcome.duration_s),
                                started=bool(outcome.started), code=outcome.code, epoch=self.wall()))

    def facts(self, now: float, running: dict[str, str]) -> Optional[Facts]:
        """running: robot -> goal kind of its running goal. None unless the policy uses measured numbers."""
        pol = self.cfg.policy
        if pol.assign != "earliest_finish" and not pol.avoid_failing:
            return None
        run = {r: (kind, self._since[r]) for r, kind in running.items() if r in self._since}
        failing = self.history.failing(pol.health_k) if pol.avoid_failing else frozenset()
        return Facts(now=now, est=self.history.estimates(pol.est_window), failing=failing, running=run)

    def robot_view(self, robot: str) -> dict:
        """est_s and health per goal kind for GET /fleet/robots (shown whatever the policy, so the operator can see the numbers)."""
        pol = self.cfg.policy
        kinds = sorted(k for r, k in self.history.keys() if r == robot)
        est = {k: v for k in kinds if (v := self.history.median_duration(robot, k, pol.est_window)) is not None}
        return {"est_s": est, "health": {k: self.history.health(robot, k, pol.health_k) for k in kinds}}

    def view(self) -> dict:
        """GET /fleet/history: the kept records and any warning from loading the file."""
        return {**self.history.to_json(), "warnings": list(self.history.warnings), "persisted": self.history.path is not None}
