"""The narrator: turns manager events into `say` events, the fleet's one voice (docs/dialogue.md).

What: for each manager event (plan_state, question, approved, goal_state, stop...) it may return `say` events
      `{"event":"say","speaker":"fleet"|<robot id>,"text","plan_id","kind","lang"}` made by voice.py.
Why: one voice for the room. A robot's own `say` lines are NOT forwarded unless policy.robot_voice is
     `failures` (only its failures) or `all`; a forwarded line always names its robot. Default `off`.
How to switch off: policy.fleet_voice=false (no `say` events at all); policy.robot_voice=off (the default).
"""

from __future__ import annotations

from typing import Any, Callable, Optional

from . import choice_voice, voice

PlanView = Callable[[str], Optional[dict]]        # plan_id -> plan view + "lang", or None
_OK_END = ("success", "understood", "planned")
_GOAL_KINDS = {"running": "goal_started", "done": "goal_done", "failed": "goal_failed"}


def _counts(goals: list) -> dict:
    """How the goals of a plan ended: finished, failed, stopped (canceled while running: has an outcome), not started."""
    st = [(g.get("state"), g.get("outcome")) for g in goals]
    stopped = sum(1 for s, o in st if s == "canceled" and o)
    done, failed = sum(1 for s, _ in st if s == "done"), sum(1 for s, _ in st if s == "failed")
    return {"n": len(st), "done": done, "failed": failed, "stopped": stopped, "not_started": len(st) - done - failed - stopped}


def _why(warnings: list) -> str:
    """The reasons of a refusal as one short text: each distinct warning once, cut at the END of the text (a cut at the start loses the cause
    and starts mid-word)."""
    seen: list = []
    for w in warnings:
        if w not in seen:
            seen.append(w)
    text = " ".join(seen)
    return text if len(text) <= 200 else text[:197].rstrip() + "..."


