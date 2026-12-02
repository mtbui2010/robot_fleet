"""preflight: a short GET of each robot's url, a warning (with its declared start_hint) for each that does not answer, exit code 0 always."""
import socket
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from robot_fleet.config import build
from robot_fleet.preflight import probe, run, warnings_for


class _Quiet(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(404)                      # any HTTP answer means "the robot is there"
        self.end_headers()

    def log_message(self, *a):
        pass


def _free_port(start=18100, end=18199):
    for port in range(start, end):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("no free test port")


@pytest.fixture
def server():
    port = _free_port()
    srv = ThreadingHTTPServer(("127.0.0.1", port), _Quiet)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield port
    srv.shutdown()
    srv.server_close()


def _cfg(*robots):
    return build({"source": "test", "robots": list(robots), "places": {}})


def test_a_robot_that_answers_gives_no_warning(server):
    assert probe(f"http://127.0.0.1:{server}", timeout=2) is None


def test_an_unreachable_port_gives_a_reason():
    assert probe(f"http://127.0.0.1:{_free_port()}", timeout=1)


def test_warning_names_the_robot_and_its_start_hint(server):
    dead = _free_port(server + 1)
    cfg = _cfg({"id": "up", "url": f"http://127.0.0.1:{server}", "real": False},
               {"id": "jazzy", "url": f"http://127.0.0.1:{dead}", "real": False, "start_hint": "in kcare_sim: make run ROS_DISTRO=jazzy"})
    out = warnings_for(cfg, timeout=1)
    assert len(out) == 1 and "jazzy" in out[0] and "in kcare_sim: make run ROS_DISTRO=jazzy" in out[0]


def test_a_robot_without_a_hint_still_gets_a_warning_without_a_hint_text():
    out = warnings_for(_cfg({"id": "x", "url": f"http://127.0.0.1:{_free_port()}"}), timeout=1)
    assert len(out) == 1 and "x" in out[0] and "start:" not in out[0]


def test_run_always_returns_zero_and_prints_the_warnings(tmp_path, capsys):
    f = tmp_path / "f.yaml"
    f.write_text(f'source: t\nrobots:\n  - {{id: a, url: "http://127.0.0.1:{_free_port()}", start_hint: "do this"}}\n')
    assert run(f, timeout=1) == 0
    assert "do this" in capsys.readouterr().out


def test_run_with_an_unreadable_config_warns_and_returns_zero(tmp_path, capsys):
    assert run(tmp_path / "missing.yaml", timeout=1) == 0
    assert "preflight" in capsys.readouterr().out


def test_cli_hook_exits_zero_even_when_every_robot_is_down(tmp_path):
    f = tmp_path / "f.yaml"
    f.write_text(f'source: t\nrobots:\n  - {{id: a, url: "http://127.0.0.1:{_free_port()}", start_hint: "hint text"}}\n')
    out = subprocess.run([sys.executable, "-m", "robot_fleet", "preflight", "--config", str(f), "--timeout", "1"],
                         capture_output=True, text=True, cwd=Path(__file__).resolve().parents[1])
    assert out.returncode == 0 and "hint text" in out.stdout
