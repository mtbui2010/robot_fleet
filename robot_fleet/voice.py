"""The fleet's one voice: plain sentences from manager facts. Pure: templates in, text out; no LLM, no IO.

What: `say(kind, lang, **kw)` fills a template; `goal_phrase` and `readback` build the longer sentences.
Why: one voice (the fleet) speaks for the whole fleet, so two robots never talk over each other in one room.
How to switch off: policy.fleet_voice=false (narrator.py publishes nothing). The wording is data, not code:
     robot_fleet/voice_packs/<lang>.json (source-labelled); a language without a pack speaks English, a missing key speaks nothing.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from .readback import waves

_PACKS = Path(__file__).with_name("voice_packs")
_EXTRA: dict[str, dict] = {}                        # packs registered at run time (tests, a site pack)


def register_pack(lang: str, pack: dict) -> None:
    """Add or replace a language pack in memory (same shape as voice_packs/en.json; missing keys fall back to English)."""
    _EXTRA[lang.lower()] = pack
    load_pack.cache_clear()


@lru_cache(maxsize=None)
def load_pack(lang: str) -> dict:
    """The pack of `lang` (its first two letters count: 'ko-KR' -> 'ko') laid over the English one."""
    def read(code: str) -> dict:
        if code in _EXTRA:
            return _EXTRA[code]
        f = _PACKS / f"{code}.json"
        return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
    base = read("en")
    code = (lang or "en").lower()[:2]
    over = read(code) if code != "en" else {}
    return {sec: {**base.get(sec, {}), **over.get(sec, {})} for sec in {*base, *over} if sec != "source"}


def _fill(tpl: str, **kw: Any) -> str:
    try:
        text = tpl.format(**{k: ("" if v is None else v) for k, v in kw.items()})
    except (KeyError, IndexError, ValueError):
        return ""
    return re.sub(r"\s+([,.:;!?])", r"\1", re.sub(r"\s{2,}", " ", text)).strip()


def say(kind: str, lang: str = "en", **kw: Any) -> str:
    """One sentence of kind `kind` ('' when the pack has no such template or a field is missing)."""
    return _fill(load_pack(lang).get("say", {}).get(kind, ""), **kw)


def place_name(key: str, lang: str = "en") -> str:
    """An ENV key 'table@living room' as words: 'table in the living room' (a key without '@' is kept)."""
    if "@" not in (key or ""):
        return key or ""
    name, area = key.split("@", 1)
    return _fill(load_pack(lang).get("place", {}).get("at", "{name} {area}"), name=name, area=area)


def goal_phrase(goal: dict, lang: str = "en") -> str:
    """A typed goal as words ('put the cup on the table in the room'); an unknown kind uses the 'default' template."""
    tpls = load_pack(lang).get("goal", {})
    frm, to = place_name(goal.get("from") or "", lang), place_name(goal.get("to") or "", lang)
    kind = str(goal.get("type") or "")
    tpl = (tpls.get(kind + "_from") if frm else None) or tpls.get(kind) or tpls.get("default", "")
    return _fill(tpl, type=kind, object=goal.get("object") or "", to=to, **{"from": frm})


def _wave_text(wave, goals: dict[str, dict], lang: str) -> str:
    rb = load_pack(lang).get("readback", {})
    items = [_fill(rb.get("on_robot", "{goal}"), goal=goal_phrase(goals[gid], lang), robot=rid or "")
             if rid else goal_phrase(goals[gid], lang) for gid, rid in wave]
    if len(items) == 1:
        return items[0]
    return _fill(rb.get("parallel", "{items}"), items=rb.get("and", ", ").join(items))


def _real_note(robots: list[str], lang: str) -> str:
    rb = load_pack(lang).get("readback", {})
    if not robots:
        return ""
    key = "real_one" if len(robots) == 1 else "real_many"
    return _fill(rb.get(key, ""), robots=", ".join(robots))


def readback(goals: list[dict], cands: dict[str, list[str]], real: dict[str, bool], lang: str = "en") -> str:
    """'I plan to A on robot x and B on robot y in parallel, then C on robot x. Robot y is a real robot ... Shall I start?'

    goals: plan view goals ({goal_id, goal, after}) in plan order; cands: goal_id -> feasible robots; real: robot -> real?
    """
    if not goals:
        return ""
    rb = load_pack(lang).get("readback", {})
    ws = waves(goals, cands)
    by_id = {g["goal_id"]: g["goal"] for g in goals}
    steps = rb.get("then", ", ").join(_wave_text(w, by_id, lang) for w in ws)
    used = sorted({rid for w in ws for _, rid in w if rid})
    parts = [_fill(rb.get("will", "{steps}."), steps=steps), _real_note([r for r in used if real.get(r, True)], lang), rb.get("ask", "")]
    return " ".join(p for p in parts if p)


def failure_reason(outcome: Optional[dict]) -> str:
    """'grasp: slip' from a goal outcome ({code, msg, status})."""
    o = outcome or {}
    return ": ".join(str(x) for x in (o.get("code") or o.get("status"), o.get("msg")) if x)
