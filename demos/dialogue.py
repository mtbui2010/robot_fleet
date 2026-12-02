"""Play a scripted person against the fleet manager (in process) and record the conversation for a video.

usage: python demos/dialogue.py --config demos/fleet.sim_two_humble.yaml [--scenarios demos/dialogues.json] [--only a,b] [--out-dir demos/results]
Each scenario is a list of USER turns read from the file (a person simulation, not an LLM). A turn:
  {"do": "request|answer|approve|reject|stop", "say": "<what the person says>",
   "wait": "question|awaiting_approval|running|goal_running|done" (optional: wait for this first),
   "delay_s": 0.0 (the person's reaction time), "timeout_s": 60, "optional": false (skip the turn when its wait can never come true)}
The fleet's `say` events are the other half. Output: <out-dir>/dialogue_<name>.json
  {"name", "timeline": [{t_s, who: "user"|"fleet"|<robot id>|"system", text, plan_id, kind}], "states": [{t_s, event, ...}], "plans", "ended"}
Needs `policy.approval: required` (the file's `auto` is overridden in memory: this demo is about approval).
"""
import argparse
import asyncio
import json
import time
from pathlib import Path

from robot_fleet.config import load
from robot_fleet.events import EventHub
from robot_fleet.locks import LockTable
from robot_fleet.models import PlanState
from robot_fleet.orchestrator import Orchestrator
from robot_fleet.registry import Registry
from robot_fleet.scheduler import Scheduler

TERMINAL = {PlanState.DONE, PlanState.FAILED, PlanState.STOPPED, PlanState.REFUSED}
_STATE_WAITS = {"awaiting_approval": {PlanState.AWAITING_APPROVAL}, "running": {PlanState.RUNNING}, "done": TERMINAL}
_U, _A, _R = PlanState.UNDERSTANDING, PlanState.AWAITING_APPROVAL, PlanState.RUNNING
_STILL_POSSIBLE = {"question": {_U}, "awaiting_approval": {_U, _A}, "running": {_U, _A, _R}, "goal_running": {_U, _A, _R}}   # plan states a wait can still come true in


class StampedHub(EventHub):
    """The event hub that remembers when each event came (seconds since `t0`, by `clock`)."""

    def __init__(self, clock=time.monotonic) -> None:
        super().__init__(maxsize=10000, keep=100000)
        self.clock, self.t0, self.stamps = clock, clock(), []

    def publish(self, event) -> None:
        self.stamps.append(round(self.clock() - self.t0, 3))
        super().publish(event)


class Abort(Exception):
    """The scripted person cannot go on (a wait that never came true)."""


def _plan(orch, pid):
    return orch.plans[pid]


def _count(hub, kind, pid):
    return sum(1 for e in hub.of(kind) if e.get("plan_id") == pid)


def holds(orch, hub, pid, cond: str) -> bool:
    plan = _plan(orch, pid)
    if cond == "question":
        return _count(hub, "question", pid) > _count(hub, "answer", pid)
    if cond == "goal_running":
        return any(n.state.value == "running" for n in plan.nodes.values())
    if cond in _STATE_WAITS:
        return plan.state in _STATE_WAITS[cond]
    raise Abort(f"unknown wait '{cond}'")


def hopeless(orch, hub, pid, cond: str) -> bool:
    """True when `cond` (checked false just before) can no longer come true: the plan went past the stages it needs."""
    return _plan(orch, pid).state not in _STILL_POSSIBLE.get(cond, set(PlanState))


async def wait_for(orch, hub, pid, cond: str, timeout_s: float, poll_s: float = 0.02) -> str:
    """'ok' | 'hopeless' | 'timeout'."""
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        if holds(orch, hub, pid, cond):
            return "ok"
        if hopeless(orch, hub, pid, cond):
            return "hopeless"
        await asyncio.sleep(poll_s)
    return "timeout"


