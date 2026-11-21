"""Scheduler: a state machine over a Plan (docs/SPEC.md section 4). Pure: no IO, no clock."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from .assign import Facts, Pick, choose, rules_of
from .locks import LockTable
from .models import Goal, GoalState, Outcome, Plan, PlanState, Release, RobotInfo

if TYPE_CHECKING:
    from .config import FleetConfig

# goal kind -> list of alternatives; each alternative is the set of plan actions all required.
_NEEDS: dict[str, list[set[str]]] = {
    "on": [{"Pick", "Place"}],
    "in": [{"Pick", "PutIn"}, {"Pick", "Place"}],
    "open": [{"Open"}],
    "close": [{"Close"}],
    "go": [{"MoveTo"}],
    "say": [{"Say"}],
}
_TERMINAL = (GoalState.DONE, GoalState.FAILED, GoalState.CANCELED)
_ASSIGNED = (GoalState.RELEASED, GoalState.RUNNING, GoalState.DONE, GoalState.FAILED)


def _holding_warning(goal_id: str, robot: str, held: dict[str, str]) -> str:
    """The text of a release that had to go to a robot that still holds something ('' when it holds nothing)."""
    if robot not in held:
        return ""
    return f"{goal_id}: robot {robot} still holds {held[robot]} from an earlier goal and no other feasible robot was free"


class Scheduler:
    def __init__(self, cfg: "FleetConfig") -> None:
        self.cfg = cfg

    # -- feasibility -------------------------------------------------------
    def feasible_robots(self, goal: Goal, robots: dict[str, RobotInfo]) -> list[str]:
        alts = _NEEDS.get(goal.type)
        if alts is None:
            return []                                   # unknown kind: infeasible
        from .graph import footprint
        places = footprint(goal, self.cfg).places
        out = []
        for rid in sorted(robots):
            have = set(robots[rid].plan_actions)
            if not any(alt <= have for alt in alts):
                continue
            if any(self.cfg.robot_key(p, rid) is None for p in places):
                continue
            out.append(rid)
        return out

    # -- transitions -------------------------------------------------------
    def refresh(self, plan: Plan) -> None:
        for node in plan.nodes.values():
            if node.state == GoalState.PENDING and all(
                    plan.nodes[a].state == GoalState.DONE for a in node.after):
                node.state = GoalState.READY

    def _count(self, plan: Plan, rid: str) -> int:
        return sum(1 for n in plan.nodes.values() if n.robot == rid and n.state in _ASSIGNED)

    def next_releases(self, plan: Plan, robots: dict[str, RobotInfo], idle: set[str], locks: LockTable,
                      holding: "dict[str, str] | None" = None, facts: "Facts | None" = None) -> list[Release]:
        """holding: robot -> the object it still holds after an earlier goal; such a robot is chosen last (None: nobody holds).
        facts: measured estimates, failing (robot, kind) pairs and running goals at `facts.now` (assign.py); None: the first-idle rule."""
        if plan.state in (PlanState.STOPPED, PlanState.REFUSED, PlanState.UNDERSTANDING):
            return []
        self.refresh(plan)
        free = set(idle) & set(robots)
        held = holding or {}
        exclusive = set(self.cfg.exclusive)
        out: list[Release] = []
        for gid in plan.order:
            node = plan.nodes[gid]
            if node.state != GoalState.READY or not free:
                continue
            pick = self._pick(plan, node, robots, free, held, facts)
            if pick is None:
                continue
            if pick.robot is None:                              # waits for a better, busy robot (earliest_finish)
                node.waiting_since = facts.now if node.waiting_since is None else node.waiting_since
                facts = replace(facts, queued={**facts.queued, pick.wait_for: facts.queue_of(pick.wait_for) + pick.wait_s})
                continue                                        # the next goal sees that robot busier by this goal's time
            need = [p for p in node.footprint_places if p in exclusive]
            if not locks.try_acquire(gid, need):
                continue
            rid = pick.robot
            node.state = GoalState.RELEASED
            node.robot, node.choice, node.waiting_since = rid, pick.choice, None
            node.attempt += 1
            free.discard(rid)
            if facts is not None:
                facts = replace(facts, running={**facts.running, rid: (node.goal.type, facts.now)})
            out.append(Release(plan_id=plan.plan_id, goal_id=gid, robot=rid, attempt=node.attempt, why=pick.choice.why,
                               choice=pick.choice, warning=self._warning(gid, rid, node.goal.type, held, pick.choice)))
        return out

    def _pick(self, plan: Plan, node, robots, free: set, held: dict, facts: "Facts | None") -> "Pick | None":
        """The robot for a READY goal, or a Pick that waits; None when no feasible free robot (a sticky goal waits for its robot)."""
        feas = self.feasible_robots(node.goal, robots)
        stick = self._sticky_robot(plan, node)
        if stick is not None:
            feas = [r for r in feas if r == stick]              # the robot that holds the object's state, or wait for it
        cands = [r for r in feas if r in free]
        if not cands:
            return None
        running = facts.running if facts is not None else {}
        busy = [r for r in feas if r not in free and r in running]
        pol = self.cfg.policy
        return choose(node.goal.type, cands, busy, held, lambda r: self._count(plan, r), rules_of(pol), facts,
                      node.waiting_since, getattr(pol, "health_k", 2))

    def _warning(self, gid: str, rid: str, kind: str, held: dict, choice) -> str:
        text = _holding_warning(gid, rid, held)
        if choice.last_resort:
            k = getattr(self.cfg.policy, "health_k", 2)
            text = (text + " " if text else "") + f"{gid}: robot {rid} failed its last {k} {kind} goals and no other feasible robot was free"
        return text

    def _sticky_robot(self, plan: Plan, node) -> "str | None":
        """The robot of a predecessor that shares an object with `node` (policy sticky_chains), else None."""
        if not getattr(self.cfg.policy, "sticky_chains", False):
            return None
        from .graph import footprint
        mine = footprint(node.goal, self.cfg).objects
        for a in node.after:
            pa = plan.nodes[a]
            if pa.robot and mine & footprint(pa.goal, self.cfg).objects:
                return pa.robot
        return None

    def mark_started(self, plan: Plan, goal_id: str) -> None:
        node = plan.nodes[goal_id]
        if node.state == GoalState.RELEASED:
            node.state = GoalState.RUNNING

    def _cancel_dependents(self, plan: Plan, goal_id: str) -> list[str]:
        dead = {goal_id}
        changed = True
        while changed:
            changed = False
            for gid in plan.order:
                n = plan.nodes[gid]
                if gid not in dead and any(a in dead for a in n.after):
                    dead.add(gid)
                    changed = True
        dead.discard(goal_id)
        return [g for g in plan.order if g in dead and plan.nodes[g].state in (GoalState.PENDING, GoalState.READY)]

    def on_outcome(self, plan: Plan, goal_id: str, outcome: Outcome, locks: LockTable) -> list[str]:
        node = plan.nodes[goal_id]
        if node.state in _TERMINAL:
            return []
        locks.release(goal_id)
        node.outcome = outcome
        canceled: list[str] = []
        if not outcome.started:
            node.state = GoalState.READY
            node.robot = None
        elif outcome.status == "success":
            node.state = GoalState.DONE
        else:
            node.state = GoalState.FAILED
            victims = self._cancel_dependents(plan, goal_id)
            if self.cfg.policy.on_fail == "stop_all":
                victims = [g for g in plan.order if plan.nodes[g].state in (GoalState.PENDING, GoalState.READY)]
            for g in victims:
                plan.nodes[g].state = GoalState.CANCELED
                canceled.append(g)
        self.refresh(plan)
        plan.state = self.plan_state(plan)
        return canceled

    def stop_all(self, plan: Plan, locks: LockTable) -> list[str]:
        out = []
        for gid in plan.order:
            n = plan.nodes[gid]
            if n.state not in _TERMINAL:
                n.state = GoalState.CANCELED
                out.append(gid)
            locks.release(gid)
        plan.state = PlanState.STOPPED
        return out

    def plan_state(self, plan: Plan) -> PlanState:
        if plan.state in (PlanState.STOPPED, PlanState.REFUSED, PlanState.UNDERSTANDING):
            return plan.state
        states = [n.state for n in plan.nodes.values()]
        if any(s not in _TERMINAL for s in states):
            started = any(s in (GoalState.RELEASED, GoalState.RUNNING) or s in _TERMINAL for s in states)
            if plan.state == PlanState.AWAITING_APPROVAL and not started:
                return PlanState.AWAITING_APPROVAL
            return PlanState.RUNNING
        if all(s == GoalState.DONE for s in states):
            return PlanState.DONE
        return PlanState.FAILED
