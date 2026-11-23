"""The fleet orchestrator (docs/SPEC.md section 6): understand, approve, run, liveness, stop-all.

Decides WHO and WHEN with the pure Scheduler/LockTable; each robot decides HOW. A started goal is never reassigned.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
import time
from typing import Any, Optional

from .assign_feed import AssignFeed
from .graph import build_plan
from .models import CancelResult, Goal, GoalState, Outcome, Plan, PlanState, RobotInfo, Release
from .narrator import Narrator
from .ports import Sink
from .talk import is_question
from .worldnote import WorldNote, ended_by_stop, planning_robots, remember_holding, still_planning, stopped_outcome

TERMINAL = {PlanState.DONE, PlanState.FAILED, PlanState.STOPPED, PlanState.REFUSED}
CANCEL_TIMEOUT_S = 5.0
BUSY_COOLDOWN_S = 1.0          # a robot that refused "busy" is not offered a goal again for this long
POLL_S = 0.2                   # the run loop also wakes by itself (an operator lock release, a cooldown end)



def _is_readback(ev: dict) -> bool:
    """The robot's read-back of its goals ("... Is that right?"): robot_agent sends it as a clarify with kind "confirm" and a round of 1 or more
    (phases/agree.py); an older or fake robot sends it with no kind and no round. A clarify with no kind and a round of 1 or more is the robot's own
    understanding check (phases/answer.py) and any other kind (where_source, which_one ...) is a question: those go to the person."""
    kind = ev.get("kind") or ""
    return kind == "confirm" or (kind == "" and not ev.get("round"))

class ApprovalError(Exception):
    """approve() on a plan that is not awaiting approval."""


class _PlanLocks:
    """Goal ids are plan-local (g1, g2...) but the LockTable is shared by all plans: prefix them with the plan id."""

    def __init__(self, locks, plan_id: str) -> None:
        self._l, self._p = locks, plan_id

    def _k(self, goal_id: str) -> str:
        return f"{self._p}:{goal_id}"

    def try_acquire(self, goal_id, resources):
        return self._l.try_acquire(self._k(goal_id), resources)

    def release(self, goal_id):
        return self._l.release(self._k(goal_id))

    def held_by(self, goal_id):
        return self._l.held_by(self._k(goal_id))

    def holder(self, resource):
        return self._l.holder(resource)

    def operator_release(self, resource):
        return self._l.operator_release(resource)


class Orchestrator:
    def __init__(self, cfg, registry, scheduler, locks, sink: Sink, *, clock=time.monotonic) -> None:
        self.cfg = cfg
        self.registry = registry
        self.scheduler = scheduler
        self.locks = locks
        self.sink = sink
        self.clock = clock
        self.plans: dict[str, Plan] = {}
        self.preview: dict[str, dict[str, Optional[str]]] = {}    # plan_id -> goal_id -> robot (understanding-time guess)
        self.answers: dict[str, list[str]] = {}
        self._infos: dict[str, RobotInfo] = {}
        self._rstate: dict[str, str] = {r.id: "idle" for r in cfg.robots}
        self._active: dict[str, tuple[str, str]] = {}              # robot -> (plan_id, goal_id)
        self._last_ok: dict[str, float] = {}
        self._cooldown: dict[str, float] = {}
        self._asking: dict[str, str] = {}                          # plan_id -> robot that asked a question
        self._run_waiting: dict[str, list[str]] = {}               # plan_id -> robots whose question DURING a goal waits for the person (oldest first)
        self._run_qtext: dict[tuple[str, str], str] = {}           # (plan_id, robot) -> text of that unanswered question
        self._goal_tasks: dict[tuple[str, str], asyncio.Task] = {}
        self._holding: dict[str, str] = {}                         # robot -> what its last goal's last world says it still holds
        self._live: dict[tuple[str, str], WorldNote] = {}          # (plan_id, goal_id) -> facts read from the running goal's events
        self._stopping = False                                     # stop_all is waiting for the robots' cancel answers
        self._drivers: dict[str, asyncio.Task] = {}
        self._understand_tasks: dict[str, asyncio.Task] = {}
        self._changed: dict[str, asyncio.Event] = {}
        self._wake = asyncio.Event()
        self._liveness_task: Optional[asyncio.Task] = None
        self._pubstate: dict[str, PlanState] = {}
        self._n = 0
        # plan ids repeat (p1, p2 ...) in every manager process; a robot keeps its ledger of keys, so the key sent to it carries this
        # per-process token (without it a second run with the same ids was answered 'duplicate' or 'conflict' by the robot)
        self._token = secrets.token_hex(3)
        self.narrator = Narrator(cfg, self._voice_plan, self._voice_cands)
        self.assign = AssignFeed(cfg)                              # measured history, estimates, scheduler facts (assign_feed.py)

    # ---------------------------------------------------------------- events
    def _pub(self, event: str, **kw: Any) -> None:
        self.sink.publish({"event": event, **kw})
        try:
            lines = self.narrator.on_event({"event": event, **kw})
        except Exception as e:  # noqa: BLE001 - the voice must never break the manager
            lines = [{"event": "voice_error", "msg": f"{type(e).__name__}: {e}", "on": event}]
        for line in lines:
            self.sink.publish(line)

    def _voice_plan(self, plan_id: str) -> Optional[dict]:
        plan = self.plans.get(plan_id)
        return {**self.plan_view(plan), "lang": plan.lang} if plan else None

    def _voice_cands(self, plan_id: str) -> dict[str, list[str]]:
        plan = self.plans.get(plan_id)
        return {g: self.scheduler.feasible_robots(n.goal, self._infos) for g, n in plan.nodes.items()} if plan else {}

    def _robot_says(self, plan_id: str, robot: str, ev: dict) -> None:
        try:
            lines = self.narrator.robot_line(plan_id, robot, ev)
        except Exception:  # noqa: BLE001 - the voice must never break the manager
            return
        for line in lines:
            self.sink.publish(line)

    def _set_plan_state(self, plan: Plan, state: PlanState) -> None:
        plan.state = state
        if self._pubstate.get(plan.plan_id) != state:      # the scheduler may already have set plan.state itself
            self._pubstate[plan.plan_id] = state
            self._pub("plan_state", plan_id=plan.plan_id, state=state.value)
        self._changed.setdefault(plan.plan_id, asyncio.Event()).set()

    def _goal_event(self, plan: Plan, goal_id: str) -> None:
        n = plan.nodes[goal_id]
        self._pub("goal_state", plan_id=plan.plan_id, goal_id=goal_id, robot=n.robot, state=n.state.value,
                  outcome=n.outcome.model_dump() if n.outcome else None, choice=n.choice.model_dump() if n.choice else None)
        self._changed.setdefault(plan.plan_id, asyncio.Event()).set()

    def _set_robot(self, robot: str, state: str) -> None:
        if self._rstate.get(robot) != state:
            self._rstate[robot] = state
            act = self._active.get(robot)
            self._pub("robot_state", robot=robot, state=state,
                      plan_id=act[0] if act else None, goal_id=act[1] if act else None)

    def _sync_goal_events(self, plan: Plan, before: dict[str, GoalState]) -> None:
        for gid, n in plan.nodes.items():
            if before.get(gid) != n.state:
                self._goal_event(plan, gid)

    # ---------------------------------------------------------------- robots
    async def refresh_robots(self) -> None:
        self._infos = dict(await self.registry.refresh())

    def robots_view(self) -> list[dict]:
        out = []
        for r in self.cfg.robots:
            info = self._infos.get(r.id)
            state = self._rstate.get(r.id, "idle")
            if r.id in self.registry.lost:
                state = "lost"
            act = self._active.get(r.id)
            out.append({
                "id": r.id, "url": r.url, "real": r.real, "state": state,
                "active_goal": f"{act[0]}:{act[1]}" if act else None,
                "holding": self._holding.get(r.id), **self.assign.robot_view(r.id),
                "manifest": ({"version": info.version, "plan_actions": list(info.plan_actions),
                              "places": list(info.places), "site": info.site} if info else None),
            })
        return out

    def robot_blockers(self, robot: str) -> list[str]:
        """Why a robot cannot be removed now: goals RUNNING/RELEASED on it, locks held by goals that were on it."""
        out: list[str] = []
        for pid, plan in self.plans.items():
            pl = _PlanLocks(self.locks, pid)
            for gid, n in plan.nodes.items():
                if n.robot != robot:
                    continue
                if n.state in (GoalState.RELEASED, GoalState.RUNNING):
                    out.append(f"goal {pid}:{gid} is {n.state.value} on it")
                if pl.held_by(gid):
                    out.append(f"goal {pid}:{gid} holds the locks {sorted(pl.held_by(gid))}")
        return out

    async def robots_changed(self, change: str, robot: str) -> None:
        """After the live cfg changed (change: added | edited | deleted): follow it, refresh manifests, tell the clients."""
        self.registry.sync()
        if any(r.id == robot for r in self.cfg.robots):
            self._rstate.setdefault(robot, "idle")
        else:
            for d in (self._rstate, self._infos, self._last_ok, self._cooldown, self._active, self._holding):
                d.pop(robot, None)
            self.assign.forget(robot)
        await self.refresh_robots()
        self._pub("robots_changed", change=change, id=robot, robots=self.robots_view())
        self._wake.set()

    def _idle(self) -> set[str]:
        now = self.clock()
        return {r.id for r in self.cfg.robots
                if self._rstate.get(r.id) == "idle" and r.id not in self._active
                and r.id not in self.registry.lost and r.id in self._infos
                and self._cooldown.get(r.id, 0.0) <= now}

    # ---------------------------------------------------------------- submit / understand
    async def submit(self, text: str, lang: str = "en") -> str:
        self._n += 1
        plan_id = f"p{self._n}"
        plan = Plan(plan_id=plan_id, text=text, lang=lang, state=PlanState.UNDERSTANDING)
        self.plans[plan_id] = plan
        self._changed[plan_id] = asyncio.Event()
        self._pubstate[plan_id] = plan.state
        self._pub("plan_state", plan_id=plan_id, state=plan.state.value)
        self._understand_tasks[plan_id] = asyncio.create_task(self._understand(plan))
        return plan_id

    def _understanders(self) -> list[str]:
        """Robots that may understand a request, best first. Understanding never moves a robot, so when one fails
        (cannot reach its model, connection lost) the next one is tried; a named `understand_with` robot is the only one."""
        want = self.cfg.policy.understand_with
        usable = [r.id for r in self.cfg.robots if r.id in self.registry.spokes and r.id not in self.registry.lost
                  and self._rstate.get(r.id) != "lost"]
        if want != "first_idle":
            return [want] if want in usable else []
        idle = [r for r in usable if self._rstate.get(r) == "idle" and r not in self._active]
        return idle + [r for r in usable if r not in idle]

    def _pick_understander(self) -> Optional[str]:
        ranked = self._understanders()
        return ranked[0] if ranked else None

    def _refuse(self, plan: Plan, why: str) -> None:
        if why not in plan.warnings:
            plan.warnings.append(why)
        self._set_plan_state(plan, PlanState.REFUSED)

    async def _ask_robot(self, plan: Plan, rid: str) -> tuple[Optional[list[dict]], str]:
        """One understanding attempt on robot `rid`: (goals or None, error text)."""
        goals: Optional[list[dict]] = None
        error = ""
        self._asking[plan.plan_id] = rid
        async for ev in self.registry.spokes[rid].understand(plan.text, plan.lang):
            kind = ev.get("event")
            self._robot_says(plan.plan_id, rid, ev)
            if kind == "understand":
                goals = ev.get("goals") or []
            elif kind in ("clarify", "ask", "question") and goals and _is_readback(ev):
                break       # goals in hand: this is the robot's read-back ("Is that right?"), not a question; closing the socket ends its run
                # (a clarify of another kind, e.g. `where_source` "I don't see the mug here. Where is it?", is a real question even after the goals;
                # so is the robot's own understanding check: no kind and a round of 1 or more, "You mentioned the green cup. What should I do there?".
                # Treating it as the read-back closed the socket before the robot could ask where the object is: 2026-11-23, sim run 4)
            elif kind in ("clarify", "ask", "question"):
                q = str(ev.get("question") or ev.get("text") or "")
                plan.questions.append(q)
                self._pub("question", plan_id=plan.plan_id, robot=rid, text=q)
            elif kind == "done":
                if ev.get("status") not in ("understood", "success"):
                    error = error or f"{ev.get('code') or ev.get('status')}: {ev.get('msg', '')}".strip(": ")
                break
            elif kind == "error":
                error = str(ev.get("msg") or ev.get("message") or "error")
        return goals, error

    async def _understand(self, plan: Plan) -> None:
        try:
            await self.refresh_robots()
            ranked = self._understanders()
            if not ranked:
                return self._refuse(plan, "no robot available to understand the request")
            goals: Optional[list[dict]] = None
            error, rid = "", ranked[0]
            for rid in ranked:                       # understanding moves nothing: a failure on one robot may be retried on the next
                goals, error = await self._ask_robot(plan, rid)
                if goals and not error:
                    break
                if rid != ranked[-1]:                # the last robot's failure is the refusal below: said once
                    plan.warnings.append(f"understanding failed on {rid}: {error or 'no goals'}")
            if error:
                return self._refuse(plan, f"understanding failed on {rid}: {error}")
            if not goals:
                return self._refuse(plan, f"{rid} understood no goals in the request")
            plan.warnings = [w for w in plan.warnings if not w.startswith("understanding failed on")] + \
                ([f"understood on {rid} after {ranked.index(rid)} failed attempt(s)"] if ranked.index(rid) else [])
            parsed = [Goal.model_validate(g) for g in goals]
            built = build_plan(plan.plan_id, plan.text, parsed, self.cfg, None, plan.lang)   # order words: graph's job
            built.questions, built.warnings = plan.questions, plan.warnings
            self.plans[plan.plan_id] = plan = built
            prev: dict[str, Optional[str]] = {}
            for gid, node in plan.nodes.items():
                feas = self.scheduler.feasible_robots(node.goal, self._infos)
                prev[gid] = feas[0] if feas else None
                if not feas:
                    plan.warnings.append(f"{gid}: no robot can do this goal")
            self.preview[plan.plan_id] = prev
            for gid in plan.nodes:
                self._goal_event(plan, gid)
            if any(v is None for v in prev.values()):
                return self._refuse(plan, "no feasible robot for at least one goal")
            self._set_plan_state(plan, PlanState.AWAITING_APPROVAL)
            if self.cfg.policy.approval == "auto" and all(not r.real for r in self.cfg.robots):
                await self.approve(plan.plan_id, "auto")
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 - any failure of understanding refuses the plan
            self._refuse(self.plans[plan.plan_id], f"understanding failed: {type(e).__name__}: {e}")
        finally:
            self._asking.pop(plan.plan_id, None)

    def _run_question(self, plan: Plan, rel: Release, ev: dict) -> None:
        """A robot's question WHILE it runs a goal (policy.relay_run_questions): tell the person once. The robot may say it twice (a clarify,
        then the listen that waits for the typed answer): while one waits, only another question with text of its own counts as new."""
        listen = ev.get("listen")
        text = str(ev.get("question") or ev.get("text") or (listen.get("prompt") if isinstance(listen, dict) else "") or "").strip()
        key = (plan.plan_id, rel.robot)
        waiting = key in self._run_qtext
        if not text or text == self._run_qtext.get(key) or (waiting and not (ev.get("question") or ev.get("text"))):
            return
        if not waiting:
            self._run_waiting.setdefault(plan.plan_id, []).append(rel.robot)
        self._run_qtext[key] = text
        plan.questions.append(text)
        self._pub("question", plan_id=plan.plan_id, robot=rel.robot, goal_id=rel.goal_id, text=text)

    def _run_question_over(self, plan_id: str, robot: str) -> None:
        """The question was answered, or the goal ended: it no longer waits."""
        self._run_qtext.pop((plan_id, robot), None)
        waiting = self._run_waiting.get(plan_id, [])
        if robot in waiting:
            waiting.remove(robot)

    async def answer(self, plan_id: str, text: str) -> None:
        plan = self.plans[plan_id]
        self.answers.setdefault(plan_id, []).append(text)
        rid = self._asking.get(plan_id)
        fn = getattr(self.registry.spokes.get(rid), "answer", None) if rid else None
        during_goal = rid is None and bool(self._run_waiting.get(plan_id))
        if during_goal:                                  # the oldest question that a running goal asked
            rid = self._run_waiting[plan_id][0]
            fn = getattr(self.registry.spokes.get(rid), "answer_run", None)
        relayed = bool(await fn(text)) if fn is not None else False     # a spoke answers True only when the robot took it
        if during_goal and relayed:
            self._run_question_over(plan_id, rid)
        self._pub("answer", plan_id=plan.plan_id, robot=rid, relayed=relayed)

    # ---------------------------------------------------------------- approve / run
    async def approve(self, plan_id: str, operator: str) -> None:
        plan = self.plans[plan_id]
        if plan.state != PlanState.AWAITING_APPROVAL:
            raise ApprovalError(f"plan {plan_id} is {plan.state.value}, not awaiting approval")
        plan.approved_by = operator
        self._set_plan_state(plan, PlanState.RUNNING)
        self._pub("approved", plan_id=plan_id, operator=operator)
        self._drivers[plan_id] = asyncio.create_task(self._drive(plan))
        if self._liveness_task is None or self._liveness_task.done():
            self._liveness_task = asyncio.create_task(self._liveness())

    def reject(self, plan_id: str, operator: str) -> None:
        """The person says no to the read-back: the plan is dropped (stopped, every goal canceled, nothing had moved).
        ApprovalError unless the plan is awaiting approval. A changed request is a NEW request."""
        plan = self.plans[plan_id]
        if plan.state != PlanState.AWAITING_APPROVAL:
            raise ApprovalError(f"plan {plan_id} is {plan.state.value}, not awaiting approval")
        before = {g: n.state for g, n in plan.nodes.items()}
        self.scheduler.stop_all(plan, _PlanLocks(self.locks, plan_id))
        self._sync_goal_events(plan, before)
        self._set_plan_state(plan, PlanState.STOPPED)
        self._pub("rejected", plan_id=plan_id, operator=operator)

    async def _drive(self, plan: Plan) -> None:
        sch = self.scheduler
        try:
            while plan.state == PlanState.RUNNING:
                if not self._infos:
                    await self.refresh_robots()
                before = {g: n.state for g, n in plan.nodes.items()}
                sch.refresh(plan)
                now = self.clock()
                kinds = {r: self.plans[p].nodes[g].goal.type for r, (p, g) in self._active.items()}
                for rel in sch.next_releases(plan, self._infos, self._idle(), _PlanLocks(self.locks, plan.plan_id),
                                             self._holding, self.assign.facts(now, kinds)):
                    self._start_goal(plan, rel)
                self._sync_goal_events(plan, before)
                if self._settle(plan):
                    break
                self._wake.clear()
                try:
                    await asyncio.wait_for(self._wake.wait(), POLL_S)
                except asyncio.TimeoutError:
                    pass
        except asyncio.CancelledError:
            raise

    def _settle(self, plan: Plan) -> bool:
        """Update the plan state from its goals; True when it reached a terminal state."""
        st = self.scheduler.plan_state(plan)
        self._set_plan_state(plan, st)
        return st in TERMINAL

    def _start_goal(self, plan: Plan, rel: Release) -> None:
        if rel.warning and rel.warning not in plan.warnings:
            plan.warnings.append(rel.warning)
        self._active[rel.robot] = (plan.plan_id, rel.goal_id)
        self._last_ok[rel.robot] = self.clock()
        self.assign.started(rel.robot, self.clock())
        self._set_robot(rel.robot, "busy")
        self._goal_event(plan, rel.goal_id)
        self._goal_tasks[(plan.plan_id, rel.goal_id)] = asyncio.create_task(self._run_goal(plan, rel))

    @staticmethod
    def goal_hash(goal: Goal) -> str:
        return hashlib.sha256(json.dumps(goal.as_dict(), sort_keys=True, default=str).encode()).hexdigest()

    async def _run_goal(self, plan: Plan, rel: Release) -> None:
        node = plan.nodes[rel.goal_id]
        ref = {"plan_id": f"{self._token}-{plan.plan_id}", "goal_id": rel.goal_id, "attempt": rel.attempt, "hash": self.goal_hash(node.goal)}
        t0 = self.clock()
        outcome: Optional[Outcome] = None
        note = self._live[(plan.plan_id, rel.goal_id)] = WorldNote()
        try:
            async for ev in self.registry.spokes[rel.robot].run_goal(node.goal, ref):
                kind = ev.get("event")
                note.feed(ev)
                self._robot_says(plan.plan_id, rel.robot, ev)
                if getattr(self.cfg.policy, "relay_run_questions", False) and is_question(ev):
                    self._run_question(plan, rel, ev)
                if kind == "refused":
                    busy = ev.get("reason") == "busy"
                    outcome = Outcome(started=False, status="failed", code="busy" if busy else "refused",
                                      msg=str(ev.get("reason", "")))
                    break
                if node.state == GoalState.RELEASED:
                    before = node.state
                    self.scheduler.mark_started(plan, rel.goal_id)
                    if node.state != before:
                        self._goal_event(plan, rel.goal_id)
                if kind == "done":
                    st = ev.get("status") or "failed"
                    if st == "success":
                        outcome = Outcome(status="success", run_id=str(ev.get("run_id", "")))
                    else:
                        outcome = Outcome(status=st, code=ev.get("code") or st, msg=str(ev.get("msg", "")),
                                          run_id=str(ev.get("run_id", "")))
                    break
            if outcome is None:
                outcome = Outcome(status="failed", code="lost", msg="the robot's event stream ended without done")
        except asyncio.CancelledError:
            raise                      # stop-all or liveness already settled this goal
        except Exception as e:  # noqa: BLE001
            outcome = Outcome(status="failed", code="lost", msg=f"{type(e).__name__}: {e}")
        finally:
            self._live.pop((plan.plan_id, rel.goal_id), None)
            self._run_question_over(plan.plan_id, rel.robot)
        outcome.duration_s = self.clock() - t0
        if outcome.started:
            remember_holding(self._holding, rel.robot, note)
        self._finish(plan, rel, note.stamp(outcome))

    def _finish(self, plan: Plan, rel: Release, outcome: Outcome, keep_locks: bool = False) -> None:
        node = plan.nodes[rel.goal_id]
        if node.state not in (GoalState.RELEASED, GoalState.RUNNING):
            return                     # already settled (stop-all)
        if self._stopping and ended_by_stop(outcome):
            node.outcome = outcome         # the operator's stop ended it: stop_all marks it canceled (stopped), not failed
            return
        self.assign.finished(rel.robot, node.goal.type, outcome)
        before = {g: n.state for g, n in plan.nodes.items()}
        pl = _PlanLocks(self.locks, plan.plan_id)
        held = pl.held_by(rel.goal_id)
        if outcome.started and node.state == GoalState.RELEASED:
            self.scheduler.mark_started(plan, rel.goal_id)
        self.scheduler.on_outcome(plan, rel.goal_id, outcome, pl)
        if keep_locks and held:
            pl.try_acquire(rel.goal_id, held)      # a lost robot's locks wait for the operator
            self._pub("lock_held", plan_id=plan.plan_id, goal_id=rel.goal_id, robot=rel.robot, resources=sorted(held))
        if (self._active.get(rel.robot) or ("", ""))[1] == rel.goal_id:
            self._active.pop(rel.robot, None)
        if not outcome.started:
            self._cooldown[rel.robot] = self.clock() + BUSY_COOLDOWN_S
        if self._rstate.get(rel.robot) != "lost":
            self._set_robot(rel.robot, "idle")
        self._goal_tasks.pop((plan.plan_id, rel.goal_id), None)
        self._sync_goal_events(plan, before)
        self._goal_event(plan, rel.goal_id)
        self._settle(plan)
        self._wake.set()

    # ---------------------------------------------------------------- liveness
    async def _probe(self, robot: str) -> bool:
        try:
            st = await asyncio.wait_for(self.registry.spokes[robot].status(), self.cfg.policy.liveness_s)
            return bool(st.get("reachable", False))
        except Exception:  # noqa: BLE001
            return False

    async def _liveness(self) -> None:
        lim = self.cfg.policy.liveness_s
        while True:
            await asyncio.sleep(lim / 2)
            for robot in list(self._rstate):
                state = self._rstate[robot]
                if robot not in self._active and state != "lost":
                    continue
                ok = await self._probe(robot)
                now = self.clock()
                if ok:
                    self._last_ok[robot] = now
                    if state == "lost" and robot not in self._active:
                        self._set_robot(robot, "idle")
                elif state != "lost" and now - self._last_ok.get(robot, now) >= lim:
                    self._lose(robot)

    def _lose(self, robot: str) -> None:
        act = self._active.get(robot)
        self._set_robot(robot, "lost")
        if not act:
            return
        plan = self.plans[act[0]]
        task = self._goal_tasks.pop(act, None)
        if task:
            task.cancel()
        node = plan.nodes[act[1]]
        self._finish(plan, Release(plan_id=act[0], goal_id=act[1], robot=robot, attempt=node.attempt),
                     Outcome(status="failed", code="lost", msg="robot unreachable"), keep_locks=True)

    def release_lock(self, resource: str) -> Optional[str]:
        """Operator frees a lock held by a lost robot's goal. Returns the goal id that held it."""
        gid = self.locks.operator_release(resource)
        self._pub("lock_released", resource=resource, goal_id=gid)
        self._wake.set()
        return gid

    # ---------------------------------------------------------------- stop
    async def stop_all(self) -> list[CancelResult]:
        async def one(rid: str) -> CancelResult:
            try:
                res = await asyncio.wait_for(self.registry.spokes[rid].cancel(), CANCEL_TIMEOUT_S)
            except Exception as e:  # noqa: BLE001
                return CancelResult(robot=rid, ok=False, errors={"cancel": f"{type(e).__name__}: {e}"},
                                    warning=f"{rid}: cancel failed ({type(e).__name__}); the robot may still be moving")
            if still_planning(res, planning):
                res.warning = ""                    # nothing to cancel yet: it is said in the stop line, not as a failed cancel
            elif not res.warning and (not res.ok or (not res.cancelled and rid in self._active)):
                res.warning = (f"{rid}: cancel reported not ok" if not res.ok
                               else f"{rid}: nothing was cancelled while a goal was running there")
            return res

        running_on = dict(self._active)
        running = {(p, g) for (p, g) in running_on.values() if self.plans[p].nodes[g].state == GoalState.RUNNING}
        planning = planning_robots(running_on, self._live, running)     # RUNNING but no step yet: still planning
        self._stopping = True
        try:
            results = list(await asyncio.gather(*(one(r.id) for r in self.cfg.robots if r.id in self.registry.spokes)))
        finally:
            self._stopping = False
        warns = [r.warning for r in results if r.warning]
        self._pub("stop", robots=list(running_on), planning=sorted(r.robot for r in results if still_planning(r, planning)),
                  warnings=warns, results=[r.model_dump() for r in results])
        self._mark_stopped_goals()
        for key, task in list(self._goal_tasks.items()):
            task.cancel()
        for pid, plan in self.plans.items():
            if plan.state in TERMINAL:
                continue
            t = self._understand_tasks.get(pid)
            if t and not t.done():
                t.cancel()
            before = {g: n.state for g, n in plan.nodes.items()}
            self.scheduler.stop_all(plan, _PlanLocks(self.locks, pid))
            plan.warnings.extend(warns)
            self._sync_goal_events(plan, before)
            self._set_plan_state(plan, PlanState.STOPPED)
        self._goal_tasks.clear()
        self._active.clear()
        for rid in list(self._rstate):
            if self._rstate[rid] != "lost":
                self._set_robot(rid, "idle")
        self._wake.set()
        return results

    def _mark_stopped_goals(self) -> None:
        """A RUNNING goal that the stop ends without a robot answer gets its outcome from what its events showed (stopped,
        moved or not, what it holds); the plan then marks it canceled."""
        for (pid, gid), note in self._live.items():
            node = self.plans[pid].nodes[gid]
            if node.state == GoalState.RUNNING and node.outcome is None:
                node.outcome = stopped_outcome(note)
            if node.robot and node.state in (GoalState.RELEASED, GoalState.RUNNING):
                remember_holding(self._holding, node.robot, note)

    # ---------------------------------------------------------------- wait / close
    async def wait(self, plan_id: str, timeout: Optional[float] = None,
                   until: Optional[set[PlanState]] = None) -> Plan:
        """Until the plan is terminal (or in one of `until`); raises asyncio.TimeoutError on timeout."""
        goal = until or TERMINAL
        end = None if timeout is None else self.clock() + timeout

        async def loop() -> Plan:
            while True:
                plan = self.plans[plan_id]
                if plan.state in goal:
                    return plan
                ev = self._changed.setdefault(plan_id, asyncio.Event())
                ev.clear()
                if self.plans[plan_id].state in goal:
                    return self.plans[plan_id]
                await ev.wait()

        return await asyncio.wait_for(loop(), None if end is None else max(0.0, end - self.clock()))

    async def close(self) -> None:
        tasks = [*self._goal_tasks.values(), *self._drivers.values(), *self._understand_tasks.values()]
        if self._liveness_task:
            tasks.append(self._liveness_task)
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    # ---------------------------------------------------------------- views
    def plan_view(self, plan: Plan) -> dict:
        prev = self.preview.get(plan.plan_id, {})
        return {
            "plan_id": plan.plan_id, "text": plan.text, "state": plan.state.value,
            "goals": [{"goal_id": g, "goal": plan.nodes[g].goal.as_dict(), "after": list(plan.nodes[g].after),
                       "robot": plan.nodes[g].robot or prev.get(g), "state": plan.nodes[g].state.value,
                       "outcome": plan.nodes[g].outcome.model_dump() if plan.nodes[g].outcome else None,
                       "choice": plan.nodes[g].choice.model_dump() if plan.nodes[g].choice else None}
                      for g in (plan.order or list(plan.nodes))],
            "questions": list(plan.questions), "warnings": list(plan.warnings), "approved_by": plan.approved_by,
        }
