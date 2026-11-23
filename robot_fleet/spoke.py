"""HttpSpoke: one robot_agent robot over HTTP (httpx) and WebSocket (websockets). docs/SPEC.md section 5."""

from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator, Optional

import httpx
import websockets

from .models import CancelResult, Goal, RobotInfo
from .talk import Talk, is_question

_END = ("done", "refused")
# the request-level planner of robot_agent that runs the AssistLoop (docs/fleet_seams.md): WITHOUT it the robot takes its default open-loop
# path, which ignores `goals` and `goals_only` and EXECUTES the prompt, even for an understand-only call
PLANNER = "sage"


def _goal_kinds(value: Any) -> dict[str, Any]:
    """The `goal_kinds` of a manifest answer as a kind -> row dict; {} when the robot reports none (or something else)."""
    return {str(k): v for k, v in value.items() if isinstance(v, dict)} if isinstance(value, dict) else {}


def _question_kinds(value: Any) -> list[str]:
    """The `question_kinds` of a manifest answer: its strings, in order; [] when the robot reports none."""
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _ws_url(base: str) -> str:
    b = base.rstrip("/")
    if b.startswith("https://"):
        b = "wss://" + b[len("https://"):]
    elif b.startswith("http://"):
        b = "ws://" + b[len("http://"):]
    return b + "/ws/agent"


