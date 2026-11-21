"""What the manager remembers from one goal's run events: what the robot still holds, and whether it moved.

What: `WorldNote.feed(event)` keeps the last `world.holding` and whether a `step_start` was seen; the pure helpers turn
      that into Outcome fields, the per-robot `holding` memory and the "still planning" test of a stop.
Why: a failed goal can leave a robot holding an object (the scheduler then prefers another robot), and a stop that
     arrives while a robot is still planning cancels nothing and must be said plainly, not as a failed cancel.
How to switch off: nothing to switch; it only reads events. A robot whose events carry no `world` is never marked as
     holding and the memory of what it holds is left as it was.
"""

from __future__ import annotations

from typing import Optional

from .models import CancelResult, Outcome

STOPPED_CODE = "stopped"


class WorldNote:
    def __init__(self) -> None:
        self.holding: Optional[str] = None
        self.seen_world = False              # some event carried world.holding: only then is `holding` known
        self.moved = False                   # a step_start was seen: the robot began to act (before it, it only planned)

    def feed(self, ev: dict) -> None:
        if ev.get("event") == "step_start":
            self.moved = True
        world = ev.get("world")
        if isinstance(world, dict) and "holding" in world:
            self.seen_world = True
            self.holding = str(world["holding"]) if world["holding"] else None

    def stamp(self, outcome: Outcome) -> Outcome:
        outcome.moved = self.moved
        outcome.holding = self.holding if self.seen_world else None
        return outcome


def remember_holding(held: dict[str, str], robot: str, note: WorldNote) -> None:
    """The robot's last world says what it holds: set it, or clear it (an empty hand). No world seen: unchanged."""
    if not note.seen_world:
        return
    if note.holding:
        held[robot] = note.holding
    else:
        held.pop(robot, None)


def stopped_outcome(note: WorldNote) -> Outcome:
    """The outcome of a RUNNING goal that the operator's stop ended before the robot said `done`."""
    return note.stamp(Outcome(status="aborted", code=STOPPED_CODE, msg="stopped by the operator"))


def ended_by_stop(outcome: Outcome) -> bool:
    """A goal that failed while a stop was going on ended because of the stop (a lost robot is a real failure)."""
    return outcome.started and outcome.status != "success" and outcome.code != "lost"


def planning_robots(active: dict[str, tuple[str, str]], notes: dict[tuple[str, str], WorldNote],
                    running: set[tuple[str, str]]) -> set[str]:
    """Robots whose goal is RUNNING (key in `running`) but made no step yet: still planning."""
    return {r for r, key in active.items() if key in running and key in notes and not notes[key].moved}


def still_planning(res: CancelResult, planning: set[str]) -> bool:
    """A good cancel that cancelled nothing on a robot that was only planning is expected, not a warning."""
    return res.robot in planning and res.ok and not res.cancelled
