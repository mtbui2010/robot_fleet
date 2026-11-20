"""Registry: one spoke per robot and the manifests collected from them (docs/SPEC.md section 9)."""

from __future__ import annotations

import asyncio
from typing import Optional

from .config import FleetConfig
from .models import RobotInfo
from .ports import Spoke
from .spoke import HttpSpoke


class Registry:
    def __init__(self, cfg: FleetConfig, spokes: Optional[dict[str, Spoke]] = None):
        self.cfg = cfg
        self.spokes: dict[str, Spoke] = spokes if spokes is not None else {
            r.id: HttpSpoke(r.id, r.url) for r in cfg.robots}
        self.infos: dict[str, RobotInfo] = {}
        self.lost: set[str] = set()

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
