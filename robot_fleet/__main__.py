"""`python -m robot_fleet serve --config fleet.yaml --host 127.0.0.1 --port 8100`."""

from __future__ import annotations

import argparse


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="robot_fleet")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sv = sub.add_parser("serve", help="run the fleet manager API")
    sv.add_argument("--config", required=True)
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8100)
    args = ap.parse_args(argv)

    import uvicorn

    from .api import create_app
    from .config import load
    from .events import EventHub
    from .locks import LockTable
    from .orchestrator import Orchestrator
    from .registry import Registry
    from .scheduler import Scheduler

    cfg = load(args.config)
    orch = Orchestrator(cfg, Registry(cfg), Scheduler(cfg), LockTable(), EventHub())
    uvicorn.run(create_app(orch, args.config), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
