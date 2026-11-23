"""Goal footprints and the dependency graph (docs/SPEC.md section 4). Pure: no IO, no clock."""

from __future__ import annotations

import re
from fnmatch import fnmatchcase
from dataclasses import dataclass
from typing import TYPE_CHECKING

from . import kinds as _kinds
from .models import Goal, GoalNode, GoalState, Plan, PlanState

if TYPE_CHECKING:  # the config module is written by another stream; only its attribute names are used
    from .config import FleetConfig


class GraphError(Exception):
    """The goal list cannot be ordered (a cycle among the dependencies)."""


@dataclass(frozen=True)
class Footprint:
    objects: frozenset[str]
    places: frozenset[str]          # LOGICAL place names


def _per_robot(name: str, cfg: "FleetConfig") -> bool:
    """True when `name` matches an entry of cfg.per_robot_objects (case-insensitive; an entry may use fnmatch wildcards: `*pex*`)."""
    low = name.casefold()
    return any(fnmatchcase(low, str(p).casefold()) for p in getattr(cfg, "per_robot_objects", ()))


def footprint(goal: Goal, cfg: "FleetConfig", kinds: "dict | None" = None) -> Footprint:
    """Logical resources used by a goal. A place not in cfg.places is robot-private and conflicts with nothing.
    Which goal slots are objects and which are places comes from `kinds` (the fleet-wide footprints the robots report,
    kinds.fleet_kinds), else from compat/needs_v1.json: the old rule (object; from, to; and for open / close the object too)."""
    spec = _kinds.spec_for(goal.type, kinds)
    objects = frozenset(o for o in _kinds.keys(goal, spec["objects"]) if not _per_robot(o, cfg))
    places: set[str] = set()
    for key in _kinds.keys(goal, spec["places"]):
        for robot in cfg.robots:
            logical = cfg.logical_of(robot.id, key)
            if logical:
                places.add(logical)
    return Footprint(objects=objects, places=frozenset(places))


def _hints_from_text(text: str, goals: list[Goal], cfg: "FleetConfig") -> list[tuple[int, int]]:
    """Consecutive-order hints, only when the request text contains one of cfg.policy.order_words."""
    low = text.casefold()
    for word in cfg.policy.order_words:
        w = word.casefold().strip()
        if w and re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", low):
            return [(i, i + 1) for i in range(len(goals) - 1)]
    return []


def _build(goals: list[Goal], cfg: "FleetConfig", hints: list[tuple[int, int]], kinds: "dict | None" = None) -> tuple[list[str], dict[str, set[str]], list[Footprint]]:
    ids = [f"g{i + 1}" for i in range(len(goals))]
    fps = [footprint(g, cfg, kinds) for g in goals]
    after: dict[str, set[str]] = {gid: set() for gid in ids}
    for j in range(len(goals)):
        for i in range(j):
            if (fps[i].objects & fps[j].objects) or (fps[i].places & fps[j].places):
                after[ids[j]].add(ids[i])
    n = len(goals)
    for i, j in hints:
        if i == j or not (0 <= i < n and 0 <= j < n):
            raise GraphError(f"order hint {(i, j)} is not valid for {n} goals")
        after[ids[j]].add(ids[i])
    # cycle check (Kahn)
    left = {k: set(v) for k, v in after.items()}
    done: set[str] = set()
    while True:
        free = [k for k, v in left.items() if k not in done and not (v - done)]
        if not free:
            break
        done.update(free)
    if len(done) != n:
        raise GraphError("cycle among goals: " + ", ".join(sorted(set(ids) - done)))
    return ids, after, fps


def build_graph(goals: list[Goal], cfg: "FleetConfig", order_hints: list[tuple[int, int]] | None = None,
                kinds: "dict | None" = None) -> dict[str, set[str]]:
    """goal_id -> set of goal ids it comes after."""
    return _build(goals, cfg, list(order_hints or []), kinds)[1]


def build_plan(plan_id: str, text: str, goals: list[Goal], cfg: "FleetConfig",
               order_hints: list[tuple[int, int]] | None = None, lang: str = "en", kinds: "dict | None" = None) -> Plan:
    """Plan with nodes g1..gN. order_hints None: derived from the goal list order only if the text has an order word.
    kinds: the fleet-wide footprints the robots report (kinds.fleet_kinds); None: the old rule for every kind."""
    hints = _hints_from_text(text, goals, cfg) if order_hints is None else list(order_hints)
    ids, after, fps = _build(goals, cfg, hints, kinds)
    nodes: dict[str, GoalNode] = {}
    for gid, goal, fp in zip(ids, goals, fps):
        deps = sorted(after[gid], key=lambda s: int(s[1:]))
        nodes[gid] = GoalNode(goal_id=gid, goal=goal, after=deps,
                              state=GoalState.PENDING if deps else GoalState.READY,
                              footprint_places=sorted(fp.places))
    return Plan(plan_id=plan_id, text=text, lang=lang, state=PlanState.AWAITING_APPROVAL, nodes=nodes, order=list(ids))
