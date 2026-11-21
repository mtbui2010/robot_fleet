"""Run the 10 symbolic cases through the fleet manager (in process) against the symbolic home robots; one JSON per case.

usage: python demos/run_symbolic.py --config demos/fleet.symbolic.yaml --tag two [--only c01,c02] [--out-dir demos/results_symbolic]
Cases: demos/tasks_symbolic.json. A case is either
  {"id", "kind", "text"}                      the person requests, waits for the read-back, approves after 2 s   -> cases 1-7
  {"id", "kind", "scenario": "<name>"}        a scripted person from demos/dialogues_symbolic.json     -> cases 8-10 (approval required)
Before every case the symbolic worlds of the robots in the config are reset (POST /agent/sim_command/send {"cmd":"reset"}), so every case starts
from the same world. After a case the world's own truth (`state` of the same command) is read and each `on` goal's object is checked at its
target: success is what the symbolic world reports, next to the robot's own claim (`outcome`).
Output: <out-dir>/<tag>/task_<NN>.json (NN from the case id); every case is played by the dialogue driver (approval required)
  with a `trace` of the robots' own run events (step_start / step_done / plan / world ...) on the same t_s clock as the `timeline`.
Output: <out-dir>/<tag>/<id>.json (old name) (see symbolic_setup.md). start_epoch = wall-clock time of t_s = 0 of the case (absolute, to cut a video).
"""
import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

import httpx
import yaml

sys.path.insert(0, str(Path(__file__).parent))
import dialogue as D  # noqa: E402  (the scripted-person driver: Player, play, timeline)
from robot_fleet.config import load  # noqa: E402
from robot_fleet.locks import LockTable  # noqa: E402
from robot_fleet.orchestrator import Orchestrator  # noqa: E402
from robot_fleet.registry import Registry  # noqa: E402
from robot_fleet.scheduler import Scheduler  # noqa: E402

HERE = Path(__file__).parent


class Hub(D.StampedHub):
    """The stamped hub with the epoch (wall clock of t_s = 0)."""

    def __init__(self) -> None:
        super().__init__()
        self.epoch = time.time()


def sim(url: str, cmd: str, **kw) -> dict:
    r = httpx.post(url.rstrip("/") + "/agent/sim_command/send", json={"cmd": cmd, **kw}, timeout=30)
    r.raise_for_status()
    return r.json()


def reset_worlds(cfg) -> dict:
    out = {}
    for r in cfg.robots:
        belief_before = httpx.get(r.url.rstrip("/") + "/agent/world", timeout=10).json()
        res = sim(r.url, "reset")
        # the sim reset does not clear the robot_agent's own belief (arrived / found / holding ...): it leaked from one case into the next
        # (a robot that still "found" the glasses did not ask where they were). PUT /agent/world sets the belief back to the dock.
        httpx.put(r.url.rstrip("/") + "/agent/world", json={"arrived": "dock@living", "found": None, "holding": None, "opened": [], "on": []}, timeout=10).raise_for_status()
        st = sim(r.url, "state")
        out[r.id] = {"reset_ok": res.get("ok"), "belief_before_reset": {k: belief_before.get(k) for k in ("arrived", "found", "holding", "opened", "on")}, "profile": st.get("profile"), "seed": st.get("seed"), "world": st.get("world"),
                     "objects_before": {o["body"]: o["at"] for o in st.get("objects", [])}}
    return out


def find_object(words: str, objects: list) -> list:
    """Object ids the goal's object words name: the id itself, else the class (all its words), narrowed by a colour word when several match."""
    w = words.lower().replace("_", " ").split()
    exact = [o["body"] for o in objects if o["body"].lower() == words.lower()]
    if exact:
        return exact
    by_cls = [o for o in objects if o.get("cls") and all(t in w for t in str(o["cls"]).replace("_", " ").split())]
    if len(by_cls) > 1:
        by_cls = [o for o in by_cls if o.get("color") and o["color"] in w] or by_cls
    return [o["body"] for o in by_cls]


