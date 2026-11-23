"""FakeSpoke: a scripted robot for tests. Never opens a socket (docs/SPEC.md section 5)."""

from __future__ import annotations

import asyncio
from typing import Any, AsyncIterator, Callable, Optional

from .models import CancelResult, Goal, Outcome, RobotInfo


class FakeSpoke:
    def __init__(self, robot_id: str, *, plan_actions=("MoveTo", "Find", "Pick", "Place", "PutIn", "Open", "Close"),
                 places=(), outcomes: Optional[dict[str, Outcome]] = None, latency: float = 0.0,
                 understand_goals: Optional[list[dict]] = None, busy: bool = False, hang: bool = False,
                 real: bool = False, ask: Optional[str] = None, goals_for_answer: Optional[Callable[[str], list[dict]]] = None,
                 readback: bool = False, answer_timeout: float = 5.0,
                 holds: Optional[dict[str, str]] = None, plan_time: float = 0.0,
                 run_ask: Optional[str] = None, run_ask_goals: Optional[set] = None, run_ask_listen: bool = False,
                 check_ask: Optional[str] = None, goals_after_check: Optional[Callable[[str], list[dict]]] = None):
        self.robot_id = robot_id
        self.plan_actions = list(plan_actions)
        self.places = list(places)
        self.outcomes = dict(outcomes or {})        # by goal_id; a goal without an entry succeeds
        self.latency = latency
        self.understand_goals = list(understand_goals or [])
        self.busy = busy
        self.hang = hang
        self.real = real
        self.ask = ask                               # a question asked once while understanding (the person answers via answer())
        self.goals_for_answer = goals_for_answer     # answer text -> the goals the robot then understands (default: understand_goals)
        self.readback = readback                     # after `understand`, send the "Is that right?" clarify a real robot sends
        self.check_ask = check_ask                   # after `understand`, a real question of round 1 and no kind (the robot's own understanding check)
        self.goals_after_check = goals_after_check   # answer text -> the goals the robot understands after that answer (default: the same goals)
        self.answer_timeout = answer_timeout
        self.holds = holds                           # None: events carry no world; else goal_id -> object held at the end ("" or absent: nothing)
        self.plan_time = plan_time                   # seconds of planning before the first step_start (cancel cancels nothing until then)
        self.run_ask = run_ask                       # a question asked once DURING a goal run, after its first step (answered by answer_run())
        self.run_ask_goals = set(run_ask_goals or ())    # goal ids that ask it (empty: every goal)
        self.run_ask_listen = run_ask_listen         # after the clarify, also send the `listen` event of a typed-answer request (no text)
        self.run_answers: list[str] = []
        self._run_answered = asyncio.Event()
        self.moving = False
        self.answers: list[str] = []
        self._answered = asyncio.Event()
        self.reachable = True                        # set False to simulate a lost robot
        self.calls: list[tuple] = []
        self.refs: list[dict] = []
        self.active: Optional[str] = None            # goal_id being run

    def _check_reachable(self) -> None:
        if not self.reachable:
            raise ConnectionError(f"{self.robot_id}: unreachable")

    async def manifest(self) -> RobotInfo:
        self.calls.append(("manifest",))
        self._check_reachable()
        return RobotInfo(id=self.robot_id, version="fake", plan_actions=self.plan_actions,
                         places=self.places, site="fake", real=self.real)

    async def understand(self, text: str, lang: str = "en") -> AsyncIterator[dict[str, Any]]:
        self.calls.append(("understand", text))
        self._check_reachable()
        if self.latency:
            await asyncio.sleep(self.latency)
        goals = list(self.understand_goals)
        if self.ask:
            yield {"event": "clarify", "question": self.ask}
            try:
                await asyncio.wait_for(self._answered.wait(), self.answer_timeout)
            except asyncio.TimeoutError:
                yield {"event": "done", "status": "failed", "code": "unanswered", "msg": "no answer to the robot's question"}
                return
            if self.goals_for_answer:
                goals = list(self.goals_for_answer(self.answers[-1]))
        yield {"event": "understand", "goals": goals}
        if self.check_ask:                           # a clarify of round 1 without a kind: a question, not the read-back
            yield {"event": "clarify", "question": self.check_ask, "round": 1}
            try:
                await asyncio.wait_for(self._answered.wait(), self.answer_timeout)
            except asyncio.TimeoutError:
                yield {"event": "done", "status": "failed", "code": "unanswered", "msg": "no answer to the robot's question"}
                return
            if self.goals_after_check:
                yield {"event": "understand", "goals": list(self.goals_after_check(self.answers[-1]))}
        if self.readback:
            yield {"event": "clarify", "question": "Is that right?", "round": 1, "kind": "confirm"}   # the shape robot_agent sends (phases/agree.py)
        yield {"event": "done", "status": "understood"}

    async def answer(self, text: str) -> bool:
        self.calls.append(("answer", text))
        if not (self.ask or self.check_ask) or self._answered.is_set():
            return False
        self.answers.append(text)
        self._answered.set()
        return True

    async def answer_run(self, text: str) -> bool:
        self.calls.append(("answer_run", text))
        if not self.run_ask or self.active is None or self._run_answered.is_set():
            return False
        self.run_answers.append(text)
        self._run_answered.set()
        return True

    async def run_goal(self, goal: Goal, ref: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
        gid = ref.get("goal_id", "")
        self.calls.append(("run_goal", gid, ref.get("attempt")))
        self.refs.append(dict(ref))
        if not self.reachable or self.busy:
            yield {"event": "refused", "reason": "busy" if self.reachable else "unreachable"}
            return
        self.active = gid
        try:
            yield {"event": "started", "goal_id": gid}
            if self.latency:
                await asyncio.sleep(self.latency)
            if self.plan_time:
                await asyncio.sleep(self.plan_time)
            self.moving = True
            yield {"event": "step_start", "skill": "move"}
            if self.run_ask and (not self.run_ask_goals or gid in self.run_ask_goals):
                yield {"event": "clarify", "question": self.run_ask, "round": 0, "kind": "bt_goal"}
                if self.run_ask_listen:
                    yield {"event": "data", "listen": {"id": "x", "prompt": "", "mode": "text"}}
                try:
                    await asyncio.wait_for(self._run_answered.wait(), self.answer_timeout)
                except asyncio.TimeoutError:
                    yield {"event": "done", "status": "failed", "code": "unanswered", "msg": "no answer to the robot's question"}
                    return
                self._run_answered.clear()
            if self.hang:
                await asyncio.Event().wait()         # until cancelled by the caller
            out = self.outcomes.get(gid) or Outcome(status="success")
            done: dict[str, Any] = {"event": "done", "status": out.status}
            if out.code:
                done["code"] = out.code
            if out.msg:
                done["msg"] = out.msg
            if self.holds is not None:
                done["world"] = {"holding": self.holds.get(gid) or None}
            yield done
        finally:
            self.active, self.moving = None, False

    async def cancel(self) -> CancelResult:
        self.calls.append(("cancel",))
        if not self.reachable:
            return CancelResult(robot=self.robot_id, ok=False, errors={"cancel": "unreachable"},
                                warning="cancel failed: unreachable")
        cancelled = [self.active] if self.active and (self.moving or not self.plan_time) else []
        return CancelResult(robot=self.robot_id, ok=True, cancelled=cancelled)

    async def status(self) -> dict[str, Any]:
        self.calls.append(("status",))
        return {"reachable": self.reachable, "active_run": self.active}
