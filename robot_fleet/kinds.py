"""Goal kinds as a robot reports them: what each needs and which of its slots are objects and places (Step S27b).

What: pure functions (data in, decision out) behind the manager's rule "can this robot take a goal of this kind" and "which objects
and places does a goal of this kind touch". Both read what the robot says in ``GET /robot/manifest`` (``goal_kinds``: kind ->
``{feasible, needs, slots, footprint}``, robot_agent ``core/pack/report.py``); a robot that reports no ``goal_kinds`` (a robot_agent
from before the pack schema) is judged by the table in ``compat/needs_v1.json``.
Why: the manager kept its own closed table of kinds (``_NEEDS`` in scheduler.py, ``_CONTAINER_KINDS`` in graph.py); a kind it had never
heard of could not be assigned, and the table had drifted from the robot's own rule (docs/SPEC.md, robot_agent
docs/proposals/generalize_core_design.md "Fleet needs"). The robot says it itself now.
How: ``can_take(info, kind)`` is the feasibility of one robot. ``fleet_kinds(robots)`` collects the footprints the robots report:
the footprint of a kind is FLEET-WIDE (the manager computes it before it chooses a robot), so when every robot that reports a
kind reports the same one it is used; two robots that report different ones are a CONFLICT (``conflict_lines`` says it in words);
a kind nobody reports keeps the rule of ``compat/needs_v1.json`` (``open`` and ``close`` count their object as a place, every
other kind: object = the ``object`` slot, places = ``from`` and ``to``). ``keys(goal, names)`` reads the values of the named slots.
Off: with no robot that reports ``goal_kinds`` nothing here changes a decision: the answers equal the old tables (tests/test_manifest_needs.py).
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

COMPAT = Path(__file__).with_name("compat") / "needs_v1.json"


@lru_cache(maxsize=1)
def _compat() -> dict:
    """The labelled table of the robots that report no goal kinds (read once)."""
    return json.loads(COMPAT.read_text(encoding="utf-8"))


def needs_v1() -> dict[str, list[frozenset]]:
    """goal kind -> alternatives; each alternative is the set of plan actions all required (the old ``_NEEDS``)."""
    return {k: [frozenset(alt) for alt in alts] for k, alts in _compat()["needs"].items()}


def _names(spec: Any, side: str) -> tuple:
    """The slot names of one side of a footprint, sorted, no duplicates; () when ``spec`` is not a mapping or has no such list."""
    value = spec.get(side) if isinstance(spec, Mapping) else None
    return tuple(sorted({v for v in value if isinstance(v, str) and v})) if isinstance(value, (list, tuple)) else ()


def _spec(spec: Any) -> dict:
    return {"objects": list(_names(spec, "objects")), "places": list(_names(spec, "places"))}


def default_spec() -> dict:
    """The footprint of a kind nobody reports and the compat table does not name."""
    return _spec(_compat()["footprint_default"])


def compat_spec(kind: str) -> dict:
    """The footprint a kind has under the old rule: the compat table's entry, else the default."""
    table = _compat().get("footprint", {})
    return _spec(table[kind]) if kind in table else default_spec()


def can_take(info: Any, kind: str) -> bool:
    """May this robot be given a goal of ``kind``? A robot that reports goal kinds answers for itself (the kind is there and
    ``feasible`` is true); a robot that reports none is judged by one alternative of the compat table inside its plan actions."""
    reported = getattr(info, "goal_kinds", None)
    if reported:
        row = reported.get(kind)
        return isinstance(row, Mapping) and row.get("feasible") is True
    alts = needs_v1().get(kind)
    if alts is None:
        return False                                    # a kind the table does not know and the robot does not report
    have = set(info.plan_actions)
    return any(alt <= have for alt in alts)


def _reports(robots: Mapping[str, Any]) -> dict[str, dict[str, dict]]:
    """kind -> robot id -> the footprint that robot reports for it (robots that report none for a kind are left out)."""
    out: dict[str, dict[str, dict]] = {}
    for rid in sorted(robots):
        for kind, row in (getattr(robots[rid], "goal_kinds", None) or {}).items():
            if isinstance(row, Mapping) and isinstance(row.get("footprint"), Mapping):
                out.setdefault(str(kind), {})[rid] = _spec(row["footprint"])
    return out


def fleet_kinds(robots: Mapping[str, Any]) -> tuple[dict[str, dict], dict[str, dict[str, dict]]]:
    """(specs, conflicts): the fleet-wide footprint of every kind the robots report, and the kinds on which they disagree
    (kind -> robot id -> its footprint; such a kind is in ``conflicts`` only, never in ``specs``)."""
    specs: dict[str, dict] = {}
    conflicts: dict[str, dict[str, dict]] = {}
    for kind, by_robot in _reports(robots).items():
        distinct = {json.dumps(s, sort_keys=True) for s in by_robot.values()}
        if len(distinct) == 1:
            specs[kind] = next(iter(by_robot.values()))
        else:
            conflicts[kind] = by_robot
    return specs, conflicts


def conflict_lines(conflicts: Mapping[str, Mapping[str, dict]]) -> list[str]:
    """One sentence per conflicting kind, naming the robots and what each reports (for the manager's log)."""
    return [f"goal kind '{kind}': robots report different footprints: "
            + "; ".join(f"{rid} objects={s['objects']} places={s['places']}" for rid, s in sorted(by_robot.items()))
            for kind, by_robot in sorted(conflicts.items())]


def spec_for(kind: str, fleet_specs: "Mapping[str, dict] | None") -> dict:
    """The footprint of ``kind``: the fleet-wide report if there is one, else the old rule."""
    if fleet_specs and kind in fleet_specs:
        return fleet_specs[kind]
    return compat_spec(kind)


def keys(goal: Any, names: "list[str] | tuple") -> list[str]:
    """The non-empty string values of the goal's slots named by ``names`` (``from`` is the goal's ``from_``)."""
    d = goal.as_dict()
    return [v for v in (d.get(n) for n in names) if isinstance(v, str) and v]


__all__ = ["COMPAT", "needs_v1", "default_spec", "compat_spec", "can_take", "fleet_kinds", "conflict_lines", "spec_for", "keys"]