def chain_final(checks: list) -> list:
    """Goals that move the same object on the same robot are a chain: only the LAST one's target is checkable at the end (the earlier targets
    were left on purpose). The earlier ones get world_check None."""
    last = {}
    for i, c in enumerate(checks):
        if c.get("object_id"):
            last[(c["robot"], c["object_id"])] = i
    for i, c in enumerate(checks):
        if c.get("object_id") and last[(c["robot"], c["object_id"])] != i:
            c["world_check"], c["why"] = None, "intermediate goal of a chain: only the last target is checked in the final world"
    return checks


def truth_of(cfg, plan_view) -> dict:
    """The world's own view after the case, per robot, and a check of each `on` goal on the robot that ran it."""
    urls = {r.id: r.url for r in cfg.robots}
    worlds = {rid: sim(u, "state") for rid, u in urls.items()}
    after = {rid: {o["body"]: o["at"] for o in w.get("objects", [])} for rid, w in worlds.items()}
    checks = []
    for g in plan_view["goals"]:
        goal, rid = g["goal"], g["robot"]
        if g["state"] != "done" and not g["outcome"]:
            checks.append({"goal_id": g["goal_id"], "robot_claim": g["state"], "world_check": None, "why": "goal did not run"})
            continue
        if goal.get("type") not in ("on", "in") or rid not in worlds:
            checks.append({"goal_id": g["goal_id"], "robot_claim": g["state"], "world_check": None, "why": f"no object check for type {goal.get('type')}"})
            continue
        ids = find_object(goal.get("object", ""), worlds[rid].get("objects", []))
        if len(ids) > 1:                      # the request named a class with several instances (two glasses): ok when one of them is at the target
            ats = {i: after[rid].get(i) for i in ids}
            checks.append({"goal_id": g["goal_id"], "robot": rid, "robot_claim": g["state"], "object_ids": ids, "at": ats, "expected": goal.get("to"),
                           "world_check": goal.get("to") in ats.values(), "why": f"object {goal.get('object')!r} matches {ids}: one of them at the target counts"})
            continue
        if len(ids) != 1:
            checks.append({"goal_id": g["goal_id"], "robot_claim": g["state"], "world_check": None, "why": f"object {goal.get('object')!r} matches {ids}"})
            continue
        at = after[rid].get(ids[0])
        checks.append({"goal_id": g["goal_id"], "robot": rid, "robot_claim": g["state"], "object_id": ids[0], "at": at, "expected": goal.get("to"),
                       "world_check": at == goal.get("to")})
    return {"objects_after": after, "checks": chain_final(checks)}


def goal_times(hub, epoch) -> dict:
    """First `running` and first terminal state of each (plan, goal) from the stamped events: absolute epoch seconds."""
    seen = {}
    for t, e in zip(hub.stamps, hub.events):
        if e.get("event") != "goal_state":
            continue
        s = seen.setdefault((e["plan_id"], e["goal_id"]), {})
        if e["state"] == "running" and "start_epoch" not in s:
            s["start_epoch"], s["start_t_s"] = round(epoch + t, 3), t
        if e["state"] in ("done", "failed", "canceled") and "end_epoch" not in s:
            s["end_epoch"], s["end_t_s"], s["end_state"] = round(epoch + t, 3), t, e["state"]
    return {f"{p}/{g}": v for (p, g), v in seen.items()}


SYM_HOUSES = Path("/media/keti/workdir/remote_dir/symbolic_robot/symbolic_robot/domains/home/houses")
_WORLD_KEYS = ("arrived", "holding", "found", "opened", "on")
_TRACE_EVENTS = {"step_start", "step_done", "plan", "world", "recover", "replan", "goal_check", "goal_change", "clarify", "step_verify", "health", "done", "task_start", "reconcile"}


_STEPS: dict = {}     # (robot, step index) -> (skill, args, action) of the last step_start: the robot's step_done does not repeat them


