"""Core data models of the fleet manager (docs/SPEC.md section 3). Plain data: no IO, no clock."""

from __future__ import annotations

from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


class GoalState(str, Enum):
    PENDING = "pending"          # waiting for the goals it comes after
    READY = "ready"              # all predecessors done, not yet given to a robot
    RELEASED = "released"        # given to a robot; the robot has not started it (it may refuse: busy)
    RUNNING = "running"          # the robot started it: NEVER reassigned from here on
    DONE = "done"
    FAILED = "failed"
    CANCELED = "canceled"        # a predecessor failed, or stop-all


class PlanState(str, Enum):
    UNDERSTANDING = "understanding"
    AWAITING_APPROVAL = "awaiting_approval"
    RUNNING = "running"
    DONE = "done"                # every goal done
    FAILED = "failed"            # at least one goal failed or canceled, none running
    STOPPED = "stopped"          # stop-all
    REFUSED = "refused"          # understanding failed or no feasible robot


class Goal(BaseModel):
    """A robot_agent typed goal: {type, object, from, to, ...}. Extra keys are kept (the robot reads them)."""

    model_config = {"extra": "allow", "populate_by_name": True}

    type: str
    object: str = ""
    from_: str = Field("", alias="from")
    to: str = ""

    def as_dict(self) -> dict[str, Any]:
        d = self.model_dump(by_alias=True)
        return {k: v for k, v in d.items() if v not in (None,)}


class Outcome(BaseModel):
    """How a goal ended on a robot."""

    started: bool = True                 # False: the robot refused (busy) before starting: the goal may be given to another robot
    status: str = "failed"               # success | failed | aborted
    code: Optional[str] = None           # a robot_agent FailureCode value, or "lost" (manager-side), "refused"
    msg: str = ""
    run_id: str = ""
    duration_s: float = 0.0              # measured by the manager's caller, not by this class
    holding: Optional[str] = None        # what the robot's last event world says it still holds ("" / None: nothing, or unknown)
    moved: bool = False                  # a step_start was seen for this goal (False: the robot only planned)


class Choice(BaseModel):
    """Why the scheduler gave a goal to this robot (docs/SPEC.md section 4, assignment)."""

    mode: str = "first_idle"             # first_idle | earliest_finish | within_margin | waited_out
    why: str = "first idle"
    est_s: Optional[float] = None        # earliest_finish: the chosen robot's estimated seconds to finish the goal from now
    other_s: Optional[float] = None      # the best other robot's estimate, for the comparison
    avoided: list[str] = Field(default_factory=list)   # robots left out because their last outcomes of this kind all failed
    last_resort: bool = False            # the chosen robot is a failing one: no healthier feasible robot was free


class GoalNode(BaseModel):
    goal_id: str
    goal: Goal
    after: list[str] = Field(default_factory=list)
    robot: Optional[str] = None
    state: GoalState = GoalState.PENDING
    attempt: int = 0
    outcome: Optional[Outcome] = None
    footprint_places: list[str] = Field(default_factory=list)   # logical place names, filled by the graph step
    choice: Optional[Choice] = None                              # why the robot was chosen (set at release)
    waiting_since: Optional[float] = None                        # earliest_finish: the clock when the goal first waited for a better robot


class Plan(BaseModel):
    plan_id: str
    text: str
    lang: str = "en"
    state: PlanState = PlanState.UNDERSTANDING
    nodes: dict[str, GoalNode] = Field(default_factory=dict)
    order: list[str] = Field(default_factory=list)               # goal ids in the order of the understood list
    questions: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    approved_by: Optional[str] = None


class Release(BaseModel):
    """One decision of the scheduler: give this goal to this robot (the caller acquires locks first)."""

    plan_id: str
    goal_id: str
    robot: str
    attempt: int
    warning: str = ""                    # set when the only free robot still holds an object, or failed its last goals of this kind
    why: str = ""                        # the reason of the choice ("first idle", "earliest finish 62 s vs 95 s", ...)
    choice: Choice = Field(default_factory=Choice)


class RobotInfo(BaseModel):
    """What the manager knows about a robot (from its manifest endpoint)."""

    id: str
    version: str = ""
    plan_actions: list[str] = Field(default_factory=list)
    places: list[str] = Field(default_factory=list)              # the robot's own ENV keys
    site: str = ""
    real: bool = True
    goal_kinds: dict[str, Any] = Field(default_factory=dict)     # kind -> {feasible, needs, slots, footprint?} as the robot reports it ({}: it reports none)
    question_kinds: list[str] = Field(default_factory=list)      # the kinds the robot's questions carry ([]: it reports none)


class CancelResult(BaseModel):
    robot: str
    ok: bool
    cancelled: list[str] = Field(default_factory=list)
    errors: dict[str, str] = Field(default_factory=dict)
    warning: str = ""                    # set when ok is False, or nothing was cancelled while a goal was running there
