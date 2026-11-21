"""The open understanding socket of one HttpSpoke while a robot's question waits for the person's answer.

What: `Talk` holds the socket and whether a question is pending; `is_question` says which robot events are one.
Why: the robot asks (clarify / listen) on the SAME /ws/agent socket it was asked to understand on; the answer must
     travel back on that socket as `{"text": answer}` (robot_agent api/agent.py `_watch_client`: an event into the run).
How to switch off: HttpSpoke(answer_timeout=None) never ends a question by time; nobody calls `answer`: nothing is sent.
"""

from __future__ import annotations

import json
from typing import Any, Optional

QUESTION_EVENTS = ("clarify", "ask", "question")


def is_question(ev: dict[str, Any]) -> bool:
    """A robot event that waits for a person: a clarify / ask / question, or any event carrying a `listen` request."""
    return ev.get("event") in QUESTION_EVENTS or bool(ev.get("listen"))


class Talk:
    def __init__(self) -> None:
        self.ws: Optional[Any] = None
        self.pending = False

    def timeout(self, event_timeout: Optional[float], answer_timeout: Optional[float]) -> Optional[float]:
        """How long to wait for the next event: a pending question has its own (longer) limit."""
        return answer_timeout if self.pending else event_timeout

    async def send_answer(self, text: str) -> bool:
        """Send the person's answer on the open socket. False when no socket is open (nothing is sent)."""
        if self.ws is None:
            return False
        try:
            await self.ws.send(json.dumps({"text": text}))
        except Exception:  # noqa: BLE001 - a closed socket: the robot's run is already over
            return False
        self.pending = False
        return True
