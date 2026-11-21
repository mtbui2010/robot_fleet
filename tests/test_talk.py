"""talk.py: which robot events are questions, the pending timeout, an answer with no socket."""

import pytest

from robot_fleet.talk import Talk, is_question


@pytest.mark.parametrize("ev,want", [
    ({"event": "clarify", "question": "q"}, True),
    ({"event": "ask"}, True),
    ({"event": "step_start", "listen": {"id": "l1"}}, True),     # an event carrying a listen request
    ({"event": "understand", "goals": []}, False),
    ({"event": "done", "status": "success"}, False),
    ({}, False),
])
def test_is_question(ev, want):
    assert is_question(ev) is want


def test_timeout_is_the_answer_limit_only_while_a_question_waits():
    t = Talk()
    assert t.timeout(None, 120.0) is None
    t.pending = True
    assert t.timeout(None, 120.0) == 120.0
    assert t.timeout(None, None) is None                        # _off: no limit at all


@pytest.mark.anyio
async def test_send_answer_with_no_socket_sends_nothing():
    assert await Talk().send_answer("x") is False


@pytest.mark.anyio
async def test_send_answer_on_a_closed_socket_is_false_not_an_error():
    class Dead:
        async def send(self, _):
            raise ConnectionError("closed")
    t = Talk()
    t.ws, t.pending = Dead(), True
    assert await t.send_answer("x") is False and t.pending is True
