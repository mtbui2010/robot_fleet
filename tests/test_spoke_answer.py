"""HttpSpoke.answer: the person's answer travels on the understanding socket as {"text": ...} (robot_agent api/agent.py)."""

import asyncio
import socket
import threading
import time

import pytest
import uvicorn
from fastapi import FastAPI, WebSocket

from robot_fleet.spoke import HttpSpoke

SEEN: dict = {"first": None, "got": []}
MODE = {"ask": True, "reply": True}


def _app():
    app = FastAPI()

    @app.websocket("/ws/agent")
    async def ws(w: WebSocket):
        await w.accept()
        SEEN["first"] = await w.receive_json()
        if MODE["ask"]:
            await w.send_json({"event": "clarify", "question": "Which fruit?", "round": 1})
            if MODE["reply"]:
                msg = await w.receive_json()               # what the client sends back
                SEEN["got"].append(msg)
            else:
                await asyncio.sleep(3)                     # nobody answers: the client gives up first
        await w.send_json({"event": "understand", "goals": [{"type": "go", "to": "x"}]})
        await w.send_json({"event": "done", "status": "understood"})
        await w.close()

    return app


@pytest.fixture(scope="module")
def url():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    server = uvicorn.Server(uvicorn.Config(_app(), host="127.0.0.1", port=port, log_level="error"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    t.join(5)


@pytest.fixture(autouse=True)
def _reset():
    SEEN.update(first=None, got=[])
    MODE.update(ask=True, reply=True)


async def _collect(sp, answer_after=None):
    evs = []
    async for ev in sp.understand("put the fruit on the sofa", "en"):
        evs.append(ev)
        if ev["event"] == "clarify" and answer_after is not None:
            assert await sp.answer(answer_after) is True
    return evs


@pytest.mark.anyio
async def test_answer_goes_back_on_the_same_socket_and_the_run_goes_on(url):
    evs = await _collect(HttpSpoke("a", url), answer_after="the apple")
    assert SEEN["got"] == [{"text": "the apple"}]
    assert [e["event"] for e in evs] == ["clarify", "understand", "done"]


@pytest.mark.anyio
async def test_answer_without_an_open_understanding_does_nothing(url):
    sp = HttpSpoke("a", url)
    assert await sp.answer("the apple") is False
    await _collect(sp, answer_after="x")
    assert await sp.answer("late") is False                  # the socket is closed again
    assert SEEN["got"] == [{"text": "x"}]


@pytest.mark.anyio
async def test_an_unanswered_question_ends_by_timeout_as_unanswered(url):
    MODE["reply"] = False
    sp = HttpSpoke("a", url, answer_timeout=0.3)
    t0 = time.monotonic()
    evs = await _collect(sp)
    assert evs[-1]["event"] == "done" and evs[-1]["status"] == "failed" and evs[-1]["code"] == "unanswered"
    assert time.monotonic() - t0 < 2.5


@pytest.mark.anyio
async def test_without_a_question_the_event_timeout_still_applies_and_means_lost(url):
    MODE["ask"] = False
    evs = await _collect(HttpSpoke("a", url, answer_timeout=0.1))
    assert [e["event"] for e in evs] == ["understand", "done"]          # answer_timeout only counts while a question waits


@pytest.mark.anyio
async def test_answer_timeout_none_waits_as_before(url):
    MODE["reply"] = False
    sp = HttpSpoke("a", url, answer_timeout=None)
    evs = await asyncio.wait_for(_collect(sp), 6)                        # the server ends it by itself after 3 s
    assert evs[-1]["status"] == "understood"
