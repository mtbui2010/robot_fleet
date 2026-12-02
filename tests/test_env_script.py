"""install/ensure_env.sh with a fake conda and a fake python: which env is chosen, what is installed, what is never touched."""
import shutil
import subprocess

import pytest

from _fakeenv import ROOT, FakeWorld

SCRIPT = ROOT / "install" / "ensure_env.sh"


@pytest.fixture
def world(tmp_path):
    return FakeWorld(tmp_path)


def test_script_parses():
    assert subprocess.run(["bash", "-n", str(SCRIPT)]).returncode == 0


def test_default_env_sym_is_created_with_python_312_when_absent(world):
    out = world.script("install")
    assert out.returncode == 0, out.stdout + out.stderr
    assert f"create -y -p {world.base}/envs/sym" in world.calls() and "python=3.12" in world.calls()


def test_existing_sym_is_reused_and_nothing_is_created(world):
    world.make_env(world.base / "envs" / "sym")
    out = world.script("install")
    assert out.returncode == 0 and "reusing the env" in out.stdout
    assert "conda create" not in world.calls()


def test_ensure_is_silent_and_does_no_pip_when_everything_is_there(world):
    world.make_env(world.base / "envs" / "sym")
    out = world.script("ensure")
    assert out.returncode == 0 and out.stdout == ""
    assert "-m pip" not in world.calls()


def test_only_the_missing_packages_are_installed(world):
    world.make_env(world.base / "envs" / "sym")
    out = world.script("ensure", FAKE_MISSING="fastapi,pydantic>=2")
    assert out.returncode == 0, out.stdout
    pips = [line for line in world.calls().splitlines() if "-m pip install" in line]
    assert any("fastapi" in p and "pydantic>=2" in p and "uvicorn" not in p for p in pips)
    assert not any(" -e " in p for p in pips)           # robot_fleet and robot_agent are importable: no editable install


def _checkout(world, git_is_folder):
    """A copy of install/ as its own checkout; `.git` is a folder in a main checkout and a file in a worktree."""
    root = world.tmp / "checkout"
    shutil.copytree(ROOT / "install", root / "install")
    (root / ".git").mkdir() if git_is_folder else (root / ".git").write_text("gitdir: elsewhere")
    return root


def test_robot_fleet_is_installed_editable_without_deps_from_a_main_checkout(world):
    world.make_env(world.base / "envs" / "sym")
    root = _checkout(world, git_is_folder=True)
    world.run(["bash", str(root / "install" / "ensure_env.sh"), "ensure"], FAKE_MISSING="@robot_fleet")
    assert f"-m pip install -q -e {root} --no-deps" in world.calls()


def test_a_worktree_never_repoints_the_shared_env(world):
    world.make_env(world.base / "envs" / "sym")
    root = _checkout(world, git_is_folder=False)
    out = world.run(["bash", str(root / "install" / "ensure_env.sh"), "install"], FAKE_MISSING="@robot_fleet")
    assert out.returncode == 0 and "worktree" in out.stdout and " -e " not in world.calls()


def test_robot_agent_comes_from_robot_agent_dir_without_deps(world, tmp_path):
    world.make_env(world.base / "envs" / "sym")
    ra = tmp_path / "ra"
    ra.mkdir()
    (ra / "pyproject.toml").write_text("")
    world.script("ensure", FAKE_MISSING="@robot_agent", ROBOT_AGENT_DIR=ra)
    assert f"-m pip install -q -e {ra} --no-deps" in world.calls()


def test_robot_agent_dir_missing_is_a_note_not_a_pip_call(world, tmp_path):
    world.make_env(world.base / "envs" / "sym")
    out = world.script("ensure", FAKE_MISSING="@robot_agent", ROBOT_AGENT_DIR=tmp_path / "nope")
    assert out.returncode == 0 and "robot_agent" in out.stdout
    assert " -e " not in world.calls()


def test_conda_env_names_another_env(world):
    world.make_env(world.base / "envs" / "other")
    out = world.script("install", CONDA_ENV="other")
    assert out.returncode == 0 and f"{world.base}/envs/other" in out.stdout


def test_env_prefix_is_used_as_given(world, tmp_path):
    prefix = tmp_path / "myenv"
    world.make_env(prefix)
    out = world.script("install", ENV_PREFIX=prefix)
    assert out.returncode == 0 and str(prefix) in out.stdout and "conda create" not in world.calls()


def test_use_existing_never_creates_and_lists_the_envs(world):
    out = world.script("install", USE_EXISTING="1")
    assert out.returncode == 1
    assert "conda create" not in world.calls() and "env list" in world.calls()
    assert "USE_EXISTING=1" in out.stdout


def test_use_current_takes_the_python_in_use_and_creates_nothing(world, tmp_path):
    world.make_env(tmp_path / "cur")
    out = world.script("install", USE_CURRENT="1", PY=tmp_path / "cur" / "bin" / "python")
    assert out.returncode == 0 and "using the current python" in out.stdout
    assert "conda create" not in world.calls()


def test_conda_base_is_refused_unless_forced(world):
    world.make_env(world.base)                                  # the base itself as the target env
    refused = world.script("install", ENV_PREFIX=world.base)
    assert refused.returncode == 1 and "FORCE=1" in refused.stdout
    assert "-m pip" not in world.calls()
    forced = world.script("install", ENV_PREFIX=world.base, FORCE="1", FAKE_MISSING="fastapi")
    assert forced.returncode == 0 and "-m pip install" in world.calls()


def test_system_python_is_refused_unless_forced(world):
    out = world.script("install", USE_CURRENT="1", PY="/usr/bin/python3")
    assert out.returncode == 1 and "SYSTEM python" in out.stdout


def test_python_mode_prints_the_default_python_and_changes_nothing(world):
    out = world.script("python")
    assert out.stdout.strip() == f"{world.base}/envs/sym/bin/python" and out.returncode == 0
    assert "create" not in world.calls()


def test_python_mode_follows_the_user_choices(world):
    assert world.script("python", CONDA_ENV="foo").stdout.strip() == f"{world.base}/envs/foo/bin/python"
    assert world.script("python", ENV_PREFIX="/x/y").stdout.strip() == "/x/y/bin/python"
    assert world.script("python", PY="/my/python").stdout.strip() == "/my/python"


def test_conda_base_variable_skips_asking_conda(world, tmp_path):
    out = world.script("python", CONDA_BASE=tmp_path / "other_base")
    assert out.stdout.strip() == f"{tmp_path}/other_base/envs/sym/bin/python" and "conda info" not in world.calls()


def test_without_conda_a_venv_with_the_system_python3_is_the_fallback(tmp_path):
    w = FakeWorld(tmp_path, conda=False)
    assert w.script("python", VENV=tmp_path / "v").stdout.strip() == f"{tmp_path}/v/bin/python"
    out = w.script("ensure", VENV=tmp_path / "v")
    assert out.returncode == 0, out.stdout
    assert f"python3 -m venv {tmp_path}/v" in w.calls() or f"python -m venv {tmp_path}/v" in w.calls()


def test_without_conda_a_conda_env_name_falls_back_to_the_venv_and_never_calls_conda(tmp_path):
    w = FakeWorld(tmp_path, conda=False)
    out = w.script("install", CONDA_ENV="foo", VENV=tmp_path / "v")
    assert out.returncode == 0
    assert not [line for line in w.calls().splitlines() if line.startswith("conda ")]