def reduce_event(ev: dict, robot: str, t_s: float) -> dict | None:
    """One robot event reduced for a drawing: {t_s, robot, event, skill, args, status, world}; images and big blobs dropped."""
    name = ev.get("event")
    if name not in _TRACE_EVENTS:
        return None
    w = ev.get("world")
    out = {"t_s": round(t_s, 3), "robot": robot, "event": name}
    if name == "step_start":
        out.update(skill=ev.get("skill"), action=ev.get("action"), args=ev.get("object"), index=ev.get("index"))
        _STEPS[(robot, ev.get("index"))] = (ev.get("skill"), ev.get("object"), ev.get("action"))
    elif name == "step_done":
        out.update(skill=ev.get("skill"), status=ev.get("status"), reason=ev.get("reason"), index=ev.get("index"))
        st = _STEPS.get((robot, ev.get("index")))
        if st:
            out["skill"], out["args"], out["action"] = out["skill"] or st[0], st[1], st[2]
    elif name == "plan":
        out["steps"] = ev.get("steps")
    elif name == "done":
        out.update(status=ev.get("status"), code=ev.get("code"), msg=str(ev.get("msg") or "")[:200])
    elif name in ("recover", "replan", "goal_check", "goal_change", "clarify"):
        out["detail"] = {k: v for k, v in ev.items() if k not in ("event", "run_id", "world") and len(str(v)) < 300}
    if isinstance(w, dict):
        out["world"] = {k: w.get(k) for k in _WORLD_KEYS}
    return out


def tap_spokes(orch, hub, trace: list) -> None:
    """Wrap each spoke's run_goal and understand so every robot event is also reduced into `trace` (the manager is not changed)."""
    for rid, sp in orch.registry.spokes.items():
        for meth in ("run_goal", "understand"):
            inner = getattr(sp, meth)

            def make(inner=inner, rid=rid, meth=meth, sp=sp):
                async def gen(*a, **k):
                    async for ev in inner(*a, **k):
                        row = reduce_event(ev, rid, hub.clock() - hub.t0)
                        if row:
                            row["via"] = meth
                            if meth == "run_goal" and a:
                                row["goal_text"] = a[0].as_dict() if hasattr(a[0], "as_dict") else None
                                row["goal_text"] = " ".join(str(row["goal_text"].get(x)) for x in ("type", "object", "from", "to") if row["goal_text"] and row["goal_text"].get(x)) if row["goal_text"] else None
                            trace.append(row)
                        yield ev
                return gen
            setattr(sp, meth, make())


def layout(cfg) -> dict:
    """The declared place list of each robot (GET /robot/manifest) and the house layout (rooms, doors, place coordinates) of its world, read
    from the domain's declared house file."""
    out = {}
    for r in cfg.robots:
        man = httpx.get(r.url.rstrip("/") + "/robot/manifest", timeout=10).json()
        world = sim(r.url, "state").get("world")
        house = {}
        p = SYM_HOUSES / f"{world}.yaml"
        if p.exists():
            h = yaml.safe_load(p.read_text())
            house = {"source": str(p), "rooms": {k: {"rect": v.get("rect"), "name": (v.get("name") or {}).get("en")} for k, v in h.get("rooms", {}).items()},
                     "doors": h.get("doors"), "robot": h.get("robot"),
                     "places": {k: {"pos": v.get("pos"), "room": v.get("room"), "kind": v.get("kind"), "name": (v.get("name") or {}).get("en")}
                                for k, v in h.get("places", {}).items()},
                     "note": "coordinates in metres, pos = the robot's approach pose (declared in the house file)"}
        out[r.id] = {"url": r.url, "world": world, "env_places": man.get("places"), "site": man.get("site"), "house": house}
    return out


def c_name(case):
    return case.get('scenario') or case['id']


def build(cfg_path: str, approval: str):
    cfg = load(cfg_path)
    cfg.policy.approval = approval
    hub = Hub()
    return cfg, Orchestrator(cfg, Registry(cfg), Scheduler(cfg), LockTable(), hub), hub


