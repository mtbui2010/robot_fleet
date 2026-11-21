"""Summary table of demos/results_symbolic/{two,one}/task_NN.json -> results_symbolic/summary.md (numbers read from the JSONs only).
usage: python demos/summarize_symbolic.py [--dir demos/results_symbolic]"""
import argparse
import json
from pathlib import Path


def load(d: Path) -> dict:
    return {int(p.stem.split("_")[1]): json.load(open(p)) for p in sorted(d.glob("task_*.json"))}


def counts(r: dict) -> tuple:
    goals = r["plans"][-1]["goals"] if r["plans"] else []
    done = sum(g["state"] == "done" for g in goals)
    failed = sum(g["state"] == "failed" for g in goals)
    canc = sum(g["state"] == "canceled" for g in goals)
    chk = [c["world_check"] for c in r["truth"].get("checks", []) if c.get("world_check") is not None]
    return len(goals), done, failed, canc, sum(chk), len(chk)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(Path(__file__).with_name("results_symbolic")))
    a = ap.parse_args()
    base = Path(a.dir)
    two, one = load(base / "two"), load(base / "one")
    rows = ["| task | kind | plan state | goals (robot claim) done / failed / canceled of n | world check ok / checked | wall s (2 robots) | robots that ran goals | wall s (1 robot) | goals done (1 robot) |",
            "|---|---|---|---|---|---|---|---|---|"]
    for n, r in two.items():
        g, d, f, c, ok, ck = counts(r)
        o = one.get(n)
        o_wall, o_done = ("-", "-")
        if o:
            og = counts(o)
            o_wall, o_done = o["wall_s"], f"{og[1]} of {og[0]} ({o['plan_state']})"
        rows.append(f"| {n:02d} | {r['kind']} | {r['plan_state']} | {d} / {f} / {c} of {g} | {ok} / {ck} | {r['wall_s']} | {','.join(r['robots_used']) or '-'} | {o_wall} | {o_done} |")
    (base / "summary.md").write_text("\n".join(rows) + "\n")
    print("\n".join(rows))


if __name__ == "__main__":
    main()
