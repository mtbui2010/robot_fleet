"""The measured history of finished goals: per (robot, goal kind) the last outcomes, for estimates and robot health.

What: `History` keeps the last records per (robot, kind) in memory and, when a path is given, in a JSON file
      (`source: measured by robot_fleet`; atomic write, loaded at start; a corrupt file is moved aside with a warning).
      Pure queries over a record list: `median_duration` (successes only) and `recent_failures`.
Why: the manager may choose a robot by measured speed and avoid one that keeps failing a kind of goal. Numbers come
     ONLY from these measured outcomes; with no record, no estimate exists and the old rule applies.
How to switch off: nothing reads it unless policy.assign=earliest_finish or policy.avoid_failing is true; it is still written
     when policy.history_path is set (leave it unset for memory only).
"""

from __future__ import annotations

import json
import logging
import statistics
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, Optional

from .atomic import write_text_atomic

log = logging.getLogger(__name__)
SOURCE = "measured by robot_fleet"
KEEP_MIN = 20                      # records kept per (robot, kind) at least; more when the window asks for more
LOST = "lost"                      # manager-side liveness code: not a failure of the robot's skill


@dataclass(frozen=True)
class Record:
    robot: str
    kind: str                      # the goal type
    status: str                    # success | failed | aborted
    duration_s: float
    started: bool
    code: Optional[str]
    epoch: float                   # wall time the manager saw the end (passed in; this module has no clock)


def _record(x: dict) -> Record:
    """A Record from a file entry; a wrong shape or type raises (the whole file is then set aside)."""
    return Record(robot=str(x["robot"]), kind=str(x["kind"]), status=str(x["status"]), duration_s=float(x["duration_s"]),
                  started=bool(x["started"]), code=None if x["code"] is None else str(x["code"]), epoch=float(x["epoch"]))


def counted(r: Record) -> bool:
    """Does this outcome count for health: the robot started and either succeeded or failed (a refusal, a stop, a lost robot do not)."""
    return r.started and (r.status == "success" or (r.status == "failed" and r.code != LOST))


def median_duration(records: Iterable[Record], n: int) -> Optional[float]:
    """The median of the last `n` successful durations (None when there is no success: no estimate)."""
    ok = [r.duration_s for r in records if r.started and r.status == "success"]
    return statistics.median(ok[-n:]) if ok and n > 0 else None


def recent_failures(records: Iterable[Record], k: int) -> bool:
    """True when the last `k` counted outcomes exist and all failed (fewer than k: neutral, False; a later success clears it)."""
    last = [r.status == "failed" for r in records if counted(r)][-k:]
    return k > 0 and len(last) == k and all(last)


def trailing_failures(records: Iterable[Record]) -> int:
    """How many counted outcomes at the end failed in a row (for the dashboard)."""
    n = 0
    for r in reversed([r for r in records if counted(r)]):
        if r.status != "failed":
            break
        n += 1
    return n


class History:
    def __init__(self, path: Optional[str] = None, keep: int = KEEP_MIN) -> None:
        self.path = Path(path) if path else None
        self.keep = max(keep, 1)
        self._by: dict[tuple[str, str], deque] = {}
        self.warnings: list[str] = []
        if self.path:
            self.load()

    # -- store -------------------------------------------------------------
    def add(self, rec: Record) -> None:
        self._by.setdefault((rec.robot, rec.kind), deque(maxlen=self.keep)).append(rec)
        self.save()

    def records(self, robot: Optional[str] = None, kind: Optional[str] = None) -> list[Record]:
        """The kept records (oldest first inside a key), filtered by robot and/or kind."""
        return [r for (rb, kd), dq in sorted(self._by.items()) if robot in (None, rb) and kind in (None, kd) for r in dq]

    def keys(self) -> list[tuple[str, str]]:
        return sorted(self._by)

    # -- queries (pure over the kept records) ------------------------------
    def median_duration(self, robot: str, kind: str, n: int) -> Optional[float]:
        return median_duration(self._by.get((robot, kind), ()), n)

    def recent_failures(self, robot: str, kind: str, k: int) -> bool:
        return recent_failures(self._by.get((robot, kind), ()), k)

    def estimates(self, n: int) -> dict[tuple[str, str], float]:
        out = {key: median_duration(dq, n) for key, dq in self._by.items()}
        return {key: v for key, v in out.items() if v is not None}

    def failing(self, k: int) -> frozenset[tuple[str, str]]:
        return frozenset(key for key, dq in self._by.items() if recent_failures(dq, k))

    def health(self, robot: str, kind: str, k: int) -> dict:
        """{state: neutral | ok | failing, failed_in_row, counted} for the dashboard."""
        recs = list(self._by.get((robot, kind), ()))
        n = sum(1 for r in recs if counted(r))
        state = "failing" if recent_failures(recs, k) else ("neutral" if n < k else "ok")
        return {"state": state, "failed_in_row": trailing_failures(recs), "counted": n}

    # -- file --------------------------------------------------------------
    def to_json(self) -> dict:
        return {"source": SOURCE, "records": [asdict(r) for r in self.records()]}

    def save(self) -> None:
        if self.path is None:
            return
        try:
            write_text_atomic(self.path, json.dumps(self.to_json(), indent=1))
        except OSError as e:
            self._warn(f"history not written to {self.path}: {e}")

    def load(self) -> None:
        if self.path is None or not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            recs = [_record(x) for x in raw["records"]]
        except (OSError, ValueError, TypeError, KeyError) as e:
            self._set_aside(e)
            return
        for r in recs:
            self._by.setdefault((r.robot, r.kind), deque(maxlen=self.keep)).append(r)

    def _set_aside(self, err: Exception) -> None:
        bad = self.path.with_name(self.path.name + ".corrupt")
        try:
            self.path.replace(bad)
            where = f"moved to {bad}"
        except OSError:
            where = "left in place"
        self._warn(f"history file {self.path} ignored ({type(err).__name__}: {err}); {where}")

    def _warn(self, text: str) -> None:
        self.warnings.append(text)
        log.warning(text)
