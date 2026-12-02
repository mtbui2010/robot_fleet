"""The Makefile: ensure-env before run/test/ci/lint, default config and presets, restart, up: line (all `make -n`, nothing is started)."""
import pytest

from _fakeenv import FakeWorld, copy_project


@pytest.fixture
def world(tmp_path):
    w = FakeWorld(tmp_path)
    w.proj = copy_project(tmp_path / "proj")
    return w


def make(world, *args, dry=True, **extra):
    cmd = ["make"] + (["-n"] if dry else []) + ["-C", str(world.proj), *args]
    return world.run(cmd, **extra)


def dry(world, *args, **extra):
    out = make(world, *args, **extra)
    assert out.returncode == 0, out.stdout + out.stderr
    return out.stdout


@pytest.mark.parametrize("target", ["run", "test", "ci", "lint"])
def test_these_targets_prepare_the_env_first(world, target):
    assert "install/ensure_env.sh" in dry(world, target)


@pytest.mark.parametrize("target", ["run", "test", "ci", "lint"])
def test_auto_install_off_skips_the_env_step(world, target):
    assert "install/ensure_env.sh" not in dry(world, target, "AUTO_INSTALL=0")


def test_install_runs_the_install_mode(world):
    assert "ensure_env.sh install" in dry(world, "install")


def test_python_defaults_to_the_sym_env_and_the_user_wins(world):
    assert f"{world.base}/envs/sym/bin/python" in dry(world, "test")
    assert f"{world.base}/envs/foo/bin/python" in dry(world, "test", "CONDA_ENV=foo")
    assert "/x/y/bin/python" in dry(world, "test", "ENV_PREFIX=/x/y")
    out = dry(world, "test", "PY=/my/python")
    assert "/my/python" in out and "envs/sym" not in out


def test_without_conda_the_old_venv_is_the_default(tmp_path):
    w = FakeWorld(tmp_path, conda=False)
    w.proj = copy_project(tmp_path / "proj")
    assert ".venv/bin/python" in dry(w, "test")


def test_run_stops_the_previous_instance_first_and_restart_off_does_not(world):
    out = dry(world, "run", "AUTO_INSTALL=0", "PORT=18132")
    assert "stopped pid" in out and ".fleet-18132.pid" in out
    assert out.index("stopped pid") < out.index("-m robot_fleet serve")
    off = dry(world, "run", "AUTO_INSTALL=0", "RESTART=0", "PORT=18132")
    assert "stopped pid" not in off and "already running" in off


def test_only_the_pid_file_is_ever_killed(world):
    out = dry(world, "run", "PORT=18132") + dry(world, "terminate", "PORT=18132")
    assert "pkill" not in out and "killall" not in out and "kill $pid" in out


def test_no_fleet_yaml_and_no_fleet_asked_makes_an_empty_fleet_and_says_so(world):
    out = dry(world, "run", "AUTO_INSTALL=0")
    assert ': > "fleet.yaml"' in out                                   # the empty file is created
    assert "no fleet.yaml: created an empty one" in out and "add them in the dashboard" in out
    assert '--config "fleet.yaml"' in out and "demos/fleet." not in out


def test_fleet_asked_on_the_command_line_uses_the_preset_when_there_is_no_fleet_yaml(world):
    out = dry(world, "run", "AUTO_INSTALL=0", "FLEET=symbolic")
    assert "no fleet.yaml: using demos/fleet.symbolic.yaml" in out
    assert "cp it to fleet.yaml" in out and "FLEET=sim" in out
    assert '--config "demos/fleet.symbolic.yaml"' in out and ': > "fleet.yaml"' not in out


def test_fleet_variable_picks_another_preset(world):
    assert '--config "demos/fleet.sim.yaml"' in dry(world, "run", "AUTO_INSTALL=0", "FLEET=sim")


def test_a_fleet_yaml_wins_over_the_preset(world):
    (world.proj / "fleet.yaml").write_text("x")
    out = dry(world, "run", "AUTO_INSTALL=0")
    assert '--config "fleet.yaml"' in out and "no fleet.yaml" not in out


def test_an_explicit_config_that_does_not_exist_is_an_error(world):
    out = make(world, "run", "AUTO_INSTALL=0", "RESTART=0", "CONFIG=nope.yaml", dry=False)
    assert out.returncode != 0 and "config not found: nope.yaml" in out.stdout


def test_an_unknown_fleet_names_the_presets(world):
    out = make(world, "run", "AUTO_INSTALL=0", "RESTART=0", "FLEET=zzz", dry=False)
    assert out.returncode != 0 and "demos/fleet.zzz.yaml" in out.stdout and "symbolic" in out.stdout


def test_fleets_lists_the_presets_with_what_they_need(world):
    out = make(world, "fleets", dry=False)
    assert out.returncode == 0, out.stdout + out.stderr
    for name in ("symbolic", "sim", "sim_two_humble"):
        assert any(line.split()[:1] == [name] for line in out.stdout.splitlines()), out.stdout
    assert "kcare_sim" in out.stdout and "symbolic_robot" in out.stdout


def test_preflight_runs_after_the_config_line_and_before_the_manager(world):
    out = dry(world, "run", "AUTO_INSTALL=0")
    assert out.index("created an empty one") < out.index("-m robot_fleet preflight") < out.index("-m robot_fleet serve")


def test_up_line_shows_the_lan_address_only_for_host_0_0_0_0(world):
    open_ = dry(world, "run", "AUTO_INSTALL=0", "HOST=0.0.0.0", "LAN_IP=10.1.2.3")
    assert "up: http://0.0.0.0:8100" in open_ and "from the network: http://10.1.2.3:8100" in open_
    default = dry(world, "run", "AUTO_INSTALL=0", "LAN_IP=10.1.2.3")
    assert "up: http://127.0.0.1:8100" in default and "from the network" not in default


def test_help_says_the_default_host_is_loopback_on_purpose(world):
    out = make(world, "help", dry=False).stdout
    assert "127.0.0.1" in out and "opt-in" in out


def test_ci_is_lint_then_test_and_lint_runs_the_architecture_check(world):
    out = dry(world, "ci", "AUTO_INSTALL=0")
    assert out.index("tools/lint_arch.py") < out.index("-m pytest")