class Narrator:
    def __init__(self, cfg, plan: PlanView, cands: Callable[[str], dict[str, list[str]]]) -> None:
        self.cfg = cfg
        self._plan = plan
        self._cands = cands                         # plan_id -> goal_id -> feasible robots
        self._seen: set[tuple] = set()

    # ---------------------------------------------------------------- helpers
    def _say(self, speaker: str, kind: str, text: str, plan_id: Optional[str], lang: str) -> list[dict]:
        if not text:
            return []
        return [{"event": "say", "speaker": speaker, "text": text, "plan_id": plan_id, "kind": kind, "lang": lang}]

    def _once(self, *key: Any) -> bool:
        if key in self._seen:
            return False
        self._seen.add(key)
        return True

    def _fleet(self, ev: dict, kind: str, view: Optional[dict] = None, **kw: Any) -> list[dict]:
        pid = ev.get("plan_id")
        view = view or (self._plan(pid) if pid else None) or {}
        lang = view.get("lang", "en")
        return self._say("fleet", kind, voice.say(kind, lang, **kw), pid, lang)

    # ---------------------------------------------------------------- events
    def on_event(self, ev: dict) -> list[dict]:
        """`say` events for one manager event ([] when the fleet has nothing to say or the voice is off)."""
        if not getattr(self.cfg.policy, "fleet_voice", True):
            return []
        fn = getattr(self, "_on_" + str(ev.get("event")), None)
        return fn(ev) if fn else []

    def _on_plan_state(self, ev: dict) -> list[dict]:
        view = self._plan(ev["plan_id"]) or {}
        st = ev.get("state")
        if st == "understanding" and self._once("req", ev["plan_id"]):
            return self._fleet(ev, "request", view, text=view.get("text", "").strip().rstrip(".!?"))
        if st == "awaiting_approval":
            return self._readback(ev, view)
        if st == "refused":
            return self._fleet(ev, "refused", view, why=_why(view.get("warnings") or []))
        if st in ("done", "failed"):
            goals = view.get("goals") or []
            done = sum(1 for g in goals if g.get("state") == "done")
            kind = "plan_done" if st == "done" else "plan_failed"
            return self._fleet(ev, kind, view, n=len(goals), done=done, failed=sum(1 for g in goals if g.get("state") == "failed"))
        if st == "stopped":
            c = _counts(view.get("goals") or [])
            return self._fleet(ev, "plan_stopped", view, **c) if c["done"] + c["failed"] + c["stopped"] else []   # a dropped plan: "rejected" says it
        return []

    def _readback(self, ev: dict, view: dict) -> list[dict]:
        real = {r.id: r.real for r in self.cfg.robots}
        text = voice.readback(view.get("goals") or [], self._cands(ev["plan_id"]), real, view.get("lang", "en"))
        return self._say("fleet", "readback", text, ev["plan_id"], view.get("lang", "en"))

    def _on_question(self, ev: dict) -> list[dict]:
        return self._fleet(ev, "question", robot=ev.get("robot"), text=ev.get("text", ""))

    def _on_answer(self, ev: dict) -> list[dict]:
        if not ev.get("robot"):
            return []
        return self._fleet(ev, "answer_relayed" if ev.get("relayed") else "answer_dropped", robot=ev["robot"])

    def _on_approved(self, ev: dict) -> list[dict]:
        auto = ev.get("operator") == "auto"
        return self._fleet(ev, "approved_auto" if auto else "approved", operator=ev.get("operator"))

    def _on_rejected(self, ev: dict) -> list[dict]:
        return self._fleet(ev, "rejected", plan_id=ev.get("plan_id"))

    def _on_goal_state(self, ev: dict) -> list[dict]:
        st = ev.get("state")
        kind = _GOAL_KINDS.get(st) or ("goal_stopped" if st == "canceled" and ev.get("outcome") else None)
        if kind is None or not self._once("goal", ev["plan_id"], ev["goal_id"], ev["state"]):
            return []
        view = self._plan(ev["plan_id"]) or {}
        goal = next((g["goal"] for g in view.get("goals") or [] if g["goal_id"] == ev["goal_id"]), {})
        out = self._fleet(ev, kind, view, robot=ev.get("robot"), goal=voice.goal_phrase(goal, view.get("lang", "en")),
                          why=voice.failure_reason(ev.get("outcome")))
        out += self._holding_line(ev, view) if st == "failed" else []
        return out + (self._choice_lines(ev, view, goal) if st == "running" else [])

    def _choice_lines(self, ev: dict, view: dict, goal: dict) -> list[dict]:
        """Why this robot (measured estimate, or a failing robot avoided): said once per plan, robot and kind."""
        kind, k = str(goal.get("type") or ""), getattr(self.cfg.policy, "health_k", 2)
        out: list[dict] = []
        for say_kind, fields in choice_voice.lines(ev.get("choice"), ev.get("robot"), kind, k):
            if say_kind == "robot_unreliable" and not self._once("unreliable", ev["plan_id"], fields["robot"], kind):
                continue
            out += self._fleet(ev, say_kind, view, **fields)
        return out

    def _holding_line(self, ev: dict, view: dict) -> list[dict]:
        """Once per robot and object: a failed goal left the robot holding something (the manager gives new work elsewhere first)."""
        held, robot = (ev.get("outcome") or {}).get("holding"), ev.get("robot")
        if not held or not self._once("holding", ev["plan_id"], robot, held):
            return []
        kind = "robot_holding" if len(self.cfg.robots) > 1 else "robot_holding_alone"
        return self._fleet(ev, kind, view, robot=robot, object=held)

    def _on_stop(self, ev: dict) -> list[dict]:
        out = self._fleet(ev, "stop")
        moved = [r["robot"] for r in ev.get("results") or [] if r.get("cancelled")]
        if moved:
            out += self._fleet(ev, "stop_cancelled", robots=", ".join(moved))
        elif not ev.get("warnings") and not ev.get("planning"):
            out += self._fleet(ev, "stop_idle")                  # a failed cancel is not "nobody was moving": the warnings say it
        if ev.get("planning"):
            out += self._fleet(ev, "stop_planning", robots=", ".join(ev["planning"]))
        for w in ev.get("warnings") or []:
            out += self._fleet(ev, "stop_warning", warning=w)
        return out

    # ---------------------------------------------------------------- robot lines
    def robot_line(self, plan_id: str, robot: str, ev: dict) -> list[dict]:
        """A robot's own event may carry a line (`say` / `speak`). Forwarded only per policy.robot_voice, labelled with the robot."""
        mode = getattr(self.cfg.policy, "robot_voice", "off")
        if mode == "off" or not getattr(self.cfg.policy, "fleet_voice", True):
            return []
        kind, lang = ev.get("event"), (self._plan(plan_id) or {}).get("lang", "en")
        line = str(ev.get("say") or ev.get("speak") or "")
        failed = kind in ("error", "refused") or (kind == "done" and ev.get("status") not in _OK_END)
        if failed:
            why = line or str(ev.get("msg") or ev.get("reason") or "")      # no words from the robot: the fleet's goal_failed line says it
            return self._say(robot, "robot_failure", voice.say("robot_failure", lang, robot=robot, text=why) if why else "", plan_id, lang)
        if mode == "all" and line:
            return self._say(robot, "robot_line", voice.say("robot_line", lang, robot=robot, text=line), plan_id, lang)
        return []
