"""What the fleet says about WHY a robot got a goal (only when the choice used measured numbers). Pure: choice in, lines out.

What: `lines(choice, robot, kind, k)` -> [(say kind, fields)]: `goal_chosen` ("Robot b takes it: it should finish first (about
      60 s)") for an earliest-finish choice, `robot_unreliable` for a robot that failed its last k goals of this kind.
Why: the person hears why the work went where it went; default-policy choices (first idle) say nothing, as before.
How to switch off: policy.fleet_voice=false (no `say` events), or policy.assign=first_idle and policy.avoid_failing=false.
     The wording is voice_packs/<lang>.json (keys goal_chosen, robot_unreliable); a missing key says nothing.
"""

from __future__ import annotations

from typing import Optional


def lines(choice: Optional[dict], robot: Optional[str], kind: str, k: int) -> list[tuple[str, dict]]:
    c = choice or {}
    out: list[tuple[str, dict]] = []
    if c.get("mode") == "earliest_finish" and c.get("est_s") is not None:
        out.append(("goal_chosen", {"robot": robot, "secs": f"{c['est_s']:.0f}"}))
    failing = list(c.get("avoided") or []) + ([robot] if c.get("last_resort") and robot else [])
    out += [("robot_unreliable", {"robot": r, "k": k, "type": kind}) for r in failing]
    return out
