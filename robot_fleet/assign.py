"""Which robot gets a READY goal: tiers (holding, failing), then first idle or earliest finish. Pure: data in, decision out.

What: `choose(...)` returns a `Pick` (a robot, or "wait") and its `Choice` (the reason). Tiers first: a robot that still holds
      something is chosen last, then a robot whose last outcomes of this kind all failed (policy.avoid_failing). Inside the best
      tier: `first_idle` (fewest goals, then id) or, with policy.assign=earliest_finish, the smallest measured finish time.
Why: a slow robot given the last goal makes the whole plan late; a robot that keeps failing a kind of goal should get it last.
     Numbers are measured medians (history.py); a robot with no estimate for the kind sends the goal to `first_idle`, never a guess.
How to switch off: policy.assign=first_idle (default) and policy.avoid_failing=false (default): `facts` is None, the old rule.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Mapping, Optional

from .models import Choice

Key = tuple[str, str]                        # (robot, goal kind)


@dataclass(frozen=True)
class Facts:
    """What the scheduler may know at this instant, all passed in (the scheduler has no clock and no IO)."""

    now: float
    est: Mapping[Key, float]                 # (robot, kind) -> median measured seconds (successes only)
    failing: frozenset                       # (robot, kind) whose last K counted outcomes all failed (empty when avoid is off)
    running: Mapping[str, tuple[str, float]]  # robot -> (kind, start epoch) of its running goal
    queued: Mapping[str, float] = field(default_factory=dict)   # robot -> seconds promised to goals that wait for it this round

    def queue_of(self, robot: str) -> float:
        return self.queued.get(robot, 0.0)


@dataclass(frozen=True)
class Rules:
    earliest_finish: bool = False
    wait_margin_s: float = 0.0
    max_wait_s: float = 120.0


@dataclass(frozen=True)
class Pick:
    robot: Optional[str]                     # None: wait (the goal stays READY)
    choice: Choice
    wait_for: Optional[str] = None           # the busy robot a waiting goal is queued behind ...
    wait_s: float = 0.0                      # ... and how long this goal will occupy it (so the next goal sees it busier)


def rules_of(policy) -> Rules:
    return Rules(getattr(policy, "assign", "first_idle") == "earliest_finish", float(getattr(policy, "wait_margin_s", 0.0)),
                 float(getattr(policy, "max_wait_s", 120.0)))


def finish_at(robot: str, kind: str, facts: Facts) -> Optional[float]:
    """The estimated epoch when `robot` would finish a goal of `kind` started after its current work; None: not estimable."""
    own = facts.est.get((robot, kind))
    if own is None:
        return None
    if robot not in facts.running:
        return facts.now + facts.queue_of(robot) + own
    run_kind, since = facts.running[robot]
    cur = facts.est.get((robot, run_kind))
    return None if cur is None else max(facts.now, since + cur) + facts.queue_of(robot) + own


def _secs(x: float) -> str:
    return f"{x:.0f} s"


@dataclass(frozen=True)
class Tiers:
    """The robots left out for failing this kind of goal (policy.avoid_failing), and whether the chosen one is itself failing."""

    avoided: list
    k: int
    kind: str
    last_resort: bool

    def note(self) -> str:
        return f"; avoided {', '.join(self.avoided)}: failed last {self.k} {self.kind}-goals" if self.avoided else ""


def _first_idle(pool: list[str], count: Callable[[str], int], t: Tiers) -> Pick:
    rid = min(pool, key=lambda r: (count(r), r))
    return Pick(rid, Choice(mode="first_idle", why="first idle" + t.note(), avoided=t.avoided, last_resort=t.last_resort))


def choose(kind: str, cands: list[str], busy: list[str], held: Mapping[str, str], count: Callable[[str], int],
           rules: Rules, facts: Optional[Facts], waiting_since: Optional[float], k: int = 2) -> Pick:
    """cands: feasible FREE robots (not empty); busy: feasible robots that are running a goal now; held: robot -> object in hand;
    count: goals already given to a robot (tie-break); waiting_since: when this goal first waited (None: not yet); k: for the text."""
    fail = facts.failing if facts is not None else frozenset()

    def tier(r: str) -> tuple[bool, bool]:
        return (r in held, (r, kind) in fail)

    best = min(tier(r) for r in cands)
    pool = [r for r in cands if tier(r) == best]
    t = Tiers(sorted(r for r in cands if tier(r) > best and tier(r)[1]), k, kind, best[1])
    if facts is None or not rules.earliest_finish:
        return _first_idle(pool, count, t)
    return _earliest(kind, pool, [b for b in busy if tier(b) <= best], count, rules, facts, waiting_since, t)


def _earliest(kind: str, pool: list[str], busy: list[str], count, rules: Rules, facts: Facts,
              waiting_since: Optional[float], t: Tiers) -> Pick:
    fin = {r: finish_at(r, kind, facts) for r in pool + busy}
    if len(fin) < 2 or any(v is None for v in fin.values()):
        return _first_idle(pool, count, t)                     # no estimate somewhere: never guess
    order = sorted(fin, key=lambda r: (fin[r], count(r), r))
    top = order[0]
    idle_best = next(r for r in order if r in pool)
    mine, other = fin[idle_best] - facts.now, fin[top] - facts.now
    if top == idle_best:
        second = next(fin[r] - facts.now for r in order[1:])
        why = f"earliest finish {_secs(mine)} vs {_secs(second)}" + t.note()
        return Pick(idle_best, Choice(mode="earliest_finish", why=why, est_s=mine, other_s=second, avoided=t.avoided,
                                      last_resort=t.last_resort))
    gap = mine - other
    waited = 0.0 if waiting_since is None else facts.now - waiting_since
    if gap > rules.wait_margin_s and waited < rules.max_wait_s:
        return Pick(None, Choice(mode="earliest_finish", why=f"waiting for {top}: it should finish {_secs(gap)} sooner"),
                    wait_for=top, wait_s=facts.est[(top, kind)])
    if gap > rules.wait_margin_s:
        why = f"first idle: waited {_secs(waited)} for {top} (max_wait_s)" + t.note()
        return Pick(idle_best, Choice(mode="waited_out", why=why, avoided=t.avoided, last_resort=t.last_resort))
    why = f"first idle: {top} would finish only {_secs(gap)} sooner (within wait_margin_s)" + t.note()
    return Pick(idle_best, Choice(mode="within_margin", why=why, est_s=mine, other_s=other, avoided=t.avoided,
                                  last_resort=t.last_resort))