class HttpSpoke:
    def __init__(self, robot_id: str, url: str, *, http_timeout: float = 5.0, connect_timeout: float = 5.0,
                 event_timeout: Optional[float] = None, answer_timeout: Optional[float] = 120.0,
                 relay_run_questions: bool = False):
        """http_timeout: REST calls; connect_timeout: WS open; event_timeout: max wait for the next WS event (None: no limit);
        answer_timeout: max wait for the person's answer once the robot asked a question while understanding (None: no limit).
        relay_run_questions: a goal run keeps its socket answerable (answer_run) and `answer_timeout` also counts while the robot's
        question waits there; False (the default): a goal run is read only, as before."""
        self.robot_id = robot_id
        self.url = url.rstrip("/")
        self.http_timeout = http_timeout
        self.connect_timeout = connect_timeout
        self.event_timeout = event_timeout
        self.answer_timeout = answer_timeout
        self._talk: Optional[Talk] = None            # the open understanding socket (one at a time), for answer()
        self._running = 0                            # goals being run through this spoke
        self.relay_run_questions = relay_run_questions
        self._run_talk: Optional[Talk] = None        # the open goal socket (one goal per robot at a time), for answer_run()

    # ---- REST
    async def _get(self, path: str) -> Any:
        async with httpx.AsyncClient(timeout=self.http_timeout) as c:
            r = await c.get(self.url + path)
            r.raise_for_status()
            return r.json()

    async def manifest(self) -> RobotInfo:
        d = await self._get("/robot/manifest")
        return RobotInfo(id=self.robot_id, version=str(d.get("version", "")),
                         plan_actions=list(d.get("plan_actions") or []), places=list(d.get("places") or []),
                         site=str(d.get("site", "") or ""), goal_kinds=_goal_kinds(d.get("goal_kinds")),
                         question_kinds=_question_kinds(d.get("question_kinds")))

    async def status(self) -> dict[str, Any]:
        try:
            d = await self._get("/runs")
        except Exception as e:  # never raises
            return {"reachable": False, "active_run": None, "error": str(e)}
        runs = d.get("runs", d) if isinstance(d, dict) else d
        active = d.get("active") if isinstance(d, dict) else None
        if active is None and isinstance(runs, list):
            for r in runs:
                if isinstance(r, dict) and r.get("status") in ("running", "active"):
                    active = r.get("run_id") or r.get("id")
                    break
        return {"reachable": True, "active_run": active}

    async def cancel(self) -> CancelResult:
        was_running = self._running > 0
        try:
            async with httpx.AsyncClient(timeout=self.http_timeout) as c:
                r = await c.post(self.url + "/agent/cancel")
                r.raise_for_status()
                d = r.json()
        except Exception as e:
            return CancelResult(robot=self.robot_id, ok=False, errors={"cancel": str(e)},
                                warning=f"cancel failed on {self.robot_id}: {e}")
        ok = bool(d.get("ok", False))
        cancelled = [str(x) for x in (d.get("cancelled") or [])]
        errors = {str(k): str(v) for k, v in (d.get("errors") or {}).items()} if isinstance(d.get("errors"), dict) else {}
        warning = ""
        if not ok:
            warning = f"cancel reported not ok on {self.robot_id}: {errors or d}"
        elif not cancelled and was_running:
            warning = f"cancel on {self.robot_id} cancelled nothing while a goal was running there"
        return CancelResult(robot=self.robot_id, ok=ok, cancelled=cancelled, errors=errors, warning=warning)

    # ---- WebSocket
    async def _stream(self, first: dict[str, Any], talk: Optional[Talk] = None) -> AsyncIterator[dict[str, Any]]:
        """Send `first`, yield event dicts until 'done' or 'refused'. A connection that fails to open yields
        a 'refused' event (reason 'unreachable'); one that drops mid-run yields a failed 'done' (code 'lost').
        With `talk`, the socket stays open and answerable while a question is pending; no answer within
        `answer_timeout` yields a failed 'done' (code 'unanswered')."""
        try:
            ws = await asyncio.wait_for(websockets.connect(_ws_url(self.url)), self.connect_timeout)
        except Exception as e:
            yield {"event": "refused", "reason": "unreachable", "msg": str(e)}
            return
        try:
            await ws.send(json.dumps(first))
            if talk is not None:
                talk.ws = ws
            while True:
                limit = talk.timeout(self.event_timeout, self.answer_timeout) if talk else self.event_timeout
                try:
                    raw = await asyncio.wait_for(ws.recv(), limit)
                except asyncio.TimeoutError:
                    waiting = talk is not None and talk.pending
                    yield {"event": "done", "status": "failed", "code": "unanswered" if waiting else "lost",
                           "msg": "no answer to the robot's question" if waiting else "event timeout"}
                    return
                except websockets.ConnectionClosed:
                    yield {"event": "done", "status": "failed", "code": "lost", "msg": "connection closed"}
                    return
                try:
                    ev = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                if not isinstance(ev, dict):
                    continue
                if talk is not None and is_question(ev):
                    talk.pending = True
                yield ev
                if ev.get("event") in _END:
                    return
        finally:
            if talk is not None:
                talk.ws, talk.pending = None, False
            await ws.close()

    async def understand(self, text: str, lang: str = "en") -> AsyncIterator[dict[str, Any]]:
        first = {"prompt": text, "lang": lang, "planner": PLANNER, "options": {"goals_only": "1", "confirm_task": "0"}}
        self._talk = talk = Talk()
        try:
            async for ev in self._stream(first, talk):
                yield ev
        finally:
            if self._talk is talk:
                self._talk = None

    async def answer(self, text: str) -> bool:
        """The person's answer to the robot's question, on the understanding socket (`{"text": ...}`: an event into the run).
        False when no understanding is open (nothing is sent)."""
        return await self._talk.send_answer(text) if self._talk is not None else False

    async def answer_run(self, text: str) -> bool:
        """The person's answer to a question the robot asked WHILE running a goal, on the goal's socket (`{"text": ...}`).
        False when no goal socket is open or this spoke does not relay run questions (nothing is sent)."""
        return await self._run_talk.send_answer(text) if self._run_talk is not None else False

    async def run_goal(self, goal: Goal, ref: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
        g = goal.as_dict()
        first = {"prompt": " ".join(str(g.get(k)) for k in ("type", "object", "from", "to") if g.get(k)),
                 "goals": [g], "planner": PLANNER, "options": {"accept_goals": "1"}, "client_ref": ref, "busy": "refuse"}
        self._running += 1
        talk = Talk() if self.relay_run_questions else None
        self._run_talk = talk
        try:
            async for ev in self._stream(first, talk):
                if ev.get("event") == "duplicate" and ev.get("run_id"):
                    # same key and hash already seen: never a second run. A run still going keeps streaming on this socket
                    # (the robot sends run_attached and then the run's events); a run already over is read from GET /runs/{id}
                    if ev.get("state") in ("done", "failed"):
                        async for e2 in self._attach(str(ev["run_id"])):
                            yield e2
                        return
                yield ev
        finally:
            self._running -= 1
            if self._run_talk is talk:
                self._run_talk = None

    async def _attach(self, run_id: str) -> AsyncIterator[dict[str, Any]]:
        yield {"event": "attached", "run_id": run_id}
        while True:
            try:
                d = await self._get(f"/runs/{run_id}")
            except Exception as e:
                yield {"event": "done", "status": "failed", "code": "lost", "msg": str(e), "run_id": run_id}
                return
            st = d.get("outcome") or d.get("status")
            if d.get("state") in ("done", "failed") or st in ("success", "failed", "aborted"):
                yield {"event": "done", "status": st or "failed", "code": d.get("code"), "msg": d.get("msg", ""), "run_id": run_id}
                return
            await asyncio.sleep(0.5)
