"""Registry: one spoke per robot and the manifests collected from them (docs/SPEC.md section 9)."""

from __future__ import annotations

import asyncio
from typing import Callable, Optional

from .config import FleetConfig
from .models import RobotInfo
from .ports import Spoke
from .spoke import HttpSpoke


class Registry:
    def __init__(self, cfg: FleetConfig, spokes: Optional[dict[str, Spoke]] = None,
                 make_spoke: Optional[Callable[[str, str], Spoke]] = None):
        self.cfg = cfg
        self._make: Callable[[str, str], Spoke] = make_spoke or self._http_spoke     # (robot id, url) -> spoke
        self.spokes: dict[str, Spoke] = spokes if spokes is not None else {
            r.id: self._make(r.id, r.url) for r in cfg.robots}
        self._urls = {r.id: r.url for r in cfg.robots}
        self.infos: dict[str, RobotInfo] = {}
        self.lost: set[str] = set()

    def _http_spoke(self, robot_id: str, url: str) -> Spoke:
        return HttpSpoke(robot_id, url, relay_run_questions=bool(getattr(self.cfg.policy, "relay_run_questions", False)))

    async def refresh(self) -> dict[str, RobotInfo]:
        """Manifest of every robot; an unreachable robot is omitted and listed in `.lost`."""
        ids = [r.id for r in self.cfg.robots if r.id in self.spokes]
        results = await asyncio.gather(*(self.spokes[i].manifest() for i in ids), return_exceptions=True)
        infos: dict[str, RobotInfo] = {}
        lost: set[str] = set()
        real = {r.id: r.real for r in self.cfg.robots}
        for rid, res in zip(ids, results):
            if isinstance(res, BaseException):
                lost.add(rid)
            else:
                # the declared `real` wins over anything the robot says
                infos[rid] = res.model_copy(update={"id": rid, "real": real[rid]})
        self.infos, self.lost = infos, lost
        return dict(infos)

    def sync(self) -> None:
        """After the live cfg changed (a robot added, its url edited, or removed): build, replace or drop spokes."""
        want = {r.id: r.url for r in self.cfg.robots}
        for rid in [i for i in self._urls if i not in want]:
            del self._urls[rid]
            self.spokes.pop(rid, None)
            self.infos.pop(rid, None)
            self.lost.discard(rid)
        for rid, url in want.items():
            if self._urls.get(rid) != url:
                self._urls[rid] = url
                self.spokes[rid] = self._make(rid, url)
                self.lost.discard(rid)
