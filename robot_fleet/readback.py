"""Plan steps for the read-back: which goals run at the same time on which robots. Pure: no IO, no clock.

What: turn a plan's goals (with their `after` lists) and each goal's feasible robots into ordered waves; goals of
      one wave run in parallel on DIFFERENT robots.
Why: the plan view's robot per goal is only the first feasible robot, so reading it out would say "all on robot a".
     This is an ESTIMATE that mirrors the scheduler's rule (least loaded robot, a goal on an object of an earlier
     goal stays on that robot); the scheduler decides at run time and a started goal is never reassigned.
How to switch off: it has no switch; the read-back is only spoken (see voice.py, policy.fleet_voice).
"""

from __future__ import annotations

from collections import Counter
from typing import Optional

Wave = list[tuple[str, Optional[str]]]          # [(goal_id, robot or None)]


def _depth(goals: list[dict]) -> dict[str, int]:
    depth: dict[str, int] = {}
    for g in goals:
        depth[g["goal_id"]] = 1 + max((depth.get(a, 0) for a in g.get("after") or []), default=0)
    return depth


def _sticky(g: dict, by_id: dict[str, dict], robot_of: dict[str, Optional[str]]) -> Optional[str]:
    obj = (g.get("goal") or {}).get("object")
    for a in g.get("after") or []:
        if obj and (by_id.get(a, {}).get("goal") or {}).get("object") == obj and robot_of.get(a):
            return robot_of[a]
    return None


def waves(goals: list[dict], cands: dict[str, list[str]]) -> list[Wave]:
    """Ordered waves. goals: [{goal_id, goal: {object?...}, after: [ids]}] in plan order; cands: goal_id -> feasible robots."""
    by_id = {g["goal_id"]: g for g in goals}
    depth, load = _depth(goals), Counter()
    robot_of: dict[str, Optional[str]] = {}
    out: list[Wave] = []
    for d in sorted(set(depth.values())):
        pending = [g for g in goals if depth[g["goal_id"]] == d]
        while pending:
            used: set[str] = set()
            wave: Wave = []
            rest: list[dict] = []
            for g in pending:
                gid, options = g["goal_id"], list(cands.get(g["goal_id"]) or [])
                stick = _sticky(g, by_id, robot_of)
                if stick in options:
                    options = [stick]
                free = [r for r in options if r not in used]
                if options and not free:
                    rest.append(g)                      # every robot it could use is taken in this wave: the next wave
                    continue
                rid = min(free, key=lambda r: (load[r], r)) if free else None
                if rid:
                    used.add(rid)
                    load[rid] += 1
                robot_of[gid] = rid
                wave.append((gid, rid))
            out.append(wave)
            pending = rest
    return out