class Player:
    def __init__(self, orch, hub, lang: str = "en") -> None:
        self.orch, self.hub, self.lang = orch, hub, lang
        self.pid = None

    def _user(self, kind: str, text: str, who: str = "user") -> dict:
        """The person's line goes on the hub like any event, so the timeline keeps the exact order of what happened."""
        ev = {"event": "user", "who": who, "text": text, "plan_id": self.pid, "kind": kind}
        self.hub.publish(ev)
        return ev

    async def turn(self, t: dict) -> None:
        kind, text, operator = t["do"], t.get("say", ""), t.get("operator", "user")
        if t.get("wait"):
            res = await wait_for(self.orch, self.hub, self.pid, t["wait"], float(t.get("timeout_s", 60)))
            if res != "ok" and t.get("optional"):
                self._user("skipped", f"(turn skipped: {kind} '{text}': nothing to wait for: {t['wait']})", who="system")
                return
            if res != "ok":
                raise Abort(f"{res} waiting for '{t['wait']}' before '{kind}' on {self.pid}")
        await asyncio.sleep(float(t.get("delay_s", 0)))
        await self._act(kind, text, operator)

    async def _act(self, kind: str, text: str, operator: str) -> None:
        if kind == "request":
            ev = self._user(kind, text)                         # said before the fleet answers; the plan id is filled in once known
            self.pid = ev["plan_id"] = await self.orch.submit(text, self.lang)
            return
        self._user(kind, text)
        if kind == "answer":
            await self.orch.answer(self.pid, text)
        elif kind == "approve":
            await self.orch.approve(self.pid, operator)
        elif kind == "reject":
            self.orch.reject(self.pid, operator)
        elif kind == "stop":
            await self.orch.stop_all()
        else:
            raise Abort(f"unknown turn '{kind}'")


def timeline(hub) -> list[dict]:
    rows = []
    for t, e in zip(hub.stamps, hub.events):
        if e.get("event") == "say":
            rows.append({"t_s": t, "who": e["speaker"], "text": e["text"], "plan_id": e.get("plan_id"), "kind": e["kind"]})
        elif e.get("event") == "user":
            rows.append({"t_s": t, "who": e["who"], "text": e["text"], "plan_id": e["plan_id"], "kind": e["kind"]})
    return rows


def states(hub) -> list[dict]:
    keep = ("plan_state", "goal_state", "robot_state", "approved", "rejected", "question", "answer", "stop", "lock_held")
    return [{"t_s": t, **{k: v for k, v in e.items() if k != "results"}} for t, e in zip(hub.stamps, hub.events) if e.get("event") in keep]


async def play(orch, hub, scenario: dict) -> dict:
    """Run one scenario's turns, wait for the last plan to end, and return the recording."""
    player, ended = Player(orch, hub, scenario.get("lang", "en")), "terminal"
    try:
        for t in scenario["turns"]:
            await player.turn(t)
        if player.pid and _plan(orch, player.pid).state not in TERMINAL:
            await orch.wait(player.pid, float(scenario.get("end_timeout_s", 120)))
    except (Abort, asyncio.TimeoutError, KeyError) as e:
        ended = f"aborted: {type(e).__name__}: {e}"
        await orch.stop_all()                           # never leave a robot moving after a script that gave up
    await asyncio.sleep(0.05)
    return {"name": scenario["name"], "description": scenario.get("description", ""), "ended": ended,
            "timeline": timeline(hub), "states": states(hub),
            "plans": [orch.plan_view(p) for p in orch.plans.values()]}


def build(cfg_path: str):
    cfg = load(cfg_path)
    cfg.policy.approval = "required"                    # the demo is about asking for approval
    hub = StampedHub()
    return Orchestrator(cfg, Registry(cfg), Scheduler(cfg), LockTable(), hub), hub


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--scenarios", default=str(Path(__file__).with_name("dialogues.json")))
    ap.add_argument("--only", default="")
    ap.add_argument("--out-dir", default=str(Path(__file__).with_name("results")))
    a = ap.parse_args()
    scenarios = json.load(open(a.scenarios))
    if a.only:
        scenarios = [s for s in scenarios if s["name"] in a.only.split(",")]
    Path(a.out_dir).mkdir(parents=True, exist_ok=True)
    for sc in scenarios:
        print("PLAY", sc["name"], flush=True)
        orch, hub = build(a.config)
        rec = await play(orch, hub, sc)
        await orch.close()
        json.dump(rec, open(Path(a.out_dir) / f"dialogue_{sc['name']}.json", "w"), indent=1, ensure_ascii=False)
        print(sc["name"], rec["ended"], [(r["who"], r["kind"]) for r in rec["timeline"]], flush=True)


if __name__ == "__main__":
    asyncio.run(main())