async def run_case(cfg_path: str, case: dict, scenarios: dict, timeout: float) -> dict:
    sc = scenarios[case["scenario"]] if "scenario" in case else {
        "name": case["id"], "description": case["kind"], "end_timeout_s": timeout,
        "turns": [{"do": "request", "say": case["text"]},
                  {"wait": "awaiting_approval", "timeout_s": 240, "delay_s": 2.0, "do": "approve", "say": "Yes, go ahead.",
                   "optional": bool(case.get("expect_refusal"))}]}
    approval = "required"
    cfg0 = load(cfg_path)
    worlds = reset_worlds(cfg0)
    cfg, orch, hub = build(cfg_path, approval)
    trace: list = []
    tap_spokes(orch, hub, trace)
    places = layout(cfg)
    t_wall0 = time.monotonic()
    rec = await D.play(orch, hub, {**sc, "end_timeout_s": min(float(sc.get("end_timeout_s", timeout)), timeout)})
    wall = round(time.monotonic() - t_wall0, 1)
    plans = rec["plans"]
    truth = truth_of(cfg, plans[-1]) if plans else {}
    times = goal_times(hub, hub.epoch)
    # the symbolic world's own call log (skill, args, ok, code, simulated time and duration, wall time): the movement as the world saw it
    sim_log = {r.id: [{k: v for k, v in e.items() if k != "truth"} for e in sim(r.url, "truth", last=500).get("log", [])] for r in cfg.robots}
    await orch.close()
    last = plans[-1] if plans else {"state": "none", "goals": []}
    for g in last["goals"]:
        g.update(times.get(f"{last['plan_id']}/{g['goal_id']}", {}))
    return {"id": case["id"], "kind": case["kind"], "text": case.get("text") or sc.get("description", ""), "scenario": case.get("scenario"),
            "tag": None, "start_epoch": hub.epoch, "start_iso": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(hub.epoch)),
            "wall_s": wall, "ended": rec["ended"], "plan_state": last["state"], "plans": plans, "warnings": last.get("warnings", []),
            "questions": last.get("questions", []), "goal_times": times, "world_at_start": worlds, "truth": truth,
            "timeline": rec["timeline"], "states": rec["states"], "trace": trace, "sim_log": sim_log, "world_init": worlds, "places": places,
            "name": c_name(case), "description": sc.get("description", ""),
            "robots_used": sorted({g["robot"] for g in last["goals"] if g.get("robot") and g["state"] in ("done", "failed", "running", "canceled") and g.get("start_epoch")})}


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--tag", required=True, help="two | one: the sub-folder of the output")
    ap.add_argument("--cases", default=str(HERE / "tasks_symbolic.json"))
    ap.add_argument("--scenarios", default=str(HERE / "dialogues_symbolic.json"))
    ap.add_argument("--only", default="")
    ap.add_argument("--out-dir", default=str(HERE / "results_symbolic"))
    ap.add_argument("--timeout", type=float, default=600)
    a = ap.parse_args()
    cases = json.load(open(a.cases))
    if a.only:
        cases = [c for c in cases if c["id"] in a.only.split(",")]
    scenarios = {s["name"]: s for s in json.load(open(a.scenarios))}
    out = Path(a.out_dir) / a.tag
    out.mkdir(parents=True, exist_ok=True)
    for c in cases:
        print("RUN", a.tag, c["id"], c["kind"], flush=True)
        r = await run_case(a.config, c, scenarios, a.timeout)
        r["tag"], r["config"] = a.tag, a.config
        json.dump(r, open(out / f"task_{int(c['id'][1:]):02d}.json", "w"), indent=1, ensure_ascii=False)
        print(c["id"], r["plan_state"], r["ended"], r["wall_s"], "s", [(g["goal_id"], g["robot"], g["state"]) for g in (r["plans"][-1]["goals"] if r["plans"] else [])],
              [x.get("world_check") for x in r["truth"].get("checks", [])], flush=True)


if __name__ == "__main__":
    asyncio.run(main())
