"""preflight: before the manager starts, say which declared robots do not answer yet. It only warns; the exit code is always 0."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Optional

import httpx

from .config import ConfigError, FleetConfig, load


def probe(url: str, timeout: float = 2.0) -> Optional[str]:
    """None when something answers an HTTP GET at `url` (any status counts); else a short reason."""
    try:
        httpx.get(url, timeout=timeout)                  # the answer itself does not matter, only that a server is there
    except httpx.HTTPError as e:
        return type(e).__name__                          # e.g. ConnectError, ConnectTimeout
    except Exception as e:                               # a malformed url must not stop the manager from starting
        return f"{type(e).__name__}: {e}"
    return None


def warnings_for(cfg: FleetConfig, timeout: float = 2.0) -> list[str]:
    """One warning line per robot that does not answer, with the robot's own `start_hint` when it declared one."""
    with ThreadPoolExecutor(max_workers=max(1, len(cfg.robots))) as pool:         # robots are probed in parallel: one slow robot costs one timeout
        reasons = list(pool.map(lambda r: probe(r.url, timeout), cfg.robots))
    lines = []
    for robot, reason in zip(cfg.robots, reasons):
        if reason is None:
            continue
        hint = f" | start: {robot.start_hint}" if robot.start_hint else ""
        lines.append(f"WARNING robot '{robot.id}' does not answer at {robot.url} ({reason}){hint}")
    return lines


def run(config_path, timeout: float = 2.0) -> int:
    """Print the warnings for the robots of this config; always return 0 (the manager starts anyway: a robot may come up later)."""
    try:
        cfg = load(config_path)
    except ConfigError as e:
        print(f"preflight: cannot read the config, no check done: {e}")
        return 0
    found = warnings_for(cfg, timeout)
    for line in found:
        print(line)
    if not found:
        print(f"preflight: all {len(cfg.robots)} robots answer")
    return 0
